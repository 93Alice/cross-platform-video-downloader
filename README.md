# 跨平台影音下載器

從 YouTube、Instagram、Facebook、Threads 下載影片或音訊的工具，提供 **Tkinter 桌面視窗** 與 **LINE Bot** 兩種操作介面。

---

## 專案結構

```
.
├── app/
│   ├── coordinator.py   # 應用層核心，協調下載流程與執行緒
│   ├── session.py       # 多輪互動的中間狀態（供 LINE Bot 使用）
│   └── transcoder.py    # FFmpeg 轉碼服務（MP3、H.264）
├── core/
│   └── models.py        # 共用資料模型與例外定義
├── downloader/
│   ├── base.py          # 下載器抽象介面與 yt-dlp 共用基底
│   ├── registry.py      # 下載器註冊表，依 URL 自動路由
│   ├── ytdlp.py         # YouTube 下載器
│   ├── instagram.py     # Instagram 下載器
│   ├── facebook.py      # Facebook 下載器
│   └── threads.py       # Threads 下載器（純 requests，不依賴 yt-dlp）
├── ui/
│   ├── ui_tkinter.py    # Tkinter 桌面視窗介面
│   ├── ui_linebot.py    # LINE Bot 介面（Flask）
│   └── utils.py         # UI 層共用工具（emoji 映射、日誌格式化）
├── requirements.txt
└── .env
```

---

## 環境需求

- Python 3.x
- FFmpeg（需另行安裝，轉碼與音訊提取需要）

### 安裝 Python 套件

```bash
pip install -r requirements.txt
```

### 安裝 FFmpeg

FFmpeg 為系統層依賴，需另行安裝。未安裝時，音訊提取與 H.264 轉碼功能將無法使用。

1. 前往 [https://ffmpeg.org/download.html](https://ffmpeg.org/download.html) 下載對應平台的版本
2. 解壓縮後，將其 `bin` 資料夾路徑加入系統環境變數 `Path`

**Windows 加入 Path 步驟：**

1. 在搜尋列輸入「編輯系統環境變數」
2. 點擊「環境變數」→ 在「系統變數」中找到 `Path` → 點擊「編輯」
3. 點擊「新增」，輸入 FFmpeg 的 `bin` 資料夾完整路徑（例如 `C:\ffmpeg\bin`）
4. 一路點擊「確定」，重啟終端機後生效

---

## 啟動方式

### Tkinter 桌面視窗

```bash
python -m ui.ui_tkinter
```

### LINE Bot

```bash
python -m ui.ui_linebot
```

LINE Bot 需搭配公開 HTTPS 端點（使用 Cloudflare Tunnel 建立本機到公網的加密隧道）。詳細設定步驟見下方「LINE Bot 完整設定教學」。

### LINE Bot 一鍵啟動（Windows）

專案提供 `start_bot.bat`，在 Windows 上以一個指令完成所有啟動步驟：

```
雙擊 start_bot.bat
```

或在終端機執行：

```bat
start_bot.bat
```

**執行後會自動依序：**

1. 從 `.env` 讀取 `LINE_CONSOLE_URL`（若未設定，預設使用 `https://developers.line.biz/console/`）
2. 進入虛擬環境（`.venv`）並啟動 Flask 伺服器
3. 等待 2 秒後開啟 Cloudflare 隧道
4. 自動開啟瀏覽器導向 LINE Developers 控制台

**啟動完成後，手動完成最後一步：**

1. 從「Cloudflare-Tunnel」視窗複製以 `.trycloudflare.com` 結尾的網址
2. 在 LINE Developers Console → **Messaging API** → **Webhook URL** 填入，並在網址尾端加上 `/callback`

```
❌ 錯誤格式： https://xxxx.trycloudflare.com
✅ 正確格式： https://xxxx.trycloudflare.com/callback
```

> **注意：** 每次重新執行 `start_bot.bat`，Cloudflare 都會產生新的網址，需重新更新 Webhook URL。

---

## 環境變數設定（LINE Bot）

建立 `.env` 檔案並填入以下內容：

```env
LINE_CHANNEL_ACCESS_TOKEN=你的 Channel Access Token
LINE_CHANNEL_SECRET=你的 Channel Secret
SAVE_DIRECTORY=downloads   # 選填，預設為 downloads
FLASK_PORT=5000            # 選填，預設為 5000
LINE_CONSOLE_URL=你專案的具體網址  # 選填，start_bot.bat 啟動時自動開啟此網址
```

---

## LINE Bot 完整設定教學

`ui_linebot.py` 使用 Flask 在本機建立 HTTP 伺服器（預設 `localhost:5000`），接收 LINE 官方伺服器的 Webhook 事件。由於家用電腦通常位於內網且 LINE 要求 HTTPS，需透過 **Cloudflare Tunnel** 建立本機到公網的加密隧道。

```
LINE 伺服器 (公網)
    ↓ (1. 傳送 HTTPS POST /callback)
Cloudflare 邊緣節點 (https://xxxx.trycloudflare.com)
    ↓ (2. 經由 cloudflared 預先建立的加密隧道轉發)
cloudflared.exe (本機，負責維持隧道並轉發請求)
    ↓ (3. 轉發至本機 Port)
Flask 伺服器 (localhost:5000/callback)
    ↓ (4. 呼叫程式邏輯)
ui_linebot.py → coordinator → yt-dlp / ffmpeg
```

### Step 0. 取得 LINE Bot 憑證

1. 前往 [LINE Developers Console](https://developers.line.biz/) 並登入
2. 建立一個 **Provider**（服務提供者）
3. 在 Provider 下點擊 **Create a new channel**，選擇 **Messaging API**
4. 填寫必要資訊後，進入 Channel 設定頁面，取得兩項憑證：
    - **Channel Secret**：在 **Channel settings** 頁籤最下方
    - **Channel Access Token**：在 **Messaging API** 頁籤最下方，點擊 **Issue** 產生
5. 同樣在 **Messaging API** 頁籤中：
    - 將 **Use webhook** 切換為 **Enabled**
    - 關閉 **Auto-reply messages**（避免 LINE 預設回覆干擾 Bot 邏輯）

### Step 1. 設定環境變數

編輯 `.env`，填入 Step 0 取得的憑證：

```ini
LINE_CHANNEL_ACCESS_TOKEN=你的_Channel_Access_Token
LINE_CHANNEL_SECRET=你的_Channel_Secret
SAVE_DIRECTORY=downloads
FLASK_PORT=5000
```

### Step 2. 安裝 cloudflared

LINE 要求 Webhook 必須使用 HTTPS，需透過 cloudflared 將本機服務暴露至公網。

**Windows：**

1. 下載 [cloudflared 官方執行檔 (.exe)](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)
2. 將檔案重新命名為 `cloudflared.exe`，移動至記得住的資料夾（例如 `C:\tools`）
3. 將該資料夾路徑加入系統環境變數 `Path`：
    - 搜尋列輸入「編輯系統環境變數」→ 環境變數 → 系統變數 → `Path` → 編輯 → 新增
    - 輸入 `C:\tools`，一路點擊「確定」，重啟終端機
4. 在終端機執行 `cloudflared --version`，出現版本號代表安裝成功

**macOS：**

```bash
brew install cloudflare/cloudflare/cloudflared
```

### Step 3. 啟動 Flask 伺服器

```bash
python -m ui.ui_linebot
```

終端機顯示 `* Running on http://127.0.0.1:5000` 代表 Flask 已就緒。

### Step 4. 開啟 Cloudflare Tunnel

另開一個終端機視窗，執行：

```bash
cloudflared tunnel --url http://localhost:5000
```

畫面輸出中找到以 `.trycloudflare.com` 結尾的網址，例如：

```
Your quick Tunnel has been created! Visit it at:
https://random-words.trycloudflare.com
```

### Step 5. 綁定 Webhook URL

1. 回到 LINE Developers Console → 你的 Channel → **Messaging API** 頁籤
2. 在 **Webhook URL** 欄位填入 Cloudflare 網址並加上 `/callback`：
    ```
    https://random-words.trycloudflare.com/callback
    ```
3. 點擊 **Update**，再點擊 **Verify**，顯示 **Success** 代表連線成功

### 注意事項

- **網址每次都會變動**：TryCloudflare 為免費臨時隧道，每次重新執行指令都會產生新網址，必須手動回 LINE Developers Console 更新 Webhook URL
- **電腦休眠或關機**：隧道會斷開，LINE Bot 將無法接收訊息
- **關閉隧道**：在終端機按下 `Ctrl + C`，網址立即失效

---

## 功能說明

### Tkinter 介面

- **選擇畫質 & 下載**：解析影片所有可用畫質，以對話框讓使用者選擇後下載
    - 顯示每個畫質的解析度、預估檔案大小、視訊與音訊編碼
    - 以顏色區分相容性：綠色（全平台相容）、橘色（iOS 不支援）
    - 選擇 iOS 不支援的畫質時，可勾選「自動轉碼為 H.264」
- **快速下載（自動相容）**：略過畫質選擇，自動以最佳 H.264 相容格式下載
- **僅下載 MP3 音訊**：勾選後以音訊模式下載，輸出 MP3
- **自訂儲存路徑**：可透過「瀏覽」按鈕選擇輸出資料夾
- **即時任務日誌**：下載進度即時顯示於視窗內的日誌區域

### LINE Bot 介面

- **傳送影片網址**：Bot 自動下載影片，完成後回傳手機可直接點擊的下載連結
- **傳送語音訊息**：Bot 將 LINE 語音（`.m4a`）備份至本機並轉換為 MP3，完成後回傳下載連結
- **`/download/<filename>` 路由**：供手機透過網址直接下載已備份的檔案

---

## 相容性說明

各平台下載後的相容性由下載器層自動計算：

- **全平台相容**：H.264 視訊 + AAC 音訊，可在 iOS、Android、PC 播放
- **iOS 不支援**：VP9 或 AV1 等編碼，iOS 無法播放

YouTube 與 Instagram 下載器在自動模式下優先選擇 H.264 + AAC 格式；Tkinter 介面在手動選擇不相容畫質時提供轉碼選項。
