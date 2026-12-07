@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 用法：把自己的直播錄影檔（mp4 等）拖到這個檔案上，跟比賽時一樣逐球記錄
rem 結果在 data\video\captures\bbo_日期_時間\（report.html、issues.md）；不會寫進平常比賽的資料庫
rem 別人的影片：用 Antigravity 或命令列加 --kind other
if "%~1"=="" (
  echo 把自己的直播錄影檔拖到這個檔案上（可以一次拖好幾個），就會一球一球讀出來。
  echo 有 yt-dlp 的 .info.json 會用直播開始的時間；沒有的話時間用檔名或檔案時間。
  pause
  exit /b 1
)
:next
if "%~1"=="" goto done
echo.
echo === 讀影片 %~nx1 ===
".venv\Scripts\python.exe" engine\video_run.py "%~1" --kind own
shift
goto next
:done
echo.
echo 全部讀完了（結果在 data\video\captures）
pause
