@echo off
rem Emergency stop. Cancels waiting paper orders and takes no new entry. Holdings keep their stops.
cd /d "%~dp0.."
.venv\Scripts\python.exe -m alphacouncil.live halt --db live_paper.sqlite3
if exist momentum_paper.sqlite3 .venv\Scripts\python.exe -m alphacouncil.live halt --db momentum_paper.sqlite3
pause
