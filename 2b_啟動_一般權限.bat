@echo off
chcp 65001 >nul
rem 不要求系統管理員權限開收集器（2_啟動.bat 按「是」之後打不開時用；收不到你在遊戲裡按的鍵）
set "BBO_NO_ADMIN=1"
call "%~dp02_啟動.bat" %*
