@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
rem 把直播的一小段放到雲端硬碟給 Claude 看。點兩下，貼網址和時間；也可以把錄影檔拖到這個檔案上

echo === 傳影片片段給 Claude 看 ===
set "SRC=%~1"
if not defined SRC (
  echo 貼上 YouTube 網址：
  set /p "SRC=> "
)
if defined SRC set "SRC=!SRC:"=!"
if not defined SRC goto done
set "T1="
set "T2="
set /p "T1=從哪裡開始（例 1:44:49）> "
set /p "T2=到哪裡（直接按 Enter＝往後 10 分鐘或到結束）> "
if not defined T1 (
  ".venv\Scripts\python.exe" tools\send_clip.py "!SRC!"
) else (
  ".venv\Scripts\python.exe" tools\send_clip.py "!SRC!" "!T1!" "!T2!"
)

:done
echo.
pause
