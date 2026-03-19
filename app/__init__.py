"""
app/__init__.py - 應用層對外公開介面

外部模組（ui_tkinter、ui_linebot）只需從此處 import，
不需知道應用層的內部模組結構。
"""
from app.coordinator import DownloadCoordinator
from app.session import DownloadSession

__all__ = [
    "DownloadCoordinator",
    "DownloadSession",
]