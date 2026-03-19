"""
FFmpeg 轉碼服務
 
職責：
  - 檢查系統 FFmpeg 可用性（含快取機制）
  - 將音訊轉碼為 MP3（例如 LINE 語音 .m4a → .mp3）
  - 將影片重新編碼為全平台相容的 H.264 + AAC
 
設計原則：
  - 快取（cached）：is_available() 結果快取於 _is_ready，避免每次操作都重跑 subprocess
  - 可注入（injectable）：透過 DownloadCoordinator 的建構子注入，便於測試與替換
  - 不依賴任何下載器：純粹的本機轉碼工具，與下載來源完全解耦
 
位置說明：
  TranscoderService 的職責是「本機 FFmpeg 轉碼」，與「從網路平台下載影片」無關。
  歸屬 app/ 套件，與 DownloadCoordinator、DownloadSession 並列，
  反映其「應用層基礎設施服務」的本質。
"""
from __future__ import annotations

import os
import subprocess
from typing import Callable, Optional

from core.models import DependencyError, TranscodeError


class TranscoderService:
    """
    專門處理所有 FFmpeg 相關邏輯的服務類別。
 
    效能優化：
      - is_available() 具備快取機制，True 的結果不再重複檢查
      - _require_ffmpeg() 在快取為失敗時會清除快取重試一次，防止程式執行中才安裝的情況
      - _run_ffmpeg 使用 subprocess.Popen 串流讀取日誌，降低記憶體消耗並提供即時反饋
 
    使用方式：
      transcoder = TranscoderService()
      mp3_path = transcoder.convert_to_mp3("/path/to/audio.m4a", on_progress=print)
      h264_path = transcoder.reencode_to_h264("/path/to/video.webm", on_progress=print)
    """

    def __init__(self):
        # None 代表尚未檢查；True / False 代表快取的檢查結果
        self._is_ready: Optional[bool] = None

    # ─────────────────────────────────────────
    #  公開方法
    # ─────────────────────────────────────────

    def is_available(self) -> bool:
        """
        檢查系統是否已安裝 FFmpeg（具備快取機制）。
 
        回傳 True 表示 ffmpeg 可執行；False 表示找不到或無法執行。
        結果會被快取，後續呼叫不再重複執行 subprocess，降低系統開銷。
        可在下載前預先呼叫，提早給出友善錯誤訊息。
        """
        if self._is_ready is True:
            return True

        try:
            subprocess.run(
                ["ffmpeg", "-version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            self._is_ready = True
            return True
        except (FileNotFoundError, subprocess.CalledProcessError):
            self._is_ready = False
            return False

    def convert_to_mp3(
        self,
        input_path: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> str:
        """
        將本機音訊檔（例如 LINE 語音 .m4a）透過 FFmpeg 轉碼為 .mp3。
 
        輸出路徑與輸入路徑相同，僅副檔名改為 .mp3。
 
        Args:
            input_path:   來源音訊檔的絕對路徑
            on_progress:  進度回呼，接收進度訊息字串
 
        Returns:
            轉碼完成的 .mp3 檔案路徑
 
        Raises:
            FileNotFoundError: 來源檔案不存在
            DependencyError:   系統未安裝 FFmpeg
            TranscodeError:    FFmpeg 執行失敗（含 returncode 與 stderr）
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"找不到來源檔案：{input_path}")

        self._require_ffmpeg()

        output_path = os.path.splitext(input_path)[0] + ".mp3"

        if on_progress:
            on_progress(f"🔄 開始轉檔：{os.path.basename(input_path)} → .mp3")

        self._run_ffmpeg(
            cmd=[
                "ffmpeg", "-y",
                "-i", input_path,
                "-vn",
                "-ar", "44100",
                "-ac", "2",
                "-b:a", "192k",
                output_path,
            ],
            task_name="音訊轉 MP3",
            on_progress=on_progress,
        )

        if on_progress:
            on_progress(f"✅ 轉檔完成：{os.path.basename(output_path)}")

        return output_path

    def reencode_to_h264(
        self,
        input_path: str,
        on_progress: Optional[Callable[[str], None]] = None,
        delete_source: bool = True,
    ) -> str:
        """
        將影片以 libx264（CRF 23、preset fast）+ AAC 128k 重新編碼，輸出為 .mp4。
 
        適用情境：使用者選擇了非 H.264 畫質（例如 VP9 / AV1），
        但希望輸出檔案能在 iOS / Android / PC 上播放。
 
        Args:
            input_path:    來源影片檔的絕對路徑
            on_progress:   進度回呼，接收進度訊息字串
            delete_source: 重新編碼成功後是否刪除原始來源檔（預設 True）
 
        Returns:
            重新編碼完成的 _h264.mp4 檔案路徑
 
        Raises:
            FileNotFoundError: 來源檔案不存在
            DependencyError:   系統未安裝 FFmpeg
            TranscodeError:    FFmpeg 執行失敗
        """
        if not os.path.exists(input_path):
            raise FileNotFoundError(f"找不到來源檔案：{input_path}")

        self._require_ffmpeg()

        output_path = os.path.splitext(input_path)[0] + "_h264.mp4"

        if on_progress:
            on_progress("🔄 正在重編碼為 H.264（此步驟較慢，請耐心等候）...")

        try:
            self._run_ffmpeg(
                cmd=[
                    "ffmpeg", "-y",
                    "-i", input_path,
                    "-c:v", "libx264", "-preset", "fast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "128k",
                    output_path,
                ],
                task_name="影片重編碼為 H.264",
                on_progress=on_progress,
            )
        except Exception as e:
            # 轉碼失敗時確保清理殘留的不完整輸出檔
            if os.path.exists(output_path):
                try:
                    os.remove(output_path)
                except OSError:
                    pass
            raise e

        if on_progress:
            on_progress(f"✅ 重編碼完成：{os.path.basename(output_path)}")

        if delete_source:
            try:
                os.remove(input_path)
            except OSError:
                # OSError 涵蓋「檔案已不存在」、「權限不足」等刪除失敗情境。
                # 原始檔殘留不影響轉碼結果的正確性，故靜默忽略，避免遮蓋主流程。
                pass

        return output_path

    # ─────────────────────────────────────────
    #  私有輔助方法
    # ─────────────────────────────────────────

    def _require_ffmpeg(self) -> None:
        """
        確認 FFmpeg 可用，否則拋出 DependencyError。
        由各公開方法在執行前呼叫，統一錯誤訊息格式。
        """
        if not self.is_available():
            self._is_ready = None
            if not self.is_available():
                raise DependencyError(
                    "系統未安裝 FFmpeg，無法執行轉碼作業。\n"
                    "請先安裝 FFmpeg：https://ffmpeg.org/download.html"
                )

    def _run_ffmpeg(
        self,
        cmd: list,
        task_name: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        執行 FFmpeg 指令並統一處理錯誤。
 
        使用 Popen 串流讀取 stdout/stderr，即時將日誌傳至 UI，
        降低記憶體消耗（不須等待整個輸出完成才處理）。
 
        Args:
            cmd:         完整的 ffmpeg 指令列表（包含 'ffmpeg' 本身）
            task_name:   任務名稱，用於錯誤訊息，例如「音訊轉 MP3」
            on_progress: 可選的進度回呼，接收 ffmpeg 即時日誌行
 
        Raises:
            DependencyError: 系統未安裝 ffmpeg
            TranscodeError:  FFmpeg 回傳非零 returncode 時拋出，附帶 stderr 訊息
        """
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )

            if process.stdout:
                for line in process.stdout:
                    clean_line = line.strip()
                    if clean_line and on_progress:
                        on_progress(f"🎬 {clean_line}")

            process.wait()
            if process.returncode != 0:
                raise TranscodeError(
                    f"{task_name} 失敗（return code {process.returncode}）"
                )
        except FileNotFoundError:
            raise DependencyError(
                "系統未安裝 FFmpeg，無法執行轉碼作業。\n"
                "請先安裝 FFmpeg：https://ffmpeg.org/download.html"
            )