"""
Facebook 專屬下載器

設計動機：
  Facebook 影片的串流格式通常已是 muxed（影音合併的單一檔案），
  使用 bestvideo+bestaudio 合併策略反而容易失敗；
  改用 format='best' 直接取得最高畫質的 muxed 串流更為穩定。
"""
from __future__ import annotations

from typing import Callable, List, Optional

import yt_dlp

from core.models import (
    DownloadOptions, MediaType, VideoFormat,
    DownloadError,
)
from downloader.base import YtDlpBaseDownloader


class FacebookDownloader(YtDlpBaseDownloader):
    """
    Facebook 專屬下載器。

    繼承 YtDlpBaseDownloader（而非 BaseDownloader），因為本下載器完全
    依賴 yt-dlp，可共用 _extract_info() 及 _handle_ytdlp_error() 等工具方法。

    格式策略：
      'best' → yt-dlp 自動選擇最高畫質的 muxed 格式，
               確保影音皆在同一容器中，不需額外合併。

    限制：
      - 私人影片或僅限朋友可見的貼文需要 cookies，目前不支援。
      - resolve_formats() 回傳空清單（Facebook 串流無需使用者手動選擇畫質）。
    """

    TAG = "facebook"

    SUPPORTED_DOMAINS = ["facebook.com", "fb.com", "fb.watch"]

    def can_handle(self, url: str) -> bool:
        return any(domain in url for domain in self.SUPPORTED_DOMAINS)

    def resolve_title(self, url: str) -> str:
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, url)
        raw     = info.get("title") or info.get("description") or "Facebook 影片"
        cleaned = raw.strip().splitlines()[0][:60]
        return cleaned or "Facebook 影片"

    def resolve_formats(self, url: str) -> List[VideoFormat]:
        """
        Facebook 影片通常為 muxed 串流，無須讓使用者手動選擇畫質，
        回傳空清單，UI 應直接以自動模式下載。
        """
        return []

    def resolve_info(self, url: str) -> tuple[str, List[VideoFormat]]:
        """
        單次 _extract_info() 同時取得標題與畫質清單（空清單），
        消除 resolve_title() + resolve_formats() 兩次請求。

        不使用 extract_flat：extract_flat 主要用於播放清單的淺層展開，
        對單一影片反而可能導致 title / description 等欄位缺失，
        造成標題解析靜默回落到預設字串而難以追查。
        完整 extract_info 雖略慢，但 metadata 完整、行為可預測。

        Facebook 不提供畫質選擇，formats 固定回傳空清單；
        覆寫此方法的目的是避免基底類別的預設實作發出兩次網路請求。
        """
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, url)
        raw   = info.get("title") or info.get("description") or "Facebook 影片"
        title = raw.strip().splitlines()[0][:60] or "Facebook 影片"
        return title, []

    def download(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        使用 yt-dlp 下載 Facebook 影片。

        採用 format='best' 直接取得最高畫質的 muxed 串流，
        避免 bestvideo+bestaudio 合併在 Facebook 上的相容性問題。
        若為音訊模式（MediaType.AUDIO），則提取音訊並輸出為 mp3。
        """
        ydl_opts = self._build_ydl_opts(options, on_progress)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                error_code = ydl.download([options.url])
                if error_code != 0:
                    raise DownloadError("yt-dlp 回傳非零錯誤碼，下載可能未完成。")
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, options.url)

    # ── 私有方法 ──────────────────────────────────────────────────────────

    def _build_ydl_opts(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]],
    ) -> dict:
        base = {
            "outtmpl":      f"{options.output_path}/%(title)s_%(id)s.%(ext)s",
            "quiet":        True,
            "no_warnings":  True,
            "noplaylist":   True,
            "overwrites":   True,   # 若目標檔案已存在，直接覆蓋而非跳過
        }
        if on_progress:
            base["progress_hooks"] = [self._make_progress_hook(on_progress)]

        if options.media_type == MediaType.AUDIO:
            base.update({
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key":              "FFmpegExtractAudio",
                    "preferredcodec":   "mp3",
                    "preferredquality": "192",
                }],
            })
        else:
            # 影片模式：直接用 best 取得最高畫質 muxed 串流
            base["format"] = "best"

        return base