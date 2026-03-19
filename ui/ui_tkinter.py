"""
UI 層 (View Layer)
 
職責:
  - 建立與更新 UI 元件
  - 接收使用者輸入，轉交給 DownloadCoordinator
  - 透過 thread-safe 的 after() 將 Coordinator 的回呼更新至 UI
 
重要原則:
  - 此檔案完全不知道 yt-dlp 的存在
  - 若未來要換成 Web UI，只需替換此檔案
  - 所有「做事」的邏輯都在 app/coordinator.py
  - 相容性判斷邏輯在 downloader 層，UI 只讀取 DeviceCompat 列舉值顯示
  - on_log callback 接收 LogEvent（結構化物件），
    透過 format_log_event() 轉換為含 emoji 的顯示字串；
    emoji 選擇邏輯集中於 ui_utils，Coordinator 不持有任何視覺偏好。
"""
import os
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import List, Optional

from core.models import DownloadTask, VideoFormat, DeviceCompat, MediaType, ContainerPreference, LogEvent
from app import DownloadCoordinator
from ui.utils import TASK_STATUS_ICON, format_log_event


# ─────────────────────────────────────────────
#  畫質選擇對話框
# ─────────────────────────────────────────────

class FormatPickerDialog(tk.Toplevel):
    """
    顯示影片所有可用畫質，讓使用者選擇後確認下載。
 
    UI 規則：
    - DeviceCompat.FULL    → 綠色標示「全平台相容」
    - DeviceCompat.NO_IOS  → 橘色標示「iOS 不支援」，並提供「轉碼為 H.264」勾選框
    - 使用者確認後，透過 on_confirm callback 回傳選擇結果
    """

    # 相容性對應的顯示顏色
    _COMPAT_COLOR = {
        DeviceCompat.FULL:   "#27ae60",
        DeviceCompat.NO_IOS: "#e67e22",
    }

    def __init__(
        self,
        parent: tk.Tk,
        title: str,
        formats: List[VideoFormat],
        on_confirm,   # Callable[[VideoFormat, bool], None]  (format, needs_transcode)
    ):
        super().__init__(parent)
        self.title(f"選擇畫質 — {title}")
        self.resizable(False, False)
        self.grab_set()   # 模態對話框

        self._formats = formats
        self._on_confirm = on_confirm
        self._selected_idx = tk.IntVar(value=0)
        self._transcode_var = tk.BooleanVar(value=False)

        self._build_ui(title)
        self._center(parent)

    def _build_ui(self, title: str):
        # ── 標題 ─────────────────────────────────
        tk.Label(
            self, text=f"📹 {title}",
            font=("Arial", 11, "bold"), wraplength=460, justify="left",
        ).pack(padx=20, pady=(16, 4), anchor="w")

        tk.Label(
            self, text="請選擇下載畫質：",
            font=("Arial", 10), fg="#555",
        ).pack(padx=20, anchor="w")

        # ── 畫質選項清單 ─────────────────────────
        list_frame = tk.Frame(self, bd=1, relief="sunken", bg="#f5f5f5")
        list_frame.pack(fill="x", padx=20, pady=8)

        for idx, vf in enumerate(self._formats):
            self._build_format_row(list_frame, idx, vf)

        # ── 轉碼選項（僅在有不相容畫質時顯示）───
        has_incompatible = any(
            vf.compat != DeviceCompat.FULL for vf in self._formats
        )
        if has_incompatible:
            sep = tk.Frame(self, height=1, bg="#ddd")
            sep.pack(fill="x", padx=20, pady=4)

            transcode_frame = tk.Frame(self)
            transcode_frame.pack(padx=20, anchor="w")

            tk.Checkbutton(
                transcode_frame,
                text="選擇不相容畫質時，自動轉碼為 H.264（速度較慢，完成後全平台可播）",
                variable=self._transcode_var,
                font=("Arial", 9),
                fg="#666",
            ).pack(anchor="w")

        # ── 操作按鈕 ─────────────────────────────
        btn_frame = tk.Frame(self)
        btn_frame.pack(pady=14)

        tk.Button(
            btn_frame, text="取消",
            command=self.destroy,
            width=10,
        ).pack(side="left", padx=6)

        tk.Button(
            btn_frame, text="▶  開始下載",
            command=self._confirm,
            bg="#28a745", fg="white",
            font=("Arial", 10, "bold"),
            relief="flat", cursor="hand2",
            width=14,
        ).pack(side="left", padx=6)

    def _build_format_row(self, parent: tk.Frame, idx: int, vf: VideoFormat):
        """繪製單一畫質選項列"""
        row = tk.Frame(parent, bg="#f5f5f5")
        row.pack(fill="x", padx=4, pady=2)

        # 單選按鈕 + 解析度標籤
        rb = tk.Radiobutton(
            row,
            text=vf.label,
            variable=self._selected_idx,
            value=idx,
            bg="#f5f5f5",
            font=("Consolas", 10),
            anchor="w",
            width=18,
        )
        rb.pack(side="left")

        # 相容性標示
        compat_color = self._COMPAT_COLOR.get(vf.compat, "#888")
        tk.Label(
            row,
            text=f"● {vf.compat_label}",
            fg=compat_color,
            bg="#f5f5f5",
            font=("Arial", 9, "bold"),
        ).pack(side="left", padx=(4, 0))

        # 編碼資訊（輔助說明，較小字）
        codec_info = f"{vf.vcodec.split('.')[0]} / {vf.acodec.split('.')[0]}"
        tk.Label(
            row,
            text=f"  ({codec_info})",
            fg="#aaa",
            bg="#f5f5f5",
            font=("Arial", 8),
        ).pack(side="left")

    def _confirm(self):
        idx = self._selected_idx.get()
        selected = self._formats[idx]
        needs_transcode = (
            self._transcode_var.get()
            and selected.compat != DeviceCompat.FULL
        )
        self._on_confirm(selected, needs_transcode)
        self.destroy()

    def _center(self, parent: tk.Tk):
        self.update_idletasks()
        pw = parent.winfo_x() + parent.winfo_width() // 2
        ph = parent.winfo_y() + parent.winfo_height() // 2
        w, h = self.winfo_width(), self.winfo_height()
        self.geometry(f"+{pw - w // 2}+{ph - h // 2}")


# ─────────────────────────────────────────────
#  主視窗
# ─────────────────────────────────────────────

class MainWindow:
    """
    主視窗 View。
    只負責顯示與輸入，透過 DownloadCoordinator 與業務邏輯溝通。
 
    下載流程：
      1. 使用者點「選擇畫質 & 下載」→ 呼叫 coordinator.fetch_formats()
      2. Coordinator 背景解析完成 → 呼叫 on_formats_ready callback
      3. UI 顯示 FormatPickerDialog，使用者選擇畫質
      4. 使用者確認 → 呼叫 coordinator.start()，傳入選定的 VideoFormat
    """

    def __init__(self, root: tk.Tk, coordinator: DownloadCoordinator):
        self.root = root
        self.coordinator = coordinator
        self.output_path = os.path.join(os.path.expanduser("~"), "Downloads")

        self.root.title("影片下載器")
        self.root.geometry("720x560")
        self.root.resizable(True, True)

        self._build_ui()

    # ─────────────────────────────────────────
    #  UI 建構
    # ─────────────────────────────────────────

    def _build_ui(self):
        pad = dict(padx=20, pady=6)

        tk.Label(
            self.root, text="🎬 影片下載器", font=("Arial", 17, "bold")
        ).pack(pady=(14, 4))

        # 網址輸入
        url_frame = tk.Frame(self.root)
        url_frame.pack(fill="x", **pad)
        tk.Label(url_frame, text="影片網址:", width=9, anchor="w").pack(side="left")
        self.url_var = tk.StringVar()
        tk.Entry(url_frame, textvariable=self.url_var, font=("Arial", 10)).pack(
            side="left", expand=True, fill="x", padx=(4, 0)
        )

        # 儲存路徑
        path_frame = tk.Frame(self.root)
        path_frame.pack(fill="x", **pad)
        tk.Label(path_frame, text="儲存路徑:", width=9, anchor="w").pack(side="left")
        self.path_label = tk.Label(
            path_frame, text=self.output_path, fg="#1a6bd1",
            anchor="w", wraplength=500, justify="left",
        )
        self.path_label.pack(side="left", expand=True, fill="x", padx=(4, 0))
        tk.Button(path_frame, text="瀏覽", command=self._select_path).pack(side="right")

        # 下載設定
        opt_frame = tk.LabelFrame(self.root, text="下載設定", padx=12, pady=8)
        opt_frame.pack(fill="x", **pad)
        self.audio_only_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            opt_frame, text="僅下載 MP3 音訊", variable=self.audio_only_var,
            command=self._on_audio_only_toggled,
        ).grid(row=0, column=0, sticky="w")

        # 日誌
        tk.Label(self.root, text="任務日誌:", anchor="w").pack(anchor="w", padx=20)
        log_frame = tk.Frame(self.root)
        log_frame.pack(fill="both", expand=True, padx=20, pady=4)
        self.log_text = tk.Text(
            log_frame, height=12, state="disabled",
            font=("Consolas", 9), bg="#1e1e1e", fg="#d4d4d4",
            insertbackground="white",
        )
        scrollbar = tk.Scrollbar(log_frame, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.log_text.pack(side="left", fill="both", expand=True)

        # 按鈕列
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=12)

        # 選擇畫質 & 下載（主要流程）
        self.download_btn = tk.Button(
            btn_frame,
            text="🔍 選擇畫質 & 下載",
            command=self._on_pick_format_clicked,
            bg="#28a745", fg="white", font=("Arial", 11, "bold"),
            relief="flat", cursor="hand2",
        )
        self.download_btn.pack(side="left", ipadx=20, ipady=4, padx=6)

        # 快速下載（自動選最佳相容畫質，略過選擇）
        self.quick_btn = tk.Button(
            btn_frame,
            text="▶  快速下載（自動相容）",
            command=self._on_quick_download_clicked,
            bg="#1a6bd1", fg="white", font=("Arial", 10),
            relief="flat", cursor="hand2",
        )
        self.quick_btn.pack(side="left", ipadx=12, ipady=4, padx=6)

    # ─────────────────────────────────────────
    #  UI 事件處理
    # ─────────────────────────────────────────

    def _select_path(self):
        path = filedialog.askdirectory(initialdir=self.output_path)
        if path:
            self.output_path = path
            self.path_label.config(text=path)

    def _on_audio_only_toggled(self):
        """切換為 MP3 模式時，隱藏選擇畫質按鈕（音訊不需選畫質）"""
        if self.audio_only_var.get():
            self.download_btn.config(state="disabled")
            self.quick_btn.config(text="▶  下載 MP3")
        else:
            self.download_btn.config(state="normal")
            self.quick_btn.config(text="▶  快速下載（自動相容）")

    def _on_pick_format_clicked(self):
        """解析畫質清單 → 顯示選擇對話框"""
        self._clear_log()
        self._set_busy(True)

        self.coordinator.fetch_formats(
            url=self.url_var.get(),
            on_log=self._safe_log,
            on_formats_ready=self._safe_formats_ready,
            on_error=self._safe_fetch_error,
        )

    def _on_quick_download_clicked(self):
        """略過畫質選擇，直接以自動相容模式下載"""
        self._clear_log()
        self._set_busy(True)

        # 根據 UI 勾選狀態轉換為 MediaType + ContainerPreference
        if self.audio_only_var.get():
            media_type = MediaType.AUDIO
            container  = ContainerPreference.MP3
        else:
            media_type = MediaType.VIDEO
            container  = ContainerPreference.AUTO

        self.coordinator.start(
            url=self.url_var.get(),
            output_path=self.output_path,
            media_type=media_type,
            container=container,
            on_log=self._safe_log,
            on_task_update=self._safe_task_update,
            on_complete=self._safe_on_complete,
            selected_format=None,    # 自動選最佳相容
            needs_transcode=False,
        )

    def _on_format_confirmed(self, selected: Optional[VideoFormat], needs_transcode: bool):
        """使用者在對話框確認畫質後（或自動模式跳過對話框時），啟動下載"""
        self.coordinator.start(
            url=self.url_var.get(),
            output_path=self.output_path,
            media_type=MediaType.VIDEO,
            container=ContainerPreference.AUTO,
            on_log=self._safe_log,
            on_task_update=self._safe_task_update,
            on_complete=self._safe_on_complete,
            selected_format=selected,
            needs_transcode=needs_transcode,
        )

    # ─────────────────────────────────────────
    #  Thread-safe UI 更新
    #  Coordinator 在背景執行緒呼叫 callback，
    #  必須透過 root.after() 切回主執行緒才能安全更新 UI
    # ─────────────────────────────────────────

    def _safe_log(self, event: LogEvent):
        """接收 LogEvent，透過 after() 切回主執行緒再格式化顯示"""
        self.root.after(0, self._append_log_event, event)

    def _safe_task_update(self, task: DownloadTask):
        self.root.after(0, self._update_task_display, task)

    def _safe_on_complete(self):
        self.root.after(0, self._on_download_complete)

    def _safe_formats_ready(self, formats: List[VideoFormat], title: str):
        self.root.after(0, self._show_format_picker, formats, title)

    def _safe_fetch_error(self, message: str):
        self.root.after(0, self._on_fetch_error, message)

    # ─────────────────────────────────────────
    #  UI 狀態更新（只在主執行緒中呼叫）
    # ─────────────────────────────────────────

    def _show_format_picker(self, formats: List[VideoFormat], title: str):
        """解析完成後，在主執行緒中顯示畫質選擇對話框。
        若 formats 為空（例如 Threads 下載器不提供多畫質選擇），
        則跳過對話框，直接以自動模式啟動下載。
        """
        if not formats:
            # Threads 等平台無多畫質選單，直接自動模式下載
            self._append_log("ℹ️  此平台不支援畫質選擇，將以最佳畫質自動下載")
            self._on_format_confirmed(selected=None, needs_transcode=False)
            return

        self._set_busy(False)   # 恢復按鈕，讓使用者可以操作對話框
        FormatPickerDialog(
            parent=self.root,
            title=title,
            formats=formats,
            on_confirm=self._on_format_confirmed,
        )

    def _on_fetch_error(self, message: str):
        self._append_log(f"❌ {message}")
        self._set_busy(False)

    def _append_log(self, text: str):
        """直接附加純文字（供內部使用或已格式化的字串）"""
        self.log_text.config(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _append_log_event(self, event: LogEvent):
        """將 LogEvent 格式化後附加到日誌區域。"""
        self._append_log(format_log_event(event))

    def _update_task_display(self, task: DownloadTask):
        icon = TASK_STATUS_ICON.get(task.status, "•")
        self._append_log(f"{icon} {task.status_text()}")

    def _on_download_complete(self):
        self._set_busy(False)
        messagebox.showinfo("完成", "下載任務已結束！")

    def _set_busy(self, busy: bool):
        state = "disabled" if busy else "normal"
        self.download_btn.config(state=state)
        self.quick_btn.config(state=state)

    def _clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")


# ─────────────────────────────────────────────
#  程式進入點
# ─────────────────────────────────────────────

def main():
    coordinator = DownloadCoordinator.create_default()

    root = tk.Tk()
    MainWindow(root, coordinator)
    root.mainloop()


if __name__ == "__main__":
    main()