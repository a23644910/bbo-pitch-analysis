@echo off
rem Start the collector without asking for admin rights (it then cannot see the keys you press in the game).
rem ASCII only: the for loop finds 2_*.bat (the normal start file) next to this one.
set "BBO_NO_ADMIN=1"
for %%f in ("%~dp02_*.bat") do call "%%~ff" %*
