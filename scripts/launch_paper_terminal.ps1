<#
.SYNOPSIS
    Launches the Alpha Council V2 read-only dashboard alongside either the
    real-market paper runtime or the synthetic paper-replay runtime.

.DESCRIPTION
    Strictly paper-trading only (read-only FastAPI dashboard, no live broker
    execution). RealMarket mode reads DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN from
    the environment, or asks for them with the token hidden. They are never
    saved or accepted on the command line. It checks the connection and the stock
    list first. Then a supervisor runs the bot and its alerts, restarts them after
    a crash, renews the token while the window stays open, and saves a backup and
    a report in paper_records after each session. After closing the window, start
    again with a new token. The paper account continues from -LiveDb.

    RealMarket mode also runs a second, separate virtual account in -MomentumDb.
    It follows one monthly momentum rule and shares no money with the main account.

    Recorded mode runs the same engine on recorded NSE prices with a simulated
    clock, so it works when the market is closed and needs no credentials. Every
    screen says that the prices are recorded. Each run starts a new account.

    Record mode saves completed Dhan minute candles to a file and exits. Pass that
    file to Recorded mode with -RecordedData and -RecordedConfig.

.EXAMPLE
    .\scripts\launch_paper_terminal.ps1 -Mode Replay

.EXAMPLE
    .\scripts\launch_paper_terminal.ps1 -Mode RealMarket

.EXAMPLE
    .\scripts\launch_paper_terminal.ps1 -Mode Recorded -Sessions 60 -SecondsPerSession 5
#>
[CmdletBinding()]
param(
    [ValidateSet("RealMarket", "Recorded", "Record", "Replay", "DashboardOnly")]
    [string]$Mode = "Replay",

    [string]$LiveConfig = "alpha.paper.local.json",

    [string]$LiveDb = "live_paper.sqlite3",

    [string]$MomentumDb = "momentum_paper.sqlite3",

    [string]$RecordedConfig = "config/recorded-demo.json",

    [string]$RecordedData = "alphacouncil/data/real_cache",

    [int]$Sessions = 60,

    [double]$SecondsPerSession = 5.0,

    [string]$AlertLog = "alerts.jsonl",

    [string]$ReplayDb = "paper_replay.sqlite3",

    [string]$ApiHost = "127.0.0.1",

    [int]$Port = 8000,

    [double]$IntervalSeconds = 2.0,

    [int]$Bars = 150,

    [switch]$BuildFrontend,

    [switch]$NoBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Start-Python([string[]]$Arguments) {
    # Start-Process joins arguments without quoting, which splits paths that contain spaces.
    $Quoted = $Arguments | ForEach-Object { '"' + $_ + '"' }
    $Started = Start-Process -FilePath $PythonExe -ArgumentList $Quoted -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    $null = $Started.Handle  # Windows PowerShell only keeps the exit code when the handle was read.
    $Started
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

$RuntimeProcess = $null
$ApiProcess = $null
$Prompted = $false
$SavedId = $env:DHAN_CLIENT_ID
$SavedToken = $env:DHAN_ACCESS_TOKEN

try {
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $PythonExe = $VenvPython
    } else {
        $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $PythonCmd) {
            throw "Python interpreter not found (.venv\Scripts\python.exe or python on PATH)."
        }
        $PythonExe = $PythonCmd.Source
    }

    if ($Mode -ne "Record") {
        # A second start would leave its bot running beside a dashboard that cannot open.
        $Probe = New-Object System.Net.Sockets.TcpClient
        try {
            $Taken = $Probe.ConnectAsync("127.0.0.1", $Port).Wait(1000)
        } catch {
            $Taken = $false
        } finally {
            $Probe.Dispose()
        }
        if ($Taken) {
            throw "Port $Port is already in use. Alpha Council may be open in another window. Use that window, or close it and start again."
        }
    }

    $DistIndex = Join-Path $RepoRoot "frontend\dist\index.html"
    if ($BuildFrontend -or (-not (Test-Path $DistIndex))) {
        Write-Host "[Alpha Council V2] Building frontend production bundle..." -ForegroundColor Cyan
        $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
        if ($null -eq $NpmCmd) {
            throw "frontend/dist/index.html is missing and 'npm' was not found on PATH."
        }
        $NodeModules = Join-Path $RepoRoot "frontend\node_modules"
        if (-not (Test-Path $NodeModules)) {
            & npm --prefix frontend ci
            if ($LASTEXITCODE -ne 0) {
                throw "npm ci failed with exit code $LASTEXITCODE"
            }
        }
        & npm --prefix frontend run build
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend production build failed with exit code $LASTEXITCODE"
        }
    }

    $SourceQuery = "auto"
    if ($Mode -in "RealMarket", "Record") {
        $SourceQuery = "live"
        if (($LiveConfig -eq "alpha.paper.local.json") -and (-not (Test-Path $LiveConfig))) {
            Copy-Item "config/live-account.json" $LiveConfig  # Your own copy. Git ignores it.
        }
        if (-not (Test-Path $LiveConfig)) {
            throw "Live config file not found: $LiveConfig"
        }
        if ([string]::IsNullOrWhiteSpace($env:DHAN_CLIENT_ID) -or [string]::IsNullOrWhiteSpace($env:DHAN_ACCESS_TOKEN)) {
            $Prompted = $true
            $env:DHAN_CLIENT_ID = (Read-Host "Dhan client ID").Trim()
            $Secure = Read-Host "Dhan access token (hidden)" -AsSecureString
            $env:DHAN_ACCESS_TOKEN = (New-Object System.Net.NetworkCredential("", $Secure)).Password.Trim()
        }
        Write-Host "[Alpha Council V2] Checking Dhan data access..." -ForegroundColor Cyan
        & $PythonExe -m alphacouncil.live check --config $LiveConfig
        if ($LASTEXITCODE -ne 0) {
            throw "Dhan data check failed. Confirm the token is less than 24 hours old and the Data API plan is active."
        }
        & $PythonExe -m alphacouncil.live instruments --config $LiveConfig | Out-Host
        if ($LASTEXITCODE -eq 2) {
            throw "A stock no longer matches Dhan's list. Correct its security ID in $LiveConfig before trading."
        } elseif ($LASTEXITCODE -ne 0) {
            Write-Warning "Dhan's stock list could not be checked today. The bot starts with the saved security IDs."
        }
        if ($Mode -eq "Record") {
            New-Item -ItemType Directory -Force "recorded_runs" | Out-Null
            $Recording = "recorded_runs/dhan_{0}.recording.json" -f (Get-Date -Format "yyyyMMdd_HHmmss")
            & $PythonExe -m alphacouncil.live record --config $LiveConfig --out $Recording --sessions ([Math]::Min($Sessions, 40))
            if ($LASTEXITCODE -ne 0) {
                throw "Recording failed, so no file was saved."
            }
            Write-Host "Saved. Replay it with:" -ForegroundColor Green
            Write-Host ".\scripts\launch_paper_terminal.ps1 -Mode Recorded -RecordedConfig $LiveConfig -RecordedData $Recording -Sessions $([Math]::Min($Sessions, 40)) -SecondsPerSession 15"
            return
        }
        Write-Host "[Alpha Council V2] Starting Real Market Paper Runtime (read-only Dhan market data -> $LiveDb)..." -ForegroundColor Green
        $LiveArgs = @("-m", "alphacouncil.live", "supervise", "--config", $LiveConfig, "--db", $LiveDb, "--log", $AlertLog, "--momentum-db", $MomentumDb)
        $RuntimeProcess = Start-Python $LiveArgs
        # Only the runtime needs the credentials. Values that were already set come back on exit.
        Remove-Item Env:DHAN_CLIENT_ID, Env:DHAN_ACCESS_TOKEN -ErrorAction SilentlyContinue
    } elseif ($Mode -eq "Recorded") {
        $SourceQuery = "live"
        New-Item -ItemType Directory -Force "recorded_runs" | Out-Null
        # The Dhan and Safety tab shows this result. A failed drill is shown there and does not stop the demo.
        & $PythonExe -m alphacouncil.live drills
        $LiveDb = "recorded_runs/recorded_{0}.sqlite3" -f (Get-Date -Format "yyyyMMdd_HHmmss")
        Write-Host "[Alpha Council V2] Replaying recorded NSE prices, not a live market ($RecordedData -> $LiveDb)..." -ForegroundColor Cyan
        # Invariant formatting keeps the decimal point on machines with a decimal comma.
        $Pace = $SecondsPerSession.ToString([Globalization.CultureInfo]::InvariantCulture)
        $RecordedArgs = @("-m", "alphacouncil.live", "replay", "--config", $RecordedConfig, "--data", $RecordedData, "--db", $LiveDb, "--sessions", "$Sessions", "--seconds", $Pace)
        & $PythonExe -c "import importlib.util, sys; sys.exit(importlib.util.find_spec('websockets') is None)"
        if ($LASTEXITCODE -eq 0) {
            # Prices and orders go through a local copy of Dhan. The Dhan and Safety tab counts them.
            New-Item -ItemType Directory -Force "paper_records" | Out-Null
            Remove-Item "paper_records/rehearsal.json" -ErrorAction SilentlyContinue
            $RecordedArgs += @("--rehearsal", "paper_records/rehearsal.json")
        } else {
            Write-Warning "The websockets package is missing, so prices go straight to the engine. Install it with: pip install .[dhan]"
        }
        $RuntimeProcess = Start-Python $RecordedArgs
    } elseif ($Mode -eq "Replay") {
        $SourceQuery = "sqlite"
        Write-Host "[Alpha Council V2] Starting Synthetic Paper Replay Runtime ($ReplayDb, bars=$Bars, interval=${IntervalSeconds}s)..." -ForegroundColor Cyan
        $ReplayArgs = @("-m", "alphacouncil.paper_runtime", "--db", $ReplayDb, "--bars", "$Bars", "--interval", "$IntervalSeconds")
        $RuntimeProcess = Start-Python $ReplayArgs
    }

    Write-Host "[Alpha Council V2] Starting Read-Only Dashboard API at http://${ApiHost}:${Port}/?source=${SourceQuery}..." -ForegroundColor Cyan
    $ApiArgs = @(
        "-m", "alphacouncil.api",
        "--db", $ReplayDb,
        "--live-db", $LiveDb,
        "--momentum-db", $MomentumDb,
        "--bars", "$Bars",
        "--host", $ApiHost,
        "--port", "$Port"
    )
    $ApiProcess = Start-Python $ApiArgs

    $BaseUrl = "http://${ApiHost}:${Port}/?source=${SourceQuery}"
    $HealthUrl = "http://${ApiHost}:${Port}/api/health?source=${SourceQuery}"
    $Ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        if ($ApiProcess.HasExited) {
            throw "Dashboard API exited unexpectedly with code $($ApiProcess.ExitCode)."
        }
        try {
            $Resp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 2
            if ($Resp.StatusCode -eq 200) {
                $Ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 300
        }
    }

    if ($Ready) {
        Write-Host "[Alpha Council V2] Dashboard ready at $BaseUrl" -ForegroundColor Green
        Write-Host "[Alpha Council V2] Press Ctrl+C in this window to stop processes." -ForegroundColor DarkGray
        if (-not $NoBrowser) {
            Start-Process $BaseUrl | Out-Null
        }
    } else {
        Write-Warning "Dashboard API started but /api/health did not respond within timeout ($BaseUrl)."
    }

    while ($true) {
        if ($ApiProcess.HasExited) {
            if ($Mode -ne "RealMarket") {
                throw "The dashboard stopped, so everything was stopped. Start this script again to resume the same account."
            }
            # The screen must never take the bot down with it.
            Write-Warning "The dashboard stopped and starts again. The bot kept running."
            Start-Sleep -Seconds 5
            $ApiProcess = Start-Python $ApiArgs
        }
        if ($Mode -eq "RealMarket" -and $RuntimeProcess.HasExited) {
            throw "The paper bot stopped. Start this script again to resume the same account."
        }
        if ($Mode -eq "Recorded" -and $null -ne $RuntimeProcess -and $RuntimeProcess.HasExited) {
            if ($RuntimeProcess.ExitCode -eq 0) {
                Write-Host "[Alpha Council V2] The recorded market has ended. The dashboard keeps showing its result." -ForegroundColor Green
            } else {
                Write-Warning "The recorded market stopped early. The reason is above. Close this window and start again."
            }
            $RuntimeProcess = $null
        }
        Start-Sleep -Seconds 1
    }
} finally {
    if ($Prompted) {
        Remove-Item Env:DHAN_CLIENT_ID, Env:DHAN_ACCESS_TOKEN -ErrorAction SilentlyContinue
    } else {
        $env:DHAN_CLIENT_ID = $SavedId
        $env:DHAN_ACCESS_TOKEN = $SavedToken
    }
    if ($null -ne $ApiProcess -and (-not $ApiProcess.HasExited)) {
        Write-Host "[Alpha Council V2] Stopping Dashboard API..." -ForegroundColor Yellow
        Stop-Process -Id $ApiProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if ($null -ne $RuntimeProcess -and (-not $RuntimeProcess.HasExited)) {
        Write-Host "[Alpha Council V2] Stopping paper runtime..." -ForegroundColor Yellow
        Stop-Process -Id $RuntimeProcess.Id -ErrorAction SilentlyContinue
        Start-Sleep -Milliseconds 500
        if (-not $RuntimeProcess.HasExited) {
            Stop-Process -Id $RuntimeProcess.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Pop-Location
}
