# =============================================================================
# yt_final / Makefile
# =============================================================================

VENV = .venv
FLASK_PORT ?= 5000
NGROK_PORT ?= $(FLASK_PORT)

# 偵測作業系統並設定路徑與編碼指令
ifeq ($(OS), Windows_NT)
    BIN = $(VENV)\Scripts
    PYTHON = $(BIN)\python.exe
    PIP = $(PYTHON) -m pip
    # Windows CMD 切換編碼至 UTF-8 的指令
    SET_UTF8 = @chcp 65001 > nul
# 用來標記環境是否已安裝套件的隱藏檔案
    INSTALLED_FLAG = $(VENV)\installed.flag	
else
    BIN = $(VENV)/bin
    PYTHON = $(BIN)/python
    PIP = $(PYTHON) -m pip
    SET_UTF8 = 
	INSTALLED_FLAG = $(VENV)/installed.flag
endif

.PHONY: help install run bot ngrok clean check-env update dev init

# 說明文件
help:
	$(SET_UTF8)
	@echo "--- 專案管理指令 ---"
	@echo "  make install      - 建立虛擬環境(.venv\Scripts\activate)並安裝相依套件(pip install -r requirements.txt)"
	@echo "  make update       - 強制重新讀取 requirements.txt 更新環境"
	@echo "  make run          - 啟動 Tkinter 桌面 UI(若環境改變會自動更新套件)"
	@echo "  make dev          - [開發專用] 一鍵啟動 Bot 與 ngrok (雙視窗)"
	@echo "  make bot          - 啟動 LINE Bot 伺服器 (PORT=$(FLASK_PORT))"
	@echo "  make ngrok        - 啟動 ngrok (對外公開 $(NGROK_PORT))"
	@echo "  make check-env         - 檢查路徑指向(你的專案/.venv/...)"
	@echo "  make clean        - 刪除虛擬環境與暫存檔"

# 初始化 .env 檔案 (如果不存在)
init:
	$(SET_UTF8)
	@if not exist .env ( \
		echo LINE_CHANNEL_SECRET=your_secret > .env && \
		echo LINE_CHANNEL_ACCESS_TOKEN=your_token >> .env && \
		echo .env 範本已建立，請填入金鑰。 \
	)

# 自動判斷邏輯：如果 requirements.txt 比 flag 新，就執行安裝
$(INSTALLED_FLAG): requirements.txt
	$(SET_UTF8)
	@if not exist $(VENV) ( \
		echo 正在建立虛擬環境... && \
		python -m venv $(VENV) \
	)
	@echo 偵測到 requirements.txt 變動，正在更新套件...
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	@echo . > $(INSTALLED_FLAG)

# 提供手動更新指令
update:
	$(SET_UTF8)
	@echo 強制更新環境...
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt
	@echo . > $(INSTALLED_FLAG)

# 主要執行指令 (會先觸發 $(INSTALLED_FLAG) 的檢查)
install: $(INSTALLED_FLAG)
	@echo 環境已是最新狀態。

run: $(INSTALLED_FLAG)
	$(PYTHON) -m ui.ui_tkinter

# 一鍵雙開：Windows 下會彈出新視窗跑 ngrok
dev: $(INSTALLED_FLAG)
	$(SET_UTF8)
	@echo 啟動 LINE Bot 開發模式...
ifeq ($(OS), Windows_NT)
	start cmd /k "echo 正在啟動 ngrok... && ngrok http $(NGROK_PORT)"
	$(PYTHON) -m ui.ui_linebot
else
	ngrok http $(NGROK_PORT) & $(PYTHON) -m ui.ui_linebot
endif	

# bot: $(INSTALLED_FLAG)
# 	$(PYTHON) -m ui.ui_linebot

bot: $(INSTALLED_FLAG)
ifeq ($(OS), Windows_NT)
	@echo 正在調用一鍵啟動腳本...
	start_bot.bat
else
	@echo "非 Windows 環境，僅啟動後端服務..."
	$(PYTHON) -m ui.ui_linebot
endif

ngrok:
	$(SET_UTF8)
	@echo "啟動 ngrok..."
	ngrok http $(NGROK_PORT)	

check-env:
	$(SET_UTF8)
	$(PYTHON) -c "import sys; print('Python Path:', sys.executable)"	

clean:
	$(SET_UTF8)
	@echo 清理中...
	@if exist $(VENV) rd /s /q $(VENV)
	@if exist __pycache__ rd /s /q __pycache__

