@echo off
:: 切換編碼為 UTF-8 避免中文亂碼
chcp 65001 > nul
title LINE Bot 一鍵啟動工具 (VENV 版)

:: 從 .env 檔案中尋找 LINE_CONSOLE_URL 並設定為變數
for /f "tokens=1,2 delims==" %%A in (.env) do (
    if "%%A"=="LINE_CONSOLE_URL" set "LINE_CONSOLE_URL=%%B"
)

:: 設定你的 LINE Developers 控制台網址，如果 .env 沒設定，就給個預設值
if "%LINE_CONSOLE_URL%"=="" set "LINE_CONSOLE_URL=https://developers.line.biz/console/"


:: 1. 啟動 Flask 伺服器 (包含進入虛擬環境)
echo [*] 正在啟動 Flask 後端服務 (使用 .venv)...
start "LINE-Bot-Python" cmd /k "call .venv\Scripts\activate && python -m ui.ui_linebot"

:: 2. 等待 2 秒
timeout /t 2 >nul

:: 3. 啟動 Cloudflare 隧道
echo [*] 正在建立 Cloudflare 加密隧道...
start "Cloudflare-Tunnel" cmd /k "cloudflared tunnel --url http://localhost:5000"

:: 4. 自動開啟瀏覽器導向 LINE Developers
echo [*] 正在開啟 LINE Developers 控制台...
start %LINE_CONSOLE_URL%

echo.
echo ========================================================
echo   LINE Bot 服務已啟動！
echo ========================================================
echo.
echo   [ 瀏覽器已自動開啟 ]
echo   請在 LINE Developers 的 "Messaging API" 頁籤修改 Webhook：
echo.
echo   ❌ 錯誤格式： https://xxxx.trycloudflare.com
echo   ✅ 正確格式： https://xxxx.trycloudflare.com/callback
echo.
echo ========================================================
echo   請從 "Cloudflare-Tunnel" 視窗複製網址後進行更新。
echo ========================================================
echo.
pause