@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
rem 用法：
rem   1. 直接點兩下：可按 Enter 跑雲端 影片素材\own_streams.csv，或貼上 YouTube 播放清單／影片網址
rem   2. 把 own_streams.csv 拖到這個檔案上
rem   3. 命令列：8_批次讀直播.bat "https://www.youtube.com/playlist?list=..." [--delete-video]

if not "%~1"=="" (
  ".venv\Scripts\python.exe" tools\video_batch.py %*
  goto done
)

echo === BBO 批次讀直播 ===
echo 貼上 YouTube 播放清單網址、單支影片網址，或直接按 Enter 跑雲端 影片素材\own_streams.csv：
set "SRC="
set /p "SRC=> "
if defined SRC set "SRC=!SRC:"=!"

set "DEL_FLAG="
set "DEL_ANS="
set /p "DEL_ANS=跑完要自動刪除下載的影片檔（一部 3~4 GB）嗎？[y/N] "
if /i "!DEL_ANS!"=="y" set "DEL_FLAG=--delete-video"

echo.
if not defined SRC (
  ".venv\Scripts\python.exe" tools\video_batch.py !DEL_FLAG!
) else (
  ".venv\Scripts\python.exe" tools\video_batch.py "!SRC!" !DEL_FLAG!
)

:done
echo.
pause
