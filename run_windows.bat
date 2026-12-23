@echo off
chcp 65001 >nul
setlocal

echo ============================================================
echo   Windows Computer Use AI Agent - Khoi chay 1-Click
echo ============================================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [1/4] May chua co Python. Dang tu dong cai Python 3.12 qua winget ...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    if %errorlevel% neq 0 (
        echo [LOI] Khong tu dong cai duoc Python. Hay tai tu https://python.org va chay lai.
        pause
        exit /b 1
    )
    set "PATH=%LOCALAPPDATA%\Programs\Python\Python312;%LOCALAPPDATA%\Programs\Python\Python312\Scripts;%PATH%"
)

if not exist ".venv" (
    echo [2/4] Dang tao moi truong ao .venv ...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo [3/4] Dang cai dat thu vien can thiet ...
pip install --upgrade pip >nul
pip install -r requirements.txt

echo [4/4] Dang mo giao dien dieu khien AI Agent ...
python main.py --gui
pause
