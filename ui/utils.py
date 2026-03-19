"""
UI 層共用工具

職責：
  提供所有 UI 層（ui_tkinter、ui_linebot 等）共用的呈現輔助函式與常數。

設計原則：
  - 此模組只包含「UI 呈現邏輯」，不涉及任何業務邏輯。
  - 只允許 import models（用於讀取狀態列舉）。
"""
from core.models import TaskStatus, LogEvent, LogLevel

# ─────────────────────────────────────────────
#  TaskStatus → emoji 圖示映射
# ─────────────────────────────────────────────
# 供所有 UI 層共用，不屬於領域模型（models.py），故定義於此。
TASK_STATUS_ICON: dict = {
    TaskStatus.PENDING: "⏳",
    TaskStatus.RUNNING: "⬇️",
    TaskStatus.DONE:    "✅",
    TaskStatus.ERROR:   "❌",
}

# ─────────────────────────────────────────────
#  LogLevel → emoji 圖示映射
# ─────────────────────────────────────────────
# Coordinator 傳遞 LogEvent（不含 emoji），UI 層在此處決定視覺呈現。
# 若需要純文字 CLI 模式，只需替換此處的 emoji 為空字串或純文字符號，
# Coordinator 與各下載器完全不需修改。
LOG_LEVEL_ICON: dict = {
    LogLevel.DEBUG:   "🔎",
    LogLevel.INFO:    "🔹",
    LogLevel.SUCCESS: "✅",
    LogLevel.WARNING: "⚠️",
    LogLevel.ERROR:   "❌",
}


def format_log_event(event: LogEvent) -> str:
    """
    將 LogEvent 格式化為供 UI 顯示的字串。

      此函式封裝「LogEvent → 顯示字串」的轉換，讓 ui_tkinter 與 ui_linebot
      共用同一份格式化邏輯，不各自重複實作。

    格式：「{emoji} {message}」
      若 event.detail 有值，則附加於訊息後：「{emoji} {message}（{detail}）」

    Args:
        event: Coordinator 發出的結構化日誌事件

    Returns:
        含 emoji 的顯示字串，直接供 UI append 到日誌區域
    """
    icon = LOG_LEVEL_ICON.get(event.level, "•")
    text = f"{icon} {event.message}"
    if event.detail:
        text += f"（{event.detail}）"
    return text