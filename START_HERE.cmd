@echo off
rem Double-click to see Alpha Council work on recorded NSE prices. The first start needs Python and the internet once.
cd /d "%~dp0"
set "RUN=.venv\Scripts\python.exe"
if not exist requirements.txt (
    echo The other files are missing. Extract the whole ZIP file first, then open START_HERE.cmd in the new folder.
    goto failed
)
rem pip installs the project itself last, so this import proves that the setup finished. -I leaves this folder out.
"%RUN%" -I -c "import alphacouncil" >nul 2>&1 && goto start

echo Setting up Alpha Council. This happens once and takes a minute or two.
"%RUN%" -m pip --version >nul 2>&1 && goto packages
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
