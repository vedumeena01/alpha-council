@echo off
rem Test orders in Dhan's sandbox. Needs a sandbox token from Dhan Cloud. No real money.
cd /d "%~dp0.."
set /p PRICE=Today's price of INFY: 
.venv\Scripts\python.exe -m alphacouncil.execution.broker_drill --config config/live-account.json --symbol INFY --price %PRICE%
pause
