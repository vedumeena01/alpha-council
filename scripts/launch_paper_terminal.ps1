<#
.SYNOPSIS
    Launches the Alpha Council V2 read-only dashboard alongside either the
    real-market paper runtime or the synthetic paper-replay runtime.

.DESCRIPTION
    Strictly paper-trading only (read-only FastAPI dashboard, no live broker
    execution). Credentials for RealMarket mode (DHAN_CLIENT_ID and
    DHAN_ACCESS_TOKEN) must be set in environment variables and are never
    accepted on the command line.

.EXAMPLE
    .\scripts\launch_paper_terminal.ps1 -Mode Replay

.EXAMPLE
    $env:DHAN_CLIENT_ID = "..."
    $env:DHAN_ACCESS_TOKEN = "..."
    .\scripts\launch_paper_terminal.ps1 -Mode RealMarket -LiveConfig .\paper.config.json
#>
[CmdletBinding()]
param(
    [ValidateSet("RealMarket", "Replay", "DashboardOnly")]
    [string]$Mode = "Replay",

    [string]$LiveConfig = "",

    [string]$LiveDb = "live_paper.sqlite3",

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

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $RepoRoot

$RuntimeProcess = $null
$ApiProcess = $null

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
    if ($Mode -eq "RealMarket") {
        $SourceQuery = "live"
        if ([string]::IsNullOrWhiteSpace($LiveConfig)) {
            throw "RealMarket mode requires -LiveConfig <path-to-json-config-without-secrets>."
        }
        if (-not (Test-Path $LiveConfig)) {
            throw "Live config file not found: $LiveConfig"
        }
        if ([string]::IsNullOrWhiteSpace($env:DHAN_CLIENT_ID) -or [string]::IsNullOrWhiteSpace($env:DHAN_ACCESS_TOKEN)) {
            throw "Set DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in your environment before launching RealMarket mode."
        }
        Write-Host "[Alpha Council V2] Starting Real Market Paper Runtime (read-only Dhan market data -> $LiveDb)..." -ForegroundColor Green
        $LiveArgs = @("-m", "alphacouncil.live", "run", "--config", $LiveConfig, "--db", $LiveDb)
        $RuntimeProcess = Start-Process -FilePath $PythonExe -ArgumentList $LiveArgs -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    } elseif ($Mode -eq "Replay") {
        $SourceQuery = "sqlite"
        Write-Host "[Alpha Council V2] Starting Synthetic Paper Replay Runtime ($ReplayDb, bars=$Bars, interval=${IntervalSeconds}s)..." -ForegroundColor Cyan
        $ReplayArgs = @("-m", "alphacouncil.paper_runtime", "--db", $ReplayDb, "--bars", "$Bars", "--interval", "$IntervalSeconds")
        $RuntimeProcess = Start-Process -FilePath $PythonExe -ArgumentList $ReplayArgs -WorkingDirectory $RepoRoot -NoNewWindow -PassThru
    }

    Write-Host "[Alpha Council V2] Starting Read-Only Dashboard API at http://${ApiHost}:${Port}/?source=${SourceQuery}..." -ForegroundColor Cyan
    $ApiArgs = @(
        "-m", "alphacouncil.api",
        "--db", $ReplayDb,
        "--live-db", $LiveDb,
        "--bars", "$Bars",
        "--host", $ApiHost,
        "--port", "$Port"
    )
    $ApiProcess = Start-Process -FilePath $PythonExe -ArgumentList $ApiArgs -WorkingDirectory $RepoRoot -NoNewWindow -PassThru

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

    while (-not $ApiProcess.HasExited) {
        Start-Sleep -Seconds 1
    }
} finally {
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
