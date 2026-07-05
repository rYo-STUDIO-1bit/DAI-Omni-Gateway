<#
    DAI Omni-Gateway — Installer
    1. Generates dai.ico (the rYo sigil: lapis square + ember core on void).
    2. Creates Desktop + Start Menu shortcuts to the silent VBS launcher.
    3. -Autostart: registers a logon task so the gateway starts with Windows.
    Re-runnable; overwrites existing shortcuts.
#>
param([switch]$Autostart)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Definition
$VbsPath   = Join-Path $ScriptDir 'DAI-Gateway.vbs'
$IcoPath   = Join-Path $ScriptDir 'dai.ico'

Write-Host "`nDAI Omni-Gateway — installer`n" -ForegroundColor Magenta

# ---- 1. Icon: the sigil from the dashboard header mark -------------------
function New-DaiIcon([string]$Path) {
    $size = 256
    $bmp  = New-Object System.Drawing.Bitmap $size, $size
    $g    = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias

    # void background
    $bg = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(10, 10, 12))
    $g.FillRectangle($bg, 0, 0, $size, $size)

    # lapis square outline (26..74% of the 100-unit mark -> scaled)
    $lapis = New-Object System.Drawing.Pen ([System.Drawing.Color]::FromArgb(159, 80, 230)), 10
    $g.DrawRectangle($lapis, 66, 66, 124, 124)

    # ember core circle (r=11% of mark)
    $ember = New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(255, 106, 26))
    $g.FillEllipse($ember, 100, 100, 56, 56)
    $g.Dispose()

    $hIcon = $bmp.GetHicon()
    $icon  = [System.Drawing.Icon]::FromHandle($hIcon)
    $fs    = [System.IO.File]::Create($Path)
    try { $icon.Save($fs) } finally { $fs.Close(); $bmp.Dispose() }
}

Write-Host '  -> generating icon...' -ForegroundColor Cyan
New-DaiIcon $IcoPath
Write-Host "  OK icon -> $IcoPath" -ForegroundColor Green

# ---- 2. Shortcuts ---------------------------------------------------------
$wscript   = Join-Path $env:WINDIR 'System32\wscript.exe'
$desktop   = [Environment]::GetFolderPath('Desktop')
$startMenu = Join-Path ([Environment]::GetFolderPath('Programs')) 'DAI Omni-Gateway'
if (-not (Test-Path $startMenu)) { New-Item -ItemType Directory -Path $startMenu -Force | Out-Null }

$ws = New-Object -ComObject WScript.Shell
foreach ($link in @(
    @{ Path = (Join-Path $desktop   'DAI Omni-Gateway.lnk') },
    @{ Path = (Join-Path $startMenu 'DAI Omni-Gateway.lnk') }
)) {
    $sc = $ws.CreateShortcut($link.Path)
    $sc.TargetPath       = $wscript
    $sc.Arguments        = "`"$VbsPath`""
    $sc.WorkingDirectory = $ScriptDir
    $sc.IconLocation     = "$IcoPath,0"
    $sc.Description      = 'DAI Omni-Gateway — Data Asset Index Command Center'
    $sc.Save()
    Write-Host "  OK shortcut -> $($link.Path)" -ForegroundColor Green
}

# ---- 3. Optional autostart ------------------------------------------------
if ($Autostart) {
    Write-Host '  -> registering logon autostart task...' -ForegroundColor Cyan
    $action  = "wscript.exe `"$VbsPath`""
    schtasks /Create /TN 'DAI-Omni-Gateway' /TR $action /SC ONLOGON /RL LIMITED /F | Out-Null
    Write-Host '  OK autostart task "DAI-Omni-Gateway" (remove: schtasks /Delete /TN DAI-Omni-Gateway /F)' -ForegroundColor Green
}

Write-Host "`n  Done. Double-click 'DAI Omni-Gateway' on your desktop.`n" -ForegroundColor Magenta
