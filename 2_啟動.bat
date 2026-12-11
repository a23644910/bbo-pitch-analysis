@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%1"=="--after-update" timeout /t 3 /nobreak >nul
if not exist ".venv\Scripts\python.exe" goto noinstall
rem v2.0.55 notes (keep every line above :noinstall plain ASCII):
rem - The collector asks Windows for admin rights itself: the game runs as admin, and a normal
rem   collector cannot see the keys you press in the game. 2b_*.bat or BBO_NO_ADMIN skips that.
rem - In 2.0.54 cmd misread a long Chinese comment line here and its admin check let it through.
rem - Everything after python stays on the same line, so an update that replaces this file
rem   while it runs cannot change what cmd reads next.
rem - Exit code 75: the collector reopened itself (as admin, or after an update), so just close.
".venv\Scripts\python.exe" engine\bbo_collector.py %* & if errorlevel 75 (exit /b 0) else (pause & exit /b 0)
:noinstall
echo 還沒安裝，請先執行「1_第一次安裝.bat」
pause
exit /b 1
