@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 用法：把 data\captures 裡那一場的資料夾（bbo_日期_時間）拖到這個檔案上
if "%~1"=="" (
  echo 把 data\captures 裡那一場的資料夾拖到這個檔案上，就會用最新的辨識規則重新整理那一場。
  pause
  exit /b 1
)
".venv\Scripts\python.exe" engine\reprocess.py "%~1"
pause
