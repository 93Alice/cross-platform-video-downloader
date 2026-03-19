"""
下載工作階段資料模型
 
職責：
  封裝「解析畫質 → 使用者選擇 → 執行下載」三步驟的中間狀態。
 
位置說明：
  DownloadSession 是應用層（app/）的中間狀態物件，
  與 DownloadCoordinator、TranscoderService 同屬應用層，
  歸屬 app/ 套件，讓 UI 層直接從 app 套件 import，不需穿透至內部模組。
 
設計動機：
  Tkinter 的畫質選擇透過 Modal Dialog 完成。
  將 url / output_path / 已解析的 formats 存在 Session 中，
  讓各 UI 可在對的時機呼叫 coordinator.start_from_session()，
  Coordinator 的 start() 介面無需隨各 UI 的互動模式變動。
 
使用方式：
  session = coordinator.create_session(url, output_path)
  coordinator.fetch_formats_into(session, on_log, on_ready, on_error)
  # UI 顯示選擇介面後 ...
  coordinator.start_from_session(session, selected_format,
                                  needs_transcode, media_type, container,
                                  on_log, on_task_update, on_complete)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, List, Optional, TypeVar

from core.models import VideoFormat, DownloadOptions, MediaType, ContainerPreference

if TYPE_CHECKING:
    from downloader.base import BaseDownloader


# ─────────────────────────────────────────────
#  UI 附加資料型別定義
# ─────────────────────────────────────────────

@dataclass
class LineBotSessionData:
    """LINE Bot 多輪互動所需的附加資料。"""
    reply_token: str
    user_id:     str


# ─────────────────────────────────────────────
#  Generic 型別參數
# ─────────────────────────────────────────────

T = TypeVar("T")


# ─────────────────────────────────────────────
#  DownloadSession
# ─────────────────────────────────────────────

class DownloadSession(Generic[T]):
    """
    封裝「解析畫質 → 使用者選擇 → 執行下載」三步驟的中間狀態。
 
    Generic[T] 參數化 ui_data 的型別：
      - Tkinter（單輪）：DownloadSession[None]
      - LINE Bot（多輪互動）：      DownloadSession[LineBotSessionData]
 
    downloader：
      由 Coordinator.fetch_formats_into() 在 registry.find() 後立即寫入。
      start_from_session() 直接使用此欄位執行下載，不再二次查找 registry，
      確保「解析格式的下載器」與「執行下載的下載器」永遠是同一個實例。
 
    ui_data：
      供各 UI 存放附加資料（如 reply_token、user_id）。
      透過 Generic[T] 讓型別檢查器可在存取欄位時提供完整靜態驗證，
      避免裸 dict key 拼錯導致的靜默失敗。
    """

    def __init__(self, url: str, output_path: str):
        self.url:         str                        = url
        self.output_path: str                        = output_path
        self.title:       str                        = ""
        self.formats:     List[VideoFormat]          = []
        self.downloader:  Optional["BaseDownloader"] = None
        self.ui_data:     Optional[T]                = None
    def to_download_options(
        self,
        selected_format:  "Optional[VideoFormat]"          = None,
        needs_transcode:  bool                             = False,
        media_type:       "Optional[MediaType]"            = None,
        container:        "Optional[ContainerPreference]"  = None,
    ) -> "DownloadOptions":
        """
        從 Session 的共用欄位（url、output_path）加上使用者的選擇，
        建立 DownloadOptions，消除 Coordinator 中手動組裝的重複程式碼。
 
        使用範例：
            options = session.to_download_options(
                selected_format=selected,
                needs_transcode=True,
                media_type=MediaType.VIDEO,
            )
        """
        if media_type is None:
            media_type = MediaType.VIDEO
        if container is None:
            container = ContainerPreference.AUTO
        return DownloadOptions(
            url=self.url,
            output_path=self.output_path,
            media_type=media_type,
            container=container,
            selected_format=selected_format,
            needs_transcode=needs_transcode,
        )