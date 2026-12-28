@echo off
rem Double-click to show the engine on recorded NSE prices. No account or internet needed.
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\launch_paper_terminal.ps1 -Mode Recorded %*
pause
