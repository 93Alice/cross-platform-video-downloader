"""
下載器註冊表

Registry Pattern：管理所有已註冊的下載器，依序嘗試匹配 URL。

設計原則：
  DownloaderRegistry 只是一個通用容器，職責是「管理已註冊的下載器並依 URL 路由」。
  它不應知道「預設要註冊哪些下載器」——那是應用組裝（Composition Root）的責任。

"""
from __future__ import annotations

from core.models import PlatformNotSupportedError
from downloader.base import BaseDownloader


class DownloaderRegistry:
    """
    管理所有已註冊的下載器的通用容器。
    find() 依序嘗試每個已註冊的下載器，回傳第一個能處理該 URL 的下載器。

    新增平台：在 DownloadCoordinator.create_default() 中呼叫 .register()，
    本類別無需任何修改。
    """

    def __init__(self):
        self._downloaders: list[BaseDownloader] = []

    def register(self, downloader: BaseDownloader) -> "DownloaderRegistry":
        self._downloaders.append(downloader)
        return self

    def find(self, url: str) -> BaseDownloader:
        for downloader in self._downloaders:
            if downloader.can_handle(url):
                return downloader
        raise PlatformNotSupportedError(f"找不到支援此網址的下載器: {url}")