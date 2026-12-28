@echo off
rem Undo stop_new_entries.cmd.
cd /d "%~dp0.."
.venv\Scripts\python.exe -m alphacouncil.live resume --db live_paper.sqlite3
pause
