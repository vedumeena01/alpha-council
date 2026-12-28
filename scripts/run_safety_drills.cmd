@echo off
rem Break things on purpose in a temporary copy and show how the engine reacts. No account or internet needed.
cd /d "%~dp0.."
chcp 65001 >nul
set PYTHONUTF8=1
.venv\Scripts\python.exe -m alphacouncil.live drills --pause 1.5
pause
