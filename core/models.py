"""
資料模型層
 
定義共用的資料結構，讓各層之間透過這些物件溝通，而不是直接依賴彼此。
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional, Any


# ─────────────────────────────────────────────
#  異常類別定義 (Exception Hierarchy)
# ─────────────────────────────────────────────

class DownloadError(Exception):
    """所有下載相關錯誤的基底類別"""
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message

class PlatformNotSupportedError(DownloadError):
    """當輸入的網址找不到對應的下載器時拋出"""
    pass

class InvalidUrlError(DownloadError):
    """網址格式正確但內容無效（例如：非影片連結）"""
    pass

class ContentNotFoundError(DownloadError):
    """影片已被刪除、設為私人或無法存取"""
    pass

class NetworkError(DownloadError):
    """網路連線超時、被防火牆阻擋或 DNS 錯誤"""
    pass

class TranscodeError(DownloadError):
    """影片下載成功但在使用 FFmpeg 轉檔時失敗"""
    pass

class DependencyError(DownloadError):
    """系統環境缺少必要工具（如未安裝 FFmpeg）"""
    pass


# ─────────────────────────────────────────────
#  媒體類型（要下載什麼）
# ─────────────────────────────────────────────

class MediaType(Enum):
    """
    使用者意圖：只想要聲音，還是完整影片。
    與最終輸出的容器格式（ContainerPreference）分開表達。
    """
    VIDEO = auto()
    AUDIO = auto()


# ─────────────────────────────────────────────
#  容器格式偏好（儲存成什麼格式）
# ─────────────────────────────────────────────

class ContainerPreference(Enum):
    """
    使用者或系統對輸出容器的偏好。
    AUTO 表示「讓下載器自行決定最適合的格式」，

    下載器實作若不支援某種容器，應 fallback 至 AUTO 行為。
    """
    AUTO   = "auto"    # 由下載器決定（最安全的預設值）
    MP4    = "mp4"
    WEBM   = "webm"
    MP3    = "mp3"
    M4A    = "m4a"
    BEST   = "best"    # 最高畫質，不限容器


# ─────────────────────────────────────────────
#  任務狀態
# ─────────────────────────────────────────────

class TaskStatus(Enum):
    """任務狀態"""
    PENDING = "等待中"
    RUNNING = "下載中"
    DONE    = "完成"
    ERROR   = "錯誤"


# ─────────────────────────────────────────────
#  結構化log事件
# ─────────────────────────────────────────────

class LogLevel(Enum):
    """
    log嚴重程度。
    UI 層可依此決定顯示樣式（顏色、emoji、是否彈窗）。
    Coordinator 只傳遞 level，不持有任何 emoji 或視覺呈現偏好。
    """
    DEBUG   = "debug"    # 詳細除錯資訊（預設隱藏）
    INFO    = "info"     # 一般進度訊息
    SUCCESS = "success"  # 操作成功
    WARNING = "warning"  # 可復原的警告
    ERROR   = "error"    # 操作失敗


@dataclass
class LogEvent:
    """
    Coordinator → UI 的結構化日誌事件。
 
    設計原則：
      Coordinator 傳遞 LogEvent 物件給 on_log callback。
      UI 層持有「LogLevel → emoji / 色彩」的映射表，
      自行決定最終呈現方式。
 
      好處：
        - 換掉 UI（CLI / REST API）時，log呈現邏輯完全由 UI 自行控制。
        - Coordinator 的訊息可被機器解析（log 系統、測試斷言）。
        - 不同 UI 可對同一個 LogLevel 套用不同樣式，而無需修改 Coordinator。
 
    使用範例（UI 層）：
        LOG_ICON = {
            LogLevel.INFO:    "🔹",
            LogLevel.SUCCESS: "✅",
            LogLevel.WARNING: "⚠️",
            LogLevel.ERROR:   "❌",
        }
        def on_log(event: LogEvent) -> None:
            icon = LOG_ICON.get(event.level, "•")
            print(f"{icon} {event.message}")
 
    欄位：
      level:   訊息嚴重程度，UI 據此決定樣式
      message: 純文字訊息，不含任何 emoji 或 ANSI 色碼
      detail:  可選的補充資訊（例如下載速度、檔案大小），供 UI 選擇性顯示
    """
    level:   LogLevel
    message: str
    detail:  Optional[str] = None


# ─────────────────────────────────────────────
#  畫質相容性
# ─────────────────────────────────────────────

class DeviceCompat(Enum):
    """
    裝置相容性等級。
    由 downloader 層根據編碼資訊判斷，UI 層只負責顯示。
    """
    FULL   = "全平台相容"   # H.264 + AAC → iOS / Android / PC 均可播放
    NO_IOS = "iOS 不支援"   # VP9 / AV1   → iOS 無法播放


# ─────────────────────────────────────────────
#  畫質選項
# ─────────────────────────────────────────────

@dataclass
class VideoFormat:
    """
    代表影片的單一可用畫質選項。
    由 Downloader.resolve_formats() 回傳，供 UI 展示給使用者選擇。

      - native_id (Any)：下載器私有的格式識別碼，models 層只是載體。
        YtDlpDownloader 存 yt-dlp 的 format_id 字串；
      - downloader_tag (str)：標記此 VideoFormat 屬於哪個下載器，
        Coordinator 傳回 selected_format 時，下載器可用此欄位確認是否為自己的格式。
    """
    native_id:      Any            # 下載器私有識別碼（yt-dlp → str；其他下載器可為任意型別）
    downloader_tag: str            # 下載器標記，例如 "ytdlp"
    height:         int            # 垂直解析度，例如 1080
    vcodec:         str            # 視訊編碼，例如 avc1.64002a / vp09.00...
    acodec:         str            # 音訊編碼，例如 mp4a.40.2 / opus
    ext:            str            # 副檔名，例如 mp4 / webm
    filesize_mb:    float          # 預估檔案大小（MB），無法取得時為 0.0
    compat:         DeviceCompat   # 相容性等級，由 downloader 計算

    @property
    def label(self) -> str:
        """給 UI 顯示用的簡短標籤，例如『1080p  ~350 MB』"""
        size_str = f"  ~{self.filesize_mb:.0f} MB" if self.filesize_mb > 0 else ""
        return f"{self.height}p{size_str}"

    @property
    def compat_label(self) -> str:
        """相容性標示文字"""
        return self.compat.value


# ─────────────────────────────────────────────
#  下載選項
# ─────────────────────────────────────────────

@dataclass
class DownloadOptions:
    """
    下載選項 - 純資料物件，與 UI 完全解耦。
    DownloadCoordinator 會將 UI 輸入轉換成此物件，再傳給 Downloader。
 
    欄位說明：
      media_type:
        VIDEO（預設）→ 下載影片；AUDIO → 只要音訊。
      container:
        指定輸出容器偏好。AUTO 代表「讓下載器自行決定」，
        下載器若不支援指定容器，應 fallback 至 AUTO 行為。
      selected_format:
        None        → 自動選擇最佳相容畫質（預設行為）
        VideoFormat → 使用者指定的畫質，downloader 依 native_id 下載
      needs_transcode:
        True        → 所選畫質非 H.264，需 FFmpeg 重新編碼為 H.264
    """
    url:              str
    output_path:      str
    media_type:       MediaType             = MediaType.VIDEO
    container:        ContainerPreference   = ContainerPreference.AUTO
    selected_format:  Optional[VideoFormat] = None
    needs_transcode:  bool                  = False


# ─────────────────────────────────────────────
#  任務狀態
# ─────────────────────────────────────────────

@dataclass
class DownloadTask:
    """
    代表一個下載任務的完整狀態，可供 UI 層讀取顯示。
    """
    url:           str
    title:         str              = "解析中..."
    status:        TaskStatus       = TaskStatus.PENDING
    error_message: Optional[str]    = None

    def status_text(self) -> str:
        """
        回傳純文字狀態描述，格式：「[{status.value}] {title}」
        例如：「[完成] 影片標題」
 
        設計原則：
          models 層只負責描述領域狀態，不持有 emoji 或任何 UI 偏好。
          emoji / 色彩等呈現細節由各 UI 層（ui_tkinter、ui_linebot）自行決定，
          透過 TaskStatus → icon 的映射組合本方法的回傳值。
        """
        return f"[{self.status.value}] {self.title}"