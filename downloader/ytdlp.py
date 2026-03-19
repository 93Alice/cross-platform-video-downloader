"""
yt-dlp 通用下載器

支援 YouTube 及其他 yt-dlp 相容平台。
Instagram / Threads / Facebook 各有專屬下載器，不在此處理。
"""
from __future__ import annotations

from typing import Callable, List, Optional

import yt_dlp

from core.models import (
    DownloadOptions, MediaType, ContainerPreference, VideoFormat,
    InvalidUrlError,
)
from downloader.base import YtDlpBaseDownloader


class YtDlpDownloader(YtDlpBaseDownloader):
    """
    使用 yt-dlp 下載，支援 YouTube 及其他 yt-dlp 相容平台。

    VideoFormat.native_id 存放 yt-dlp 的 format_id 字串。
    此為本下載器的私有概念，其他下載器完全不需知道。
    """

    TAG = "ytdlp"

    SUPPORTED_DOMAINS = [
        "youtube.com", "youtu.be",
    ]

    def can_handle(self, url: str) -> bool:
        return any(domain in url for domain in self.SUPPORTED_DOMAINS)

    def resolve_title(self, url: str) -> str:
        opts = {"extract_flat": True, "quiet": True, "noplaylist": True}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                return info.get("title", "Unknown")
        except yt_dlp.utils.DownloadError as e:
            # _handle_ytdlp_error 內部一定 raise，此 raise 讓型別檢查器
            # 能靜態確認本方法永不靜默回傳 None。
            raise self._handle_ytdlp_error(e, url)

    def resolve_formats(self, url: str) -> List[VideoFormat]:
        """
        取得影片所有可用的視訊畫質，並計算相容性。
        委由 _filter_video_formats() 處理格式解析與去重。
        """
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, url)
        return self._filter_video_formats(info, self.TAG)

    def resolve_info(self, url: str) -> tuple[str, List[VideoFormat]]:
        """
        單次 _extract_info() 同時取得標題與畫質清單，消除雙重網路請求。

        覆寫 BaseDownloader 的預設實作（兩次請求）。
        yt-dlp 的完整 extract_info（不含 extract_flat）一次就包含
        title 與 formats 兩份資料，可直接複用同一份 info dict。
        """
        try:
            info = self._extract_info(url)
        except yt_dlp.utils.DownloadError as e:
            raise self._handle_ytdlp_error(e, url)
        title   = info.get("title") or "Unknown"
        formats = self._filter_video_formats(info, self.TAG)
        return title, formats

    def download(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        # 若 selected_format 不是本下載器產出的，拒絕執行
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
            self._handle_ytdlp_error(e, options.url)

    # ── 私有方法 ──────────────────────────────────────────────────────────

    def _build_ydl_opts(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]],
    ) -> dict:
        base = {
            "outtmpl":      f"{options.output_path}/%(title)s.%(ext)s",
            "quiet":        True,
            "no_warnings":  True,
            "noplaylist":   True,
            "overwrites":   True,   # 若目標檔案已存在，直接覆蓋而非跳過
        }
        if on_progress:
            base["progress_hooks"] = [self._make_progress_hook(on_progress)]

        if options.media_type == MediaType.AUDIO:
            base.update(self._audio_opts(options.container))
        else:
            base.update(self._video_opts(options))

        return base

    @staticmethod
    def _audio_opts(container: ContainerPreference) -> dict:
        """
        音訊下載選項。
        container 決定輸出格式；AUTO / BEST 時預設輸出 mp3。
        """
        codec_map = {
            ContainerPreference.MP3:  "mp3",
            ContainerPreference.M4A:  "m4a",
            ContainerPreference.AUTO: "mp3",   # 預設 mp3
            ContainerPreference.BEST: "mp3",
        }
        preferred_codec = codec_map.get(container, "mp3")
        return {
            "format": "bestaudio/best",
            "postprocessors": [{
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   preferred_codec,
                "preferredquality": "192",
            }],
        }

    @staticmethod
    def _video_opts(options: DownloadOptions) -> dict:
        """
        根據使用者選擇的畫質與是否需要轉碼，組合 yt-dlp 格式字串。

        三種情境：
          A. selected_format is None（自動模式）
             → 優先 H.264 + AAC，確保全平台相容
          B. selected_format 已選（相容或不相容畫質）
             → {native_id}+bestaudio/best，確保視訊軌一定合併最佳音訊軌
             → 若來源已是 muxed（含音訊），yt-dlp 會自動 fallback 到 best
          C. 同 B 但 needs_transcode=True
             → 合併後 FFmpeg 重新編碼視訊軌為 H.264，音訊軌為 AAC

        container 決定最終輸出容器；AUTO / MP4 均輸出 mp4（yt-dlp 預設行為）。
        WEBM 時改用 webm 容器（不相容 iOS，適合需要最高畫質的使用者）。
        """
        postprocessors = [{"key": "FFmpegMetadata", "add_metadata": True}]

        container    = options.container
        merge_format = "webm" if container == ContainerPreference.WEBM else "mp4"

        if options.selected_format is None:
            # 情境 A：自動選最佳相容格式
            fmt = (
                "bestvideo[vcodec^=avc1][ext=mp4]+bestaudio[acodec^=mp4a][ext=m4a]"
                "/bestvideo[vcodec^=avc1]+bestaudio"
                "/bestvideo+bestaudio/best"
            )
        else:
            # 情境 B / C：
            # native_id 在 YtDlpDownloader 中等同於 yt-dlp format_id。
            # 必須明確附加 +bestaudio 才能讓 yt-dlp 下載並合併音訊，
            # 否則輸出檔案只有影像、沒有聲音。
            fmt = f"{options.selected_format.native_id}+bestaudio/best"
            if options.needs_transcode:
                # 情境 C：加入重新編碼後處理器
                postprocessors.insert(0, {
                    "key":            "FFmpegVideoConvertor",
                    "preferedformat": "mp4",
                })

        return {
            "format":              fmt,
            "merge_output_format": merge_format,
            "postprocessors":      postprocessors,
        }