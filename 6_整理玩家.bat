@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 整理玩家資料庫：同一個人被建成好幾個編號 → 合併回一個（先列出來，你確定才合併；可以回復）
echo 先關掉收集器（2_啟動.bat 的黑色視窗）；資料庫在雲端時，另一台電腦也不要開著。
echo.
".venv\Scripts\python.exe" tools\merge_players.py
if errorlevel 1 goto end
echo.
set /p ANS=要照上面這樣合併嗎？輸入 Y 再按 Enter（其他就不合併）：
if /i not "%ANS%"=="Y" goto end
".venv\Scripts\python.exe" tools\merge_players.py --apply
:end
echo.
pause
