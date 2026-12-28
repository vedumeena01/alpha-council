@echo off
rem Double-click during market hours. Asks for the Dhan client ID and token. Orders stay virtual.
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\launch_paper_terminal.ps1 -Mode RealMarket %*
pause
