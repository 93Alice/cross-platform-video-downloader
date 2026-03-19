"""
downloader/__init__.py - 對外公開介面

外部模組（coordinator.py）只需從此處 import，不需知道內部子模組結構。

重構變更：
  TranscoderService 已移至根目錄 transcoder.py，不再屬於 downloader 子套件。
  coordinator.py 改為直接從根目錄 import：
    from transcoder import TranscoderService

  downloader 套件只對外暴露與「下載」直接相關的介面：
    from downloader import DownloaderRegistry

內部模組間的引用則直接使用子模組路徑，例如：
    from downloader.base import YtDlpBaseDownloader
"""
from downloader.registry import DownloaderRegistry

__all__ = [
    "DownloaderRegistry",
]