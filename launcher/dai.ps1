<#
.SYNOPSIS
    DAI Omni-Gateway — launcher / control script.

.DESCRIPTION
    Starts the local Data Asset Index gateway (FastAPI :8077) and opens the
    Command Center as a standalone app window (Edge/Chrome --app mode).
    Idempotent: re-running -Start reuses a healthy gateway.

.PARAMETER Start     Start the gateway and open the app window (default).
.PARAMETER Stop      Stop the gateway.
.PARAMETER Restart   Stop then Start.
.PARAMETER Status    Print gateway health.
.PARAMETER Open      Just open the app window.
.PARAMETER Install   Create Desktop + Start Menu shortcuts (runs Install-DAI.ps1).
.PARAMETER NoBrowser With -Start: don't open the app window.

.EXAMPLE
    .\dai.ps1 -Start
#>
[CmdletBinding(DefaultParameterSetName = 'Start')]
param(
    [Parameter(ParameterSetName = 'Start')]   [switch]$Start,
    [Parameter(ParameterSetName = 'Stop')]    [switch]$Stop,
    [Parameter(ParameterSetName = 'Restart')] [switch]$Restart,
    [Parameter(ParameterSetName = 'Status')]  [switch]$Status,
    [Parameter(ParameterSetName = 'Open')]    [switch]$Open,
    [Parameter(ParameterSetName = 'Install')] [switch]$Install,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'

# ---- Config -------------------------------------------------------------
$Py       = 'C:\Users\René\AppData\Local\Programs\Python\Python311\python.exe'
$ApiDir   = 'F:\Coding\2nd Brain Brain\Things\vault-api'   # live gateway code
$ApiMain  = Join-Path $ApiDir 'rest_api.py'
$Port     = 8077
$BaseUrl  = "http://127.0.0.1:$Port"
$AppUrl   = "$BaseUrl/dashboard"

function Write-Step($m) { Write-Host "  ->  $m" -ForegroundColor Cyan }
function Write-Ok  ($m) { Write-Host "  OK  $m" -ForegroundColor Green }
function Write-Err ($m) { Write-Host "  XX  $m" -ForegroundColor Red }

function Test-Http([string]$Url, [int]$TimeoutSec = 3) {
    try {
        $r = Invoke-WebRequest -Uri $Url -TimeoutSec $TimeoutSec -UseBasicParsing -ErrorAction Stop
        return $r.StatusCode -ge 200 -and $r.StatusCode -lt 500
    } catch { return $false }
}

function Wait-For([scriptblock]$Probe, [int]$Tries = 45, [int]$DelayMs = 1000) {
    for ($i = 0; $i -lt $Tries; $i++) {
        if (& $Probe) { return $true }
        Start-Sleep -Milliseconds $DelayMs
    }
    return $false
}

# ---- App window ----------------------------------------------------------
# Edge/Chrome --app mode = chromeless standalone window; falls back to the
# default browser if neither is installed.
function Open-App {
    $browsers = @(
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
    )
    $exe = $browsers | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($exe) { Start-Process -FilePath $exe -ArgumentList "--app=$AppUrl" }
    else      { Start-Process $AppUrl }
}

# ---- Gateway -------------------------------------------------------------
function Start-Gateway {
    if (Test-Http "$BaseUrl/") { Write-Ok 'Gateway already running'; return $true }
    if (-not (Test-Path $ApiMain)) { Write-Err "rest_api.py not found at $ApiMain"; return $false }
    Write-Step 'Starting DAI Omni-Gateway...'
    $env:PYTHONUTF8 = '1'; $env:PYTHONIOENCODING = 'utf-8'
    Start-Process -FilePath $Py -ArgumentList "`"$ApiMain`"" `
        -WorkingDirectory $ApiDir -WindowStyle Hidden
    # VaultAPI init makes the first bind slow (~5-10s) — poll patiently.
    if (Wait-For { Test-Http "$BaseUrl/" } 45 1000) { Write-Ok "Gateway online at $BaseUrl"; return $true }
    Write-Err 'Gateway failed to start'; return $false
}

function Stop-Gateway {
    $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if (-not $conns) { Write-Ok 'Gateway not running'; return }
    foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        try { Stop-Process -Id $procId -Force -ErrorAction Stop; Write-Ok "Gateway stopped (PID $procId)" }
        catch { Write-Err "Could not stop PID ${procId}: $($_.Exception.Message)" }
    }
}

function Invoke-Status {
    Write-Host "`nDAI Omni-Gateway — status`n" -ForegroundColor Magenta
    if (Test-Http "$BaseUrl/") {
        Write-Host "  [ ON ]  Gateway (:$Port)" -ForegroundColor Green
        try {
            $s = Invoke-RestMethod "$BaseUrl/api/v1/stats" -TimeoutSec 5
            Write-Host "  Assets: $($s.total_assets)   Ratings: $((($s.rating_distribution.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ', '))" -ForegroundColor Gray
        } catch {}
        Write-Host "  Dashboard: $AppUrl" -ForegroundColor Gray
        Write-Host "  Library:   $BaseUrl/library" -ForegroundColor Gray
    } else {
        Write-Host "  [ -- ]  Gateway (:$Port)" -ForegroundColor DarkGray
    }
    Write-Host ''
}

function Invoke-Start {
    Write-Host "`nDAI Omni-Gateway — starting`n" -ForegroundColor Magenta
    if (Start-Gateway) {
        if (-not $NoBrowser) { Open-App }
    } else { exit 1 }
}

# ---- Dispatch -----------------------------------------------------------
switch ($PSCmdlet.ParameterSetName) {
    'Stop'    { Stop-Gateway }
    'Restart' { Stop-Gateway; Start-Sleep -Seconds 2; Invoke-Start }
    'Status'  { Invoke-Status }
    'Open'    { Open-App }
    'Install' { & (Join-Path $PSScriptRoot 'Install-DAI.ps1') }
    default   { Invoke-Start }
}
