"""
Threads 專屬下載器

設計動機：
  yt-dlp 對 Threads 的支援不穩定，且 threads.com 頁面結構改版頻繁。
  本下載器直接以 requests 抓取網頁原始碼，從 og:video Meta 標籤或
  video_versions JSON 欄位提取影片 CDN 連結，再串流下載至本地。
  不依賴 yt-dlp，因此不受其版本或支援狀態影響。
"""
from __future__ import annotations

import os
import re
import time
from typing import Callable, List, Optional

import requests

from core.models import (
    DownloadOptions, VideoFormat,
    ContentNotFoundError, NetworkError,
)
from downloader.base import BaseDownloader


class ThreadsDownloader(BaseDownloader):
    """
    Threads 專屬下載器。

    解析策略（按優先度）：
      1. <meta property="og:video" content="...">    ← 公開貼文最常見
      2. "video_versions":[{"type":N,"url":"..."}]  ← 部分頁面結構使用 JSON

    限制：
      - 僅支援公開貼文；私人帳號或需登入的內容無法下載。
      - resolve_formats() 回傳空清單（無法預先取得畫質清單），
        UI 應隱藏畫質選擇功能，直接以最高畫質下載。
      - 不支援 MediaType.AUDIO（Threads 影片通常無純音訊需求）。
    """

    TAG = "threads"

    SUPPORTED_DOMAINS = ["threads.com", "threads.net"]

    _HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;"
            "q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
        ),
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "Sec-Fetch-Mode": "navigate",
    }

    def can_handle(self, url: str) -> bool:
        return any(domain in url for domain in self.SUPPORTED_DOMAINS)

    def resolve_title(self, url: str) -> str:
        """
        從 og:title 或 og:description 提取貼文標題。
        無法解析時回傳預設字串。
        """
        try:
            resp = requests.get(url, headers=self._HEADERS, timeout=15)
            resp.raise_for_status()
            m = re.search(r'<meta property="og:title" content="(.*?)"', resp.text)
            if m:
                return m.group(1).strip()[:80] or "Threads 影片"
        except requests.exceptions.ConnectionError as e:
            raise NetworkError(f"無法連線至 Threads：{e}")
        except requests.exceptions.Timeout:
            raise NetworkError("連線至 Threads 逾時，請稍後再試")
        except requests.exceptions.RequestException as e:
            raise NetworkError(f"Threads 網路錯誤：{e}")
        except Exception:
            pass
        return "Threads 影片"

    def resolve_formats(self, url: str) -> List[VideoFormat]:
        """
        Threads 影片無法預先取得多種畫質清單（CDN 只提供單一品質串流），
        回傳空清單，UI 應直接以自動模式下載。
        """
        return []

    def resolve_info(self, url: str) -> tuple[str, List[VideoFormat]]:
        """
        單次 HTTP 請求同時取得標題與畫質清單，消除 resolve_title() 的重複請求。

        覆寫 BaseDownloader 的預設實作（依序呼叫 resolve_title() + resolve_formats()，
        等於兩次 requests.get()）。Threads 頁面結構不穩定，請求次數越少越好，
        減少因頁面改版或網路抖動導致兩次結果不一致的風險。

        formats 固定回傳空清單（Threads CDN 只提供單一品質串流）。
        """
        try:
            resp = requests.get(url, headers=self._HEADERS, timeout=15)
            resp.raise_for_status()
            m     = re.search(r'<meta property="og:title" content="(.*?)"', resp.text)
            title = m.group(1).strip()[:80] if m else "Threads 影片"
            return title or "Threads 影片", []
        except requests.exceptions.ConnectionError as e:
            raise NetworkError(f"無法連線至 Threads：{e}")
        except requests.exceptions.Timeout:
            raise NetworkError("連線至 Threads 逾時，請稍後再試")
        except requests.exceptions.RequestException as e:
            raise NetworkError(f"Threads 網路錯誤：{e}")

    def download(
        self,
        options: DownloadOptions,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        解析 Threads 貼文網頁，提取影片 CDN 連結後串流下載。

        流程：
          1. 以瀏覽器 UA 請求頁面，取得 HTML
          2. 依序嘗試 og:video Meta 標籤 → video_versions JSON
          3. 修正 URL 中的 Unicode 跳脫字元（\\u0026 → &）
          4. 串流下載並寫入輸出目錄

        若偵測到登入導向或無法找到影片連結，拋出對應的細分異常。
        """
        _log = on_progress or (lambda msg: None)

        _log("正在連線至 Threads 頁面...")
        try:
            resp = requests.get(options.url, headers=self._HEADERS, timeout=15)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError as e:
            raise NetworkError(f"無法連線至 Threads：{e}") from e
        except requests.exceptions.Timeout:
            raise NetworkError("連線至 Threads 逾時，請稍後再試")
        except requests.exceptions.RequestException as e:
            raise NetworkError(f"Threads 網路錯誤：{e}") from e

        # 偵測是否被導向登入頁
        if "login" in resp.url:
            raise ContentNotFoundError(
                "Threads 要求登入，此貼文可能屬於私人帳號，或 Meta 已加強存取限制。"
            )

        html = resp.text

        # ── 解析影片連結 ──────────────────────────────────────────────────
        video_url: Optional[str] = None

        # 策略 1：og:video Meta 標籤
        m = re.search(r'<meta property="og:video" content="(.*?)"', html)
        if m:
            video_url = m.group(1)
            _log("從 og:video Meta 標籤解析成功")

        # 策略 2：video_versions JSON（備案）
        if not video_url:
            m = re.search(
                r'"video_versions":\[\{"type":\d+,"url":"(.*?)"\}', html
            )
            if m:
                video_url = m.group(1)
                _log("從 video_versions JSON 解析成功")

        if not video_url:
            raise ContentNotFoundError(
                "無法在頁面中找到影片連結，請確認該貼文是否包含影片，"
                "或此貼文是否為公開內容。"
            )

        # 修正 Unicode 跳脫字元（Threads CDN URL 含 & 等特殊字元）
        video_url = (
            video_url
            .replace("\\u0026", "&")
            .replace("\\u0025", "%")
            .replace("\\", "")
        )
        _log(f"影片連結：{video_url[:70]}...")

        # ── 建立輸出檔名 ──────────────────────────────────────────────────
        os.makedirs(options.output_path, exist_ok=True)
        file_name = f"threads_{int(time.time())}.mp4"
        dest = os.path.join(options.output_path, file_name)

        # ── 串流下載 ──────────────────────────────────────────────────────
        _log(f"開始串流下載，儲存至：{dest}")
        try:
            video_resp = requests.get(video_url, stream=True, timeout=60)
            video_resp.raise_for_status()

            total      = int(video_resp.headers.get("content-length", 0))
            downloaded = 0

            with open(dest, "wb") as f:
                for chunk in video_resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            pct = downloaded / total * 100
                            _log(
                                f"下載中 {pct:.1f}%  "
                                f"({downloaded // (1024*1024)} / {total // (1024*1024)} MB)"
                            )

        except requests.exceptions.ConnectionError as e:
            raise NetworkError(f"串流下載時網路中斷：{e}") from e
        except requests.exceptions.Timeout:
            raise NetworkError("串流下載逾時，請稍後再試")
        except requests.exceptions.RequestException as e:
            raise NetworkError(f"下載串流時失敗：{e}") from e

        _log(f"下載完成：{dest}")