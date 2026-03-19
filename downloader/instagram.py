"""
Instagram 專屬下載器

設計動機：
  YtDlpDownloader 雖然技術上可以處理 instagram.com，但其「自動相容模式」
  在 IG 影片上有時仍會選到 VP9 或其他非 H.264 串流，導致 iOS 無法播放。
  本下載器強制使用 H.264+AAC 格式字串，確保全平台相容。
"""
from __future__ import annotations

from typing import Callable, List, Optional

import yt_dlp

from core.models import (
    DownloadOptions, MediaType, VideoFormat, DeviceCompat,
    InvalidUrlError,
)
from downloader.base import YtDlpBaseDownloader


class InstagramDownloader(YtDlpBaseDownloader):
    """
    格式策略（按優先度）：
      1. mp4 容器 + H.264 (avc1) 視訊 + AAC (mp4a) 音訊      ← iOS/Android/PC 全相容
      2. mp4 容器 + H.264 視訊 + 任意音訊（再由 FFmpeg 合併）
      3. 任何含視訊的格式 + 最佳音訊（最後保底）

    VideoFormat.native_id 存放 yt-dlp 的 format_id 字串（與 YtDlpDownloader 相同機制，
    但 downloader_tag="instagram" 確保 Coordinator 路由至本下載器執行下載）。

    繼承自 YtDlpBaseDownloader，共用格式解析邏輯（_extract_info / _filter_video_formats）。
    """

    TAG = "instagram"

    SUPPORTED_DOMAINS = ["instagram.com", "instagr.am"]

    # IG 影片幾乎只有 720p / 1080p，超過此高度的格式通常是廣告或異常資料
    _MAX_HEIGHT = 1440

    def can_handle(self, url: str) -> bool:
        return any(domain in url for domain in self.SUPPORTED_DOMAINS)

    def resolve_title(self, url: str) -> str:
        try:
            info = self._extract_info(url, opts={"extract_flat": True})
        except yt_dlp.utils.DownloadError as e:
            # 委託父類別統一處理，確保錯誤訊息與其他 yt-dlp 下載器一致，
            # 消除與 base._handle_ytdlp_error() 重複的字串條件判斷。
            raise self._handle_ytdlp_error(e, url)
        raw     = info.get("title") or info.get("description") or "Instagram 影片"
        cleaned = raw.strip().splitlines()[0][:60]
        return cleaned or "Instagram 影片"

    def resolve_formats(self, url: str) -> List[VideoFormat]:
        """
        取得 IG 影片可用畫質。

        委由 YtDlpBaseDownloader._filter_video_formats() 處理格式解析、去重與排序，
        並傳入 max_height=_MAX_HEIGHT 以跳過高度異常的格式（廣告或異常資料）。

        所有回傳的 VideoFormat.downloader_tag 均為 self.TAG（"instagram"），
        確保 Coordinator 傳回 selected_format 時，本下載器可正確辨識並處理。
        """
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, url)
        return self._filter_video_formats(info, self.TAG, max_height=self._MAX_HEIGHT)

    def resolve_info(self, url: str) -> tuple[str, List[VideoFormat]]:
        """
        單次 _extract_info() 同時取得標題與畫質清單，消除雙重網路請求。

        IG 的 extract_info 一次包含 title 與 formats，直接複用同一份 info dict。
        """
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            # 委託父類別統一處理，確保錯誤訊息與其他 yt-dlp 下載器一致，
            # 消除原本在 resolve_title / resolve_info 各自維護的字串條件判斷。
            raise self._handle_ytdlp_error(e, url)
        raw     = info.get("title") or info.get("description") or "Instagram 影片"
        title   = raw.strip().splitlines()[0][:60] or "Instagram 影片"
        formats = self._filter_video_formats(info, self.TAG, max_height=self._MAX_HEIGHT)
        return title, formats

    def download(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        執行 IG 影片下載。

        下載器標記驗證：
          若 selected_format 不是本下載器產出的，拒絕執行（防止 Registry 路由錯誤）。

        音訊模式（MediaType.AUDIO）：
          委由 _audio_opts() 處理，輸出 mp3。

        影片模式（MediaType.VIDEO，預設）：
          強制使用 H.264 格式字串確保 iOS 相容；
          使用者指定畫質時，以 native_id+bestaudio 合併，
          並在 FFmpeg postprocessor 中重新封裝為 mp4。
        """
        if options.selected_format is not None:
            if options.selected_format.downloader_tag != self.TAG:
                raise InvalidUrlError(
                    f"VideoFormat.downloader_tag='{options.selected_format.downloader_tag}' "
                    f"與本下載器 TAG='{self.TAG}' 不符，無法使用此格式下載。"
                )

        ydl_opts = self._build_ydl_opts(options, on_progress)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([options.url])
        except yt_dlp.utils.DownloadError as e:
            # 委託父類別統一處理，確保錯誤訊息與其他 yt-dlp 下載器一致，
            # 消除與 base._handle_ytdlp_error() 重複的字串條件判斷。
            raise self._handle_ytdlp_error(e, options.url)

    # ── 私有方法 ──────────────────────────────────────────────────────────

    def _build_ydl_opts(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]],
    ) -> dict:
        base = {
            "outtmpl":     f"{options.output_path}/%(uploader)s_%(id)s.%(ext)s",
            "quiet":       True,
            "no_warnings": True,
            "noplaylist":  True,
            "overwrites":  True,   # 若目標檔案已存在，直接覆蓋而非跳過
            # IG 需要攜帶 cookies 或 User-Agent 才能取得高畫質，
            # 以下設定模擬一般瀏覽器，降低被限速或封鎖的機率
            "http_headers": {
                "User-Agent": (
                    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 "
                    "Mobile/15E148 Safari/604.1"
                ),
            },
        }
        if on_progress:
            base["progress_hooks"] = [self._make_progress_hook(on_progress)]

        if options.media_type == MediaType.AUDIO:
            base.update(self._audio_opts())
        else:
            base.update(self._video_opts(options))

        return base

    @staticmethod
    def _audio_opts() -> dict:
        """IG 音訊下載，固定輸出 mp3。"""
        return {
            "format": "bestaudio/best",
            "postprocessors": [{
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   "mp3",
                "preferredquality": "192",
            }],
        }

    @staticmethod
    def _video_opts(options: DownloadOptions) -> dict:
        """
        IG 影片下載格式策略。

        自動模式（selected_format is None）：
          強制 H.264+AAC，確保 iOS/Android/PC 全平台可播放。
          回退鏈：H.264+AAC mp4 → H.264+任意音訊 → 最佳含影格式+最佳音訊 → best

        指定畫質模式（selected_format 已選）：
          若使用者選的是 FULL 相容格式：直接以 native_id+bestaudio/best 下載。
          若使用者選的是 NO_IOS 格式，或 needs_transcode=True：
            下載後加入 FFmpegVideoConvertor 重新編碼為 H.264 mp4。
          IG 不支援 WEBM 容器選項，一律封裝為 mp4。
        """
        postprocessors = [{"key": "FFmpegMetadata", "add_metadata": True}]

        if options.selected_format is None:
            # 自動模式：強制 iOS 相容格式串
            fmt = (
                "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[acodec^=mp4a][ext=m4a]"
                "/bestvideo[vcodec^=avc1][ext=mp4]+bestaudio"
                "/bestvideo[vcodec^=avc1]+bestaudio"
                "/bestvideo+bestaudio/best"
            )
        else:
            fmt = f"{options.selected_format.native_id}+bestaudio/best"
            # 若使用者選了非 H.264 格式，或明確要求轉碼，加入重新編碼步驟
            needs_encode = (
                options.needs_transcode
                or options.selected_format.compat != DeviceCompat.FULL
            )
            if needs_encode:
                postprocessors.insert(0, {
                    "key":            "FFmpegVideoConvertor",
                    "preferedformat": "mp4",   # yt-dlp 此處拼字為 preferedformat（一個 r）
                })

        return {
            "format":              fmt,
            "merge_output_format": "mp4",   # IG 固定封裝為 mp4
            "postprocessors":      postprocessors,
        }