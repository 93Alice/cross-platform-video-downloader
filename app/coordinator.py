"""
 應用層核心
 
職責:
  - 接收 UI 的指令（透過 callback 而非直接依賴 UI）
  - 協調 DownloaderRegistry、執行緒管理、錯誤處理
  - 絕不直接 import tkinter 或任何 UI 框架
 
解耦方式:
  UI 層將 callback function 注入 DownloadCoordinator，
  Coordinator 只呼叫 callback，不知道也不在乎 UI 是 tkinter / Web / CLI。
 
效能優化:
  使用 ThreadPoolExecutor（max_workers=5）取代手動建立 Thread，
  限制最大同時作業數，防止執行緒爆炸並重用執行緒資源。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, List, Optional

from core.models import (
    DownloadOptions, DownloadTask, TaskStatus,
    MediaType, ContainerPreference, VideoFormat,
    LogEvent, LogLevel,
    DownloadError, PlatformNotSupportedError, InvalidUrlError,
    ContentNotFoundError, NetworkError, TranscodeError, DependencyError,
)
from .session import DownloadSession
from .transcoder import TranscoderService
from downloader.base import BaseDownloader
from downloader.registry import DownloaderRegistry
from downloader.threads import ThreadsDownloader
from downloader.instagram import InstagramDownloader
from downloader.facebook import FacebookDownloader
from downloader.ytdlp import YtDlpDownloader


# ─────────────────────────────────────────────
#  Callback 型別定義 (文件用途)
# ─────────────────────────────────────────────
#  on_log(event: LogEvent)                 → 結構化日誌事件，UI 自行決定呈現樣式
#  on_task_update(task: DownloadTask)      → 任務狀態變更通知
#  on_complete()                           → 所有任務完成
#  on_formats_ready(formats, title)        → 畫質清單解析完成，供 UI 顯示選擇對話框
 
 
# ─────────────────────────────────────────────
#  DownloadCoordinator
# ─────────────────────────────────────────────
 
class DownloadCoordinator:
    """
    應用層核心。
    UI 層只需呼叫公開方法並提供 callback，其餘全由 Coordinator 處理。
    """

    def __init__(self, registry: DownloaderRegistry, transcoder: TranscoderService):
        self._registry   = registry
        self._transcoder = transcoder
        self._executor   = ThreadPoolExecutor(max_workers=5)

    @staticmethod
    def create_default() -> "DownloadCoordinator":
        """
        工廠方法：以預設配置組裝完整的業務引擎實體。
 
        組裝邏輯（Composition Root）統一在此處管理：
          - 新增平台：在此加一行 .register(XxxDownloader())，
            registry.py 與各 UI 層無需任何修改。
          - 替換 TranscoderService：修改此處，各 UI 層無需更動。
 
        ui_tkinter.py 與 ui_linebot.py 的 main() 仍只需一行：
          coordinator = DownloadCoordinator.create_default()
        """
        registry = (
            DownloaderRegistry()
            .register(ThreadsDownloader())     # 優先匹配 threads.com / threads.net
            .register(InstagramDownloader())   # 優先匹配 instagram.com / instagr.am
            .register(FacebookDownloader())    # 優先匹配 facebook.com / fb.watch
            .register(YtDlpDownloader())       # 通用後備：YouTube 及其他 yt-dlp 相容平台
        )
        transcoder = TranscoderService()
        return DownloadCoordinator(registry, transcoder)

    # ─────────────────────────────────────────
    #  公開方法：本機音訊檔轉檔
    # ─────────────────────────────────────────

    def transcode_audio_file(
        self,
        input_path: str,
        on_log: Callable[[LogEvent], None],
        on_complete: Callable[[str], None],
        on_error: Callable[[str], None],
    ) -> None:
        """
        在背景執行緒中將本機音訊檔轉檔為 .mp3。
        此方法立即返回，不會阻塞 UI / Flask 執行緒。
        """
        self._executor.submit(
            self._run_transcode_audio,
            input_path, on_log, on_complete, on_error
        )

    # ─────────────────────────────────────────
    #  公開方法：解析畫質清單
    # ─────────────────────────────────────────

    def fetch_formats(
        self,
        url: str,
        on_log: Callable[[LogEvent], None],
        on_formats_ready: Callable[[List[VideoFormat], str], None],
        on_error: Callable[[str], None],
    ) -> None:
        """
        在背景執行緒中解析影片標題與可用畫質清單。
        此方法立即返回，不會阻塞 UI 執行緒。
 
        完成後呼叫 on_formats_ready(formats, title)，
        失敗時呼叫 on_error(message)。
        """
        if not url.strip():
            on_error("請輸入有效的網址")
            return

        def _on_ready(formats: List[VideoFormat], title: str, _: BaseDownloader) -> None:
            on_formats_ready(formats, title)

        self._executor.submit(
            self._run_resolve_info,
            url.strip(), on_log, _on_ready, on_error
        )

    # ─────────────────────────────────────────
    #  公開方法：Session 輔助
    # ─────────────────────────────────────────

    def create_session(self, url: str, output_path: str) -> DownloadSession:
        """
        建立一個 DownloadSession，供需要多輪互動（例如 LINE Bot）的 UI 使用。
        Tkinter 版亦可使用，但透過 fetch_formats() + start() 的單輪流程已足夠。
        """
        return DownloadSession(url=url.strip(), output_path=output_path)

    def fetch_formats_into(
        self,
        session: DownloadSession,
        on_log: Callable[[LogEvent], None],
        on_formats_ready: Callable[[DownloadSession], None],
        on_error: Callable[[str], None],
    ) -> None:
        """
        解析畫質清單並將結果存入 session，而非直接回傳 formats 與 title。
 
        registry.find() 的結果同步存入 session.downloader，
        start_from_session() 不再需要二次查找 registry，
        確保「解析格式的下載器」與「執行下載的下載器」是同一個實例。
 
        on_formats_ready 只收到 session，UI 可從中讀取 session.formats / session.title，
        並在適當時機繼續呼叫 start_from_session()。
        """
        if not session.url:
            on_error("請輸入有效的網址")
            return

        def _on_ready(
            formats: List[VideoFormat],
            title: str,
            downloader: BaseDownloader,
        ) -> None:
            session.formats    = formats
            session.title      = title
            session.downloader = downloader
            on_formats_ready(session)

        self._executor.submit(
            self._run_resolve_info,
            session.url, on_log, _on_ready, on_error
        )

    def start_from_session(
        self,
        session: DownloadSession,
        selected_format: Optional[VideoFormat],
        needs_transcode: bool,
        media_type: MediaType,
        container: ContainerPreference,
        on_log: Callable[[LogEvent], None],
        on_task_update: Callable[[DownloadTask], None],
        on_complete: Callable[[], None],
    ) -> None:
        """
        使用 Session 中已儲存的 url / output_path / title / downloader，
        搭配使用者的選擇啟動下載。
        適合多輪互動 UI（如 LINE Bot）在收到使用者選擇後呼叫。
 
        session.downloader 由 fetch_formats_into() 在解析階段寫入，
        保證「解析格式的下載器」與「執行下載的下載器」是同一個實例，
        不需二次查找 registry。
 
        session.title 透過 cached_title 參數傳入 _run_download，
        讓 _run_download 跳過額外的 resolve_title() 網路請求。
        """
        # 委由 session.to_download_options() 組裝，消除 url/output_path 的重複複製。
        # 日後 DownloadOptions 新增欄位，只需修改 DownloadSession.to_download_options()。
        options = session.to_download_options(
            selected_format=selected_format,
            needs_transcode=needs_transcode,
            media_type=media_type,
            container=container,
        )

        self._executor.submit(
            self._run_download,
            options,
            on_log,
            on_task_update,
            on_complete,
            session.downloader,
            session.title or None,
        )

    # ─────────────────────────────────────────
    #  公開方法：執行下載
    # ─────────────────────────────────────────

    def start(
        self,
        url: str,
        output_path: str,
        on_log: Callable[[LogEvent], None],
        on_task_update: Callable[[DownloadTask], None],
        on_complete: Callable[[], None],
        media_type: MediaType = MediaType.VIDEO,
        container: ContainerPreference = ContainerPreference.AUTO,
        selected_format: Optional[VideoFormat] = None,
        needs_transcode: bool = False,
    ) -> None:
        """
        在背景執行緒中啟動下載流程。
        此方法立即返回，不會阻塞 UI 執行緒。
 
        適合單輪互動 UI（如 Tkinter）直接呼叫，無需建立 Session。
        _run_download 會自行從 registry 查找下載器並呼叫 resolve_title()。
        """
        if not url.strip():
            on_log(LogEvent(LogLevel.ERROR, "請輸入有效的網址"))
            on_complete()
            return

        options = DownloadOptions(
            url=url.strip(),
            output_path=output_path,
            media_type=media_type,
            container=container,
            selected_format=selected_format,
            needs_transcode=needs_transcode,
        )

        self._executor.submit(
            self._run_download,
            options, on_log, on_task_update, on_complete,
            None,
            None,
        )

    # ─────────────────────────────────────────
    #  私有：背景執行
    # ─────────────────────────────────────────

    def _run_transcode_audio(
        self,
        input_path: str,
        on_log: Callable[[LogEvent], None],
        on_complete: Callable[[str], None],
        on_error: Callable[[str], None],
    ) -> None:
        """委託 TranscoderService.convert_to_mp3() 執行轉碼。"""
        def _str_log(msg: str) -> None:
            on_log(LogEvent(LogLevel.INFO, msg))

        try:
            mp3_path = self._transcoder.convert_to_mp3(input_path, on_progress=_str_log)
            on_complete(mp3_path)
        except FileNotFoundError:
            on_error("找不到來源檔案，請確認檔案是否存在")
        except DependencyError as e:
            on_error(f"缺少必要工具：{e.message}")
        except TranscodeError as e:
            on_error(f"轉檔失敗：{e.message}")
        except Exception as e:
            print(f"[INTERNAL ERROR] _run_transcode_audio: {e}", flush=True)
            on_error("轉檔時發生未預期錯誤，請稍後再試")

    def _run_resolve_info(
        self,
        url: str,
        on_log: Callable[[LogEvent], None],
        on_ready: Callable[[List[VideoFormat], str, BaseDownloader], None],
        on_error: Callable[[str], None],
    ) -> None:
        """
        解析影片標題與可用畫質清單的背景任務。
 
        fetch_formats() 與 fetch_formats_into() 共用此實作，
        差異由各自傳入的 on_ready closure 決定：
          - fetch_formats()      → on_ready 忽略 downloader 參數
          - fetch_formats_into() → on_ready 將 downloader 存入 session
        """
        try:
            downloader = self._registry.find(url)
            on_log(LogEvent(LogLevel.INFO, f"使用下載器: {type(downloader).__name__}"))
            on_log(LogEvent(LogLevel.INFO, "正在解析影片資訊與可用畫質..."))

            title, formats = downloader.resolve_info(url)

            on_log(LogEvent(LogLevel.SUCCESS, f"影片: {title}，共找到 {len(formats)} 種畫質"))
            on_ready(formats, title, downloader)

        except DownloadError as e:
            on_error(f"{self._error_label(e)}：{e.message}")
        except Exception as e:
            print(f"[INTERNAL ERROR] _run_resolve_info: {e}", flush=True)
            on_error("解析影片資訊失敗，請稍後再試")

    def _run_download(
        self,
        options: DownloadOptions,
        on_log: Callable[[LogEvent], None],
        on_task_update: Callable[[DownloadTask], None],
        on_complete: Callable[[], None],
        downloader: Optional[BaseDownloader],
        cached_title: Optional[str],
    ) -> None:
        """
        實際執行下載的背景任務。
 
        downloader 優先使用傳入值（來自 start_from_session），
        None 時才 fallback 至 registry.find()（來自 start 直接呼叫）。
        registry.find() 失敗會拋出 PlatformNotSupportedError（DownloadError 子類），
        統一由下方的 except DownloadError 捕捉，確保 on_complete() 必定被呼叫。
 
        cached_title 有值時直接使用（來自 session，省去額外的 resolve_title() 請求）；
        None 時才發網路請求（來自 start 直接呼叫）。
        """
        task = DownloadTask(url=options.url)

        def _str_log(msg: str) -> None:
            on_log(LogEvent(LogLevel.INFO, msg))

        try:
            resolved: BaseDownloader = (
                downloader if downloader is not None
                else self._registry.find(options.url)
            )

            on_log(LogEvent(LogLevel.INFO, f"使用下載器: {type(resolved).__name__}"))

            if cached_title:
                task.title = cached_title
                on_log(LogEvent(LogLevel.INFO, f"影片: {task.title}"))
            else:
                on_log(LogEvent(LogLevel.INFO, "正在解析影片資訊..."))
                task.title = resolved.resolve_title(options.url)
                on_log(LogEvent(LogLevel.INFO, f"影片: {task.title}"))

            task.status = TaskStatus.RUNNING
            on_task_update(task)

            if options.selected_format:
                on_log(LogEvent(
                    LogLevel.INFO,
                    f"選擇畫質: {options.selected_format.label}  [{options.selected_format.compat_label}]",
                ))
            if options.needs_transcode:
                on_log(LogEvent(LogLevel.WARNING, "將於下載後重新編碼為 H.264（時間較長）"))

            on_log(LogEvent(LogLevel.INFO, "開始下載..."))
            resolved.download(options, on_progress=_str_log)

            task.status = TaskStatus.DONE
            on_task_update(task)
            on_log(LogEvent(LogLevel.SUCCESS, f"完成: {task.title}"))

        except DownloadError as e:
            self._fail(task, f"{self._error_label(e)}：{e.message}", on_log, on_task_update)
        except Exception as e:
            print(f"[INTERNAL ERROR] _run_download: {e}", flush=True)
            self._fail(task, "系統發生未預期錯誤，請稍後再試", on_log, on_task_update)
        finally:
            on_complete()

    # ─────────────────────────────────────────
    #  私有輔助
    # ─────────────────────────────────────────

    @staticmethod
    def _error_label(e: DownloadError) -> str:
        """將 DownloadError 子類別映射至對應的純文字前綴標籤。"""
        labels = {
            PlatformNotSupportedError: "不支援此平台",
            InvalidUrlError:           "無效的網址",
            ContentNotFoundError:      "找不到內容",
            NetworkError:              "網路連線問題",
            DependencyError:           "缺少必要工具",
            TranscodeError:            "轉檔失敗",
        }
        return labels.get(type(e), "操作失敗")

    def _fail(
        self,
        task: DownloadTask,
        msg: str,
        on_log: Callable[[LogEvent], None],
        on_task_update: Callable[[DownloadTask], None],
    ) -> None:
        on_log(LogEvent(LogLevel.ERROR, msg))
        task.status = TaskStatus.ERROR
        task.error_message = msg
        on_task_update(task)