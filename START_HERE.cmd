@echo off
rem Double-click to see Alpha Council work on recorded NSE prices. The first start needs Python and the internet once.
cd /d "%~dp0"
set "RUN=.venv\Scripts\python.exe"
"%RUN%" -c "import fastapi, websockets, alphacouncil" >nul 2>&1 && goto start

echo Setting up Alpha Council. This happens once and takes a minute or two.
if exist "%RUN%" goto packages
set "BASE="
for %%V in (3.13 3.12 3.11 3.10) do if not defined BASE (py -%%V -c "" >nul 2>&1 && set "BASE=py -%%V")
if not defined BASE (python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "BASE=python")
if not defined BASE (
    echo Python 3.10 to 3.13 was not found. Install it from https://www.python.org/downloads/ and start again.
    goto failed
)
%BASE% -m venv .venv || goto failed
:packages
"%RUN%" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto failed

:start
call scripts\demo_recorded_market.cmd %*
exit /b

:failed
echo The setup did not finish. The reason is above.
pause
exit /b 1
