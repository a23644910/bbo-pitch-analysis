@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 用法：把 data\captures 裡那一場（或好幾場）的資料夾（bbo_日期_時間）拖到這個檔案上
if "%~1"=="" (
  echo 把 data\captures 裡那一場的資料夾拖到這個檔案上（可以一次拖好幾場），就會用最新的辨識規則重新整理。
  pause
  exit /b 1
)
rem 可以一次拖好幾場：一場一場照順序整理
:next
if "%~1"=="" goto done
echo.
echo === 重新整理 %~nx1 ===
".venv\Scripts\python.exe" engine\reprocess.py "%~1"
shift
goto next
:done
echo.
echo 全部整理完了
pause
