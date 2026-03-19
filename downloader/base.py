"""
下載器抽象介面與 yt-dlp 共用基底
 
包含：
  - _calc_compat()         模組私有輔助函式，計算 DeviceCompat
  - BaseDownloader         所有下載器必須實作的抽象介面
  - YtDlpBaseDownloader    使用 yt-dlp 作為後端的下載器共用基底
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, List, NoReturn, Optional

import yt_dlp

from core.models import (
    DownloadOptions, VideoFormat, DeviceCompat,
    DownloadError, InvalidUrlError, ContentNotFoundError,
    NetworkError, DependencyError,
)


# ─────────────────────────────────────────────
#  相容性判斷輔助函式（downloader 層內部使用）
# ─────────────────────────────────────────────

_IOS_VCODEC_PREFIXES = ("avc1", "h264", "mp4v")
_IOS_ACODEC_PREFIXES = ("mp4a", "aac")


def _calc_compat(vcodec: str, acodec: str) -> DeviceCompat:
    """
    根據編碼資訊計算 DeviceCompat。
    H.264 + AAC → FULL；其他組合 → NO_IOS。
    此函式屬於 downloader 層的內部邏輯。
    """
    v_ok = any(vcodec.lower().startswith(p) for p in _IOS_VCODEC_PREFIXES)
    a_ok = any(acodec.lower().startswith(p) for p in _IOS_ACODEC_PREFIXES)
    return DeviceCompat.FULL if (v_ok and a_ok) else DeviceCompat.NO_IOS


# ─────────────────────────────────────────────
#  抽象介面
# ─────────────────────────────────────────────

class BaseDownloader(ABC):
    """
    所有下載器必須實作此介面。
    DownloadCoordinator 只依賴此介面，不直接依賴任何具體實作。
 
    子類別須宣告 TAG (str) 類別屬性，用於標記其產出的 VideoFormat.downloader_tag，
    以便 Coordinator 將 selected_format 傳回時，下載器可驗證此格式是否為自己的。
    """
 
    # 子類別覆寫此屬性，例如 "ytdlp"
    TAG: str = "base"

    @abstractmethod
    def can_handle(self, url: str) -> bool:
        """
        判斷此下載器是否能處理給定的網址。
        DownloaderRegistry 會呼叫此方法來自動選擇合適的下載器。
        """
        ...

    @abstractmethod
    def resolve_title(self, url: str) -> str:
        """
        在真正下載前，先取得影片標題，讓 UI 能預先顯示。
        不應執行實際下載。
        """
        ...

    @abstractmethod
    def resolve_formats(self, url: str) -> List[VideoFormat]:
        """
        取得影片所有可用畫質清單，並附帶相容性資訊。
        不應執行實際下載。
 
        回傳值依解析度由高至低排序。
        每個 VideoFormat.compat 已由下載器層計算完畢，
        每個 VideoFormat.downloader_tag 必須設為 self.TAG，
        UI 層只需讀取顯示，無需理解編碼細節。
        """
        ...

    def resolve_info(self, url: str) -> tuple[str, List[VideoFormat]]:
        """
        一次網路請求同時取得影片標題與可用畫質清單。
 
        預設實作：依序呼叫 resolve_title() 與 resolve_formats()（兩次請求）。
        使用 yt-dlp 後端的子類別（如 YtDlpDownloader、InstagramDownloader）
        應覆寫此方法，以單次 _extract_info() 呼叫完成兩者，消除重複網路請求。
 
        Returns:
            (title: str, formats: List[VideoFormat])
        """
        return self.resolve_title(url), self.resolve_formats(url)

    @abstractmethod
    def download(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        執行下載。
        - options.selected_format: 使用者指定畫質（None 則自動選最佳相容）
          下載器應先驗證 selected_format.downloader_tag == self.TAG，
          若不符合應拋出 ValueError。
        - options.needs_transcode: True 時需對視訊軌重新編碼為 H.264
        若失敗應拋出例外，由 DownloadCoordinator 統一處理。
        """
        ...


# ─────────────────────────────────────────────
#  YtDlpBaseDownloader 抽象基底類別
# ─────────────────────────────────────────────

class YtDlpBaseDownloader(BaseDownloader):
    """
    針對使用 yt-dlp 作為後端的下載器提供的抽象基底類別。
 
    封裝了以下共用邏輯，避免各 yt-dlp 下載器重複實作：
      - _extract_info()：統一呼叫 yt-dlp 取得影片元資料
      - _map_to_video_format()：將 yt-dlp 原始格式字典轉換為 VideoFormat
      - _filter_video_formats()：過濾並去重，依解析度由高至低排序
      - _make_progress_hook()：建立統一的 yt-dlp 進度回呼勾子
      - _handle_ytdlp_error()：統一將 yt-dlp 例外轉換為本系統自訂例外
 
    子類別只需覆寫 can_handle() / resolve_title() / resolve_formats() / download()，
    並可直接呼叫上述共用方法，不必重複撰寫格式解析邏輯。
    """

    def _extract_info(self, url: str, opts: Optional[dict] = None) -> dict:
        """
        呼叫 yt-dlp 取得影片元資料，不執行實際下載。
 
        Args:
            url:  影片網址
            opts: 額外的 yt-dlp 選項（會與預設值合併）
 
        Returns:
            yt-dlp 回傳的 info dict
        """
        base_opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
        if opts:
            base_opts.update(opts)
        with yt_dlp.YoutubeDL(base_opts) as ydl:
            return ydl.extract_info(url, download=False)

    def _map_to_video_format(self, f: dict, downloader_tag: str) -> VideoFormat:
        """
        將 yt-dlp 的原始格式字典轉換為系統定義的 VideoFormat 模型。
 
        Args:
            f:              yt-dlp formats 陣列中的單一元素
            downloader_tag: 本下載器的 TAG，標記在 VideoFormat.downloader_tag
 
        Returns:
            VideoFormat 實例
        """
        vcodec   = f.get("vcodec") or ""
        acodec   = f.get("acodec") or "none"
        height   = f.get("height") or 0
        filesize = f.get("filesize") or f.get("filesize_approx") or 0

        return VideoFormat(
            native_id=f.get("format_id", ""),
            downloader_tag=downloader_tag,
            height=height,
            vcodec=vcodec,
            acodec=acodec,
            ext=f.get("ext", ""),
            filesize_mb=filesize / (1024 * 1024),
            compat=_calc_compat(vcodec, acodec),
        )

    def _filter_video_formats(
        self,
        info: dict,
        downloader_tag: str,
        max_height: Optional[int] = None,
    ) -> List[VideoFormat]:
        """
        過濾 yt-dlp formats，回傳有意義的 VideoFormat 清單。
 
        過濾規則：
          - 只保留含視訊軌（vcodec != 'none'）且解析度已知的格式
          - 若指定 max_height，跳過超過此高度的格式（用於 IG 等平台）
          - 相同解析度只保留最佳者（FULL 相容優先，其次取 filesize 較大者）
          - 依解析度由高至低排序
 
        Args:
            info:           yt-dlp extract_info 回傳的 dict
            downloader_tag: 傳遞給 _map_to_video_format
            max_height:     若指定，跳過高度超過此值的格式
 
        Returns:
            去重後依解析度降冪排列的 VideoFormat 清單
        """
        best: dict[int, VideoFormat] = {}

        for f in info.get("formats", []):
            height = f.get("height") or 0
            vcodec = f.get("vcodec") or ""

            # 跳過：無視訊軌、解析度未知
            if not height or not vcodec or vcodec == "none":
                continue
            # 跳過：超過平台上限（例如 IG 的 _MAX_HEIGHT）
            if max_height and height > max_height:
                continue

            vf = self._map_to_video_format(f, downloader_tag)
            existing = best.get(height)

            if existing is None:
                best[height] = vf
            else:
                # FULL 優先於 NO_IOS；同等相容性則保留 filesize 較大者
                if vf.compat == DeviceCompat.FULL and existing.compat != DeviceCompat.FULL:
                    best[height] = vf
                elif vf.compat == existing.compat and vf.filesize_mb > existing.filesize_mb:
                    best[height] = vf

        return sorted(best.values(), key=lambda v: v.height, reverse=True)

    @staticmethod
    def _make_progress_hook(callback: Callable[[str], None]):
        """建立統一的 yt-dlp 進度回呼勾子，供所有 yt-dlp 下載器使用。"""
        def hook(d: dict):
            if d["status"] == "downloading":
                percent = d.get("_percent_str", "").strip()
                speed   = d.get("_speed_str", "").strip()
                if percent:
                    callback(f"  下載中 {percent}  速度: {speed}")
            elif d["status"] == "finished":
                callback("  後處理中...")
        return hook

    @staticmethod
    def _handle_ytdlp_error(e: Exception, url: str) -> NoReturn:
        """統一將 yt-dlp 例外轉換為本系統自訂例外，供所有 yt-dlp 下載器共享。

        回傳型別標記為 NoReturn：本方法保證一定 raise，
        讓型別檢查器（mypy / pyright）能靜態驗證呼叫端不會靜默回傳 None。

          先以 re.sub 去除 ANSI 色碼（yt-dlp 部分錯誤訊息含 [0;31m 等序列），
          避免原始終端控制字元洩漏至使用者介面。
          最後的 fallback 不再直接傳遞 yt-dlp 原始訊息，
          改為通用提示，防止 CLI 參數、extractor 名稱等內部細節對外暴露。
        """
        import re
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))  # 去除 ANSI 色碼
        msg_lower = msg.lower()

        if "Video unavailable" in msg or "This video is private" in msg:
            raise ContentNotFoundError("影片已下架、設為私人或無法存取")
        if ("login" in msg_lower or "private" in msg_lower
                or "you need to log in" in msg_lower
                or "use --cookies" in msg_lower):
            raise ContentNotFoundError("此內容需要登入才能存取，或屬於私人帳號")
        if "Unable to download webpage" in msg or "urlopen error" in msg:
            raise NetworkError("無法連線至平台，請檢查網路狀態")
        if "Unsupported URL" in msg or "not a valid URL" in msg:
            raise InvalidUrlError(f"無效的影片網址：{url}")
        if "ffmpeg" in msg_lower or "ffprobe" in msg_lower:
            raise DependencyError("系統未安裝 FFmpeg，無法完成影音合併或轉碼")
        # fallback：不對外暴露 yt-dlp 原始訊息（含 CLI 參數、extractor 名稱等內部細節）
        print(f"[INTERNAL ERROR] _handle_ytdlp_error: {msg}", flush=True)
        raise DownloadError("下載失敗，請確認網址是否正確或內容是否可公開存取")