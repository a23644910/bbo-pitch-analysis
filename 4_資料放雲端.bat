@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 把投手卡資料庫放到雲端硬碟（Google 雲端硬碟電腦版或 OneDrive），筆電和桌機共用。
rem 每場的截圖還是留在各自電腦。要改回只用這台：4_資料放雲端.bat --off
if not exist ".venv\Scripts\python.exe" (
  echo 還沒安裝，請先執行「1_第一次安裝.bat」
  pause
  exit /b 1
)
".venv\Scripts\python.exe" engine\cloud_setup.py %*
pause
