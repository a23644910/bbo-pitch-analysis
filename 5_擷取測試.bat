@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 還沒安裝，請先執行「1_第一次安裝.bat」
  pause
  exit /b 1
)
echo 測試哪種截圖方式最省效能、字最清楚（約 1 分鐘）。
echo 先裝測試用的套件（dxcam、windows-capture；只有第一次比較久）...
".venv\Scripts\python.exe" -m pip install -q dxcam windows-capture
echo.
echo 請確認遊戲正在比賽中（看得到右上角記分板），按任意鍵開始...
pause >nul
".venv\Scripts\python.exe" tools\dev\capture_probe.py
pause
