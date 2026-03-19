"""
LINE Bot UI 層 (View Layer)
 
職責:
  - 啟動 Flask 伺服器，接收 LINE Webhook 事件
  - 將「使用者傳來的語音訊息」轉換為下載指令，委託 DownloadCoordinator 執行
  - 將「使用者傳來的影片網址」委託 DownloadCoordinator 下載
  - 回傳處理結果給使用者（透過 LINE Messaging API）
  - 提供 /download/<filename> 路由，讓手機可下載備份檔案
 
重要原則:
  - 此檔案完全不知道 yt-dlp 的存在（與 ui_tkinter.py 相同原則）
  - 所有「做事」的邏輯都在 app/coordinator.py
  - 若未來要換成其他 Bot 平台，只需替換此檔案
  - 憑證透過環境變數讀取（.env 檔案），不寫死在程式碼中
 
"""
import os
import sys
import threading
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import quote

from flask import Flask, abort, request, send_from_directory
from linebot.v3 import WebhookHandler
from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessagingApi,
    MessagingApiBlob,
    ReplyMessageRequest,
    TextMessage,
)
from linebot.v3.webhooks import AudioMessageContent, MessageEvent, TextMessageContent


from dotenv import load_dotenv
load_dotenv()


from app import DownloadCoordinator
from core.models import DownloadTask, TaskStatus, MediaType, ContainerPreference, LogEvent
from ui.utils import TASK_STATUS_ICON, format_log_event



# ─────────────────────────────────────────────
#  轉碼結果容器（取代裸 dict，提供型別安全）
# ─────────────────────────────────────────────

@dataclass
class _TranscodeResult:
    """
    _handle_audio_message() 中 closure 與主執行緒之間的通訊容器。
 
    型別檢查器（mypy / pyright）可驗證欄位存取，
    避免拼錯 key（例如 result["mp3path"] vs result["mp3_path"]）時靜默回傳 None。
 
    mp3_path：轉碼成功時由 on_complete callback 寫入。
    error：   轉碼失敗時由 on_error callback 寫入。
    """
    mp3_path: Optional[str] = None
    error:    Optional[str] = None


@dataclass
class _VideoResult:
    """
    _handle_text_message() 中 closure 與主執行緒之間的通訊容器。
 
    主執行緒等待背景下載完成後再 reply。
    file_path：下載成功時由 on_task_update 掃目錄後寫入。
    error：    下載失敗時由 on_task_update 寫入。
    兩者皆為 None 表示尚未完成（不應發生，因為 wait() 無 timeout）。
    """
    file_path: Optional[str] = None
    error:     Optional[str] = None


# ─────────────────────────────────────────────
#  LINE Bot View 類別
# ─────────────────────────────────────────────

class LineBotView:
    """
    LINE Bot 的 View 層。
    封裝 Flask app 與 LINE SDK，將事件轉換為 Coordinator 指令。
 
    使用方式：
        view = LineBotView(coordinator)
        view.run(port=5000)
    """

    def __init__(self, coordinator: DownloadCoordinator):
        self._coordinator = coordinator

        channel_access_token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "")
        channel_secret       = os.environ.get("LINE_CHANNEL_SECRET", "")

        if not channel_access_token or not channel_secret:
            print(
                "❌  錯誤：找不到 LINE Bot 憑證。\n"
                "    請建立 .env 檔案並填入：\n"
                "      LINE_CHANNEL_ACCESS_TOKEN=...\n"
                "      LINE_CHANNEL_SECRET=...\n"
                "    （可複製 .env.example 修改）"
            )
            sys.exit(1)

        self._configuration  = Configuration(access_token=channel_access_token)
        self._handler        = WebhookHandler(channel_secret)
        self._save_directory = os.path.abspath(
            os.environ.get("SAVE_DIRECTORY", "downloads")
        )        

        # 單例化 API Client，避免每次回覆 / 取內容都建立新連線
        self._api_client         = ApiClient(self._configuration)
        self._messaging_api      = MessagingApi(self._api_client)
        self._messaging_api_blob = MessagingApiBlob(self._api_client)

        os.makedirs(self._save_directory, exist_ok=True)

        self._app = Flask(__name__)
        self._register_routes()
        self._register_event_handlers()

    # ─────────────────────────────────────────
    #  啟動伺服器
    # ─────────────────────────────────────────

    def run(self, port: int = 5000, debug: bool = False) -> None:
        """啟動 Flask 伺服器（阻塞直到停止）"""
        print(f"🚀  LINE Bot 伺服器啟動中，監聽 Port {port}...")
        self._app.run(port=port, debug=debug)

    # ─────────────────────────────────────────
    #  路由註冊
    # ─────────────────────────────────────────

    def _register_routes(self) -> None:
        """向 Flask 註冊所有 HTTP 路由"""

        @self._app.route("/callback", methods=["POST"])
        def callback():
            signature = request.headers.get("X-Line-Signature")
            body = request.get_data(as_text=True)
            try:
                self._handler.handle(body, signature)
            except InvalidSignatureError:
                abort(400)
            return "OK"

        @self._app.route("/download/<path:filename>")
        def download_file(filename: str):
            """讓手機可透過網址下載電腦備份的檔案"""
            return send_from_directory(self._save_directory, filename, as_attachment=True)

    # ─────────────────────────────────────────
    #  LINE 事件處理器
    # ─────────────────────────────────────────

    def _register_event_handlers(self) -> None:
        """向 WebhookHandler 註冊所有 LINE 事件處理函式"""

        @self._handler.add(MessageEvent, message=AudioMessageContent)
        def handle_audio(event: MessageEvent):
            """處理語音訊息：備份到本機並轉檔，完成後以 reply_token 回傳下載連結"""
            self._handle_audio_message(event)

        @self._handler.add(MessageEvent, message=TextMessageContent)
        def handle_text(event: MessageEvent):
            """處理文字訊息：判斷是否為影片網址並啟動下載"""
            self._handle_text_message(event)

    # ─────────────────────────────────────────
    #  語音訊息處理（備份 .m4a 到本機）
    # ─────────────────────────────────────────

    def _handle_audio_message(self, event: MessageEvent) -> None:
        """
        從 LINE 伺服器取得語音檔案，儲存到本機後同步等待轉檔完成，
        再以 reply_token 一次性回覆含 .mp3 下載連結的訊息。
        """
        message_id = event.message.id

        filename  = f"{message_id}.m4a"
        file_path = os.path.join(self._save_directory, filename)

        audio_bytes = self._messaging_api_blob.get_message_content(message_id)

        if audio_bytes is None:
            raise RuntimeError(
                f"get_message_content 回傳 None，無法儲存語音檔案。"
                f"message_id={message_id}"
            )

        # SDK 版本不同可能回傳 bytes 或類 response 物件，統一處理
        with open(file_path, "wb") as fd:
            if isinstance(audio_bytes, bytes):
                fd.write(audio_bytes)
            else:
                for chunk in audio_bytes.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        fd.write(chunk)

        print(f"✅  語音備份（原始）：{file_path}")

        # 在 request context 內取得 base_url，轉檔 callback 中仍可使用
        base_url = request.host_url.replace("http://", "https://")

        # threading.Event 讓此 Flask worker 等待背景轉檔結果
        done_event = threading.Event()
        result = _TranscodeResult()  # 具型別的結果容器，取代裸 dict

        def on_complete(mp3_path: str) -> None:
            result.mp3_path = mp3_path
            done_event.set()

        def on_error(msg: str) -> None:
            result.error = msg
            done_event.set()

        self._coordinator.transcode_audio_file(
            input_path=file_path,
            on_log=self._on_log,
            on_complete=on_complete,
            on_error=on_error,
        )

        # 無 timeout，等到轉檔完成或失敗
        done_event.wait()

        if result.mp3_path is not None:
            mp3_filename = os.path.basename(result.mp3_path)
            download_url = f"{base_url}download/{quote(mp3_filename)}"
            reply_text = (
                f"🎙️  語音備份完成！\n"
                f"🎵  格式：MP3\n\n"
                f"📲  手機下載連結：\n{download_url}"
            )
        else:
            reply_text = (
                f"⚠️  語音已備份，但轉檔失敗：\n{result.error}"
            )

        self._reply(event.reply_token, reply_text)

    # ─────────────────────────────────────────
    #  文字訊息處理（影片網址下載）
    # ─────────────────────────────────────────

    def _handle_text_message(self, event: MessageEvent) -> None:
        """
        判斷文字訊息是否為支援的影片網址。
        若是，委託 DownloadCoordinator 在背景下載，
        以 threading.Event 同步等待下載完成後，再以 reply_token 回傳下載連結。
 
        設計與 _handle_audio_message() 相同：
          - 永久等待直到 TaskStatus.DONE 或 TaskStatus.ERROR。
        """
        text        = event.message.text.strip()
        reply_token = event.reply_token

        if not text.startswith("http"):
            self._reply(
                reply_token,
                "📌  請傳送影片網址（YouTube、Facebook、Instagram、Threads）或語音訊息進行備份。"
            )
            return

        base_url = request.host_url.replace("http://", "https://")

        done_event = threading.Event()
        result     = _VideoResult()

        def on_task_update_capture(task: DownloadTask) -> None:
            self._on_task_update(task)
            if task.status == TaskStatus.DONE:
                result.file_path = self._find_latest_file(self._save_directory)
                done_event.set()
            elif task.status == TaskStatus.ERROR:
                result.error = task.error_message
                done_event.set()

        self._coordinator.start(
            url=text,
            output_path=self._save_directory,
            media_type=MediaType.VIDEO,
            container=ContainerPreference.AUTO,
            on_log=self._on_log,
            on_task_update=on_task_update_capture,
            on_complete=self._on_complete,
            selected_format=None,
            needs_transcode=False,
        )

        done_event.wait()  # 等到下載完成或失敗

        if result.file_path is not None:
            filename     = os.path.basename(result.file_path)
            download_url = f"{base_url}download/{quote(filename)}"
            reply_text   = (
                f"🎬  影片下載完成！\n\n"
                f"📲  手機下載連結：\n{download_url}"
            )
        elif result.error is not None:
            reply_text = f"❌  下載失敗：{result.error}"
        else:
            reply_text = "⚠️  發生未知錯誤，請稍後再試。"

        self._reply(reply_token, reply_text)

    # ─────────────────────────────────────────
    #  Coordinator Callback
    #  Flask 本身是多執行緒，不需像 Tkinter 一樣切回主執行緒
    # ─────────────────────────────────────────

    def _on_log(self, event: LogEvent) -> None:
        """
        下載進度 log。
        接收 LogEvent 結構化物件，透過 format_log_event() 轉換為含 emoji 的字串後輸出。
        emoji 選擇邏輯集中於 ui_utils.LOG_LEVEL_ICON，Coordinator 不持有任何視覺偏好。
        """
        print(f"  [LOG] {format_log_event(event)}")

    def _on_task_update(self, task: DownloadTask) -> None:
        """任務狀態變更通知"""
        icon = TASK_STATUS_ICON.get(task.status, "•")
        print(f"  [TASK] {icon} {task.status_text()}")

    def _on_complete(self) -> None:
        """所有任務完成"""
        print("  [DONE] 下載任務結束")

    # ─────────────────────────────────────────
    #  LINE 回覆輔助
    # ─────────────────────────────────────────

    def _find_latest_file(
        self,
        directory: str,
        extensions: tuple = (".mp4", ".webm", ".mkv", ".mov"),
    ) -> Optional[str]:
        """
        掃描目錄，回傳最近修改的影片檔路徑。
        下載完成後立即呼叫，取得實際存檔路徑以組成下載連結。

        """
        try:
            files = [
                os.path.join(directory, f)
                for f in os.listdir(directory)
                if os.path.splitext(f)[1].lower() in extensions
            ]
            if not files:
                return None
            return max(files, key=os.path.getmtime)
        except OSError:
            return None

    def _reply(self, reply_token: str, text: str) -> None:
        """向使用者回傳文字訊息"""
        try:
            self._messaging_api.reply_message(
                ReplyMessageRequest(
                    reply_token=reply_token,
                    messages=[TextMessage(text=text)],
                )
            )
        except Exception as e:
            print(f"  [REPLY ERROR] 回覆失敗（token 可能已過期）：{e}")


# ─────────────────────────────────────────────
#  程式進入點
# ─────────────────────────────────────────────

def main():
    """
    組裝依賴並啟動 LINE Bot 伺服器。
 
    DownloadCoordinator.create_default() 負責所有下載器與轉碼服務的組裝，
    兩個 UI 的 main() 均只需一行，無需知道內部實作細節。
    """
    coordinator = DownloadCoordinator.create_default()

    port = int(os.environ.get("FLASK_PORT", 5000))
    view = LineBotView(coordinator)
    view.run(port=port)


if __name__ == "__main__":
    main()