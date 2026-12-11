@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%1"=="--after-update" timeout /t 3 /nobreak >nul
if not exist ".venv\Scripts\python.exe" goto noinstall
rem 遊戲（AceClient.exe）是用系統管理員權限在跑（12/11 筆電查到），收集器也要用系統管理員權限，才收得到你在遊戲裡按的鍵（v2.0.54）
rem 已經是系統管理員（例如更新完自動重開）就直接開；設了環境變數 BBO_NO_ADMIN 就不要求
if defined BBO_NO_ADMIN goto run
fltmc >nul 2>&1
if not errorlevel 1 goto run
echo 收集器要用系統管理員權限開（遊戲是用系統管理員權限在跑，不然收不到你在遊戲裡按的鍵）。
echo Windows 會問一次，按「是」；按「否」就照一般權限開，只是收不到按鍵。
set "BBO_BAT=%~f0"
set "BBO_ARGS=%*"
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $q=[char]34; Start-Process -FilePath $env:ComSpec -ArgumentList ('/c ' + $q + $q + $env:BBO_BAT + $q + ' ' + $env:BBO_ARGS + $q) -Verb RunAs -ErrorAction Stop; exit 0 } catch { exit 1 }"
if errorlevel 1 goto run
exit /b 0
:run
".venv\Scripts\python.exe" engine\bbo_collector.py %*
pause
exit /b 0
:noinstall
echo 還沒安裝，請先執行「1_第一次安裝.bat」
pause
exit /b 1
