# Windows smoke test of the ready-to-run package (Phase 9 exit criteria).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\smoke_package.ps1 [-Package <zip|folder>]
#       [-Fixtures <dir>] [-Work <dir>] [-AllowNetwork]
#
# 1. Extracts the zip into a folder whose path contains Arabic characters and spaces
#    (scripts\package_smoke.py --place-only).
# 2. Offline (test J): blocks all outbound traffic of that DataGuardExcel.exe in Windows Firewall
#    (needs an elevated shell; loopback is not filtered). Without elevation the run continues and
#    build-info records "offline": "not enforced".
# 3. Runs scripts\package_smoke.py: launch, sign-in link, import -> edit -> save -> export,
#    LOCALAPPDATA data folder, loopback-only sockets, second launch hands over, Ctrl+Break (the same
#    console handler as closing the window) stops the server and cleans up, restart keeps the data,
#    in-app stop.
# Manual (not automatable on a runner): double-click the exe in Explorer -> the default browser
# opens; close the console window with the X button -> the server stops (see PHASE9_REPORT.md).
[CmdletBinding()]
param(
  [string]$Package,
  [string]$Fixtures,
  [string]$Work,
  [switch]$AllowNetwork
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Py = Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { throw 'backend\.venv not found (scripts\windows\setup.ps1)' }
if (-not $Package) {
  $Package = (Get-ChildItem (Join-Path $Root 'release') -Filter 'DataGuardExcel-*-win-x64.zip' |
      Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}
if (-not $Package -or -not (Test-Path $Package)) { throw 'package zip not found (run build_package.ps1)' }
if (-not $Work) { $Work = Join-Path $env:TEMP 'dg-package-smoke' }
if (-not $Fixtures) {
  $Fixtures = Join-Path $env:TEMP 'dg-fixtures'
  & $Py (Join-Path $Root 'scripts\gen_fixtures.py') $Fixtures
  if ($LASTEXITCODE -ne 0) { throw 'fixture generation failed' }
}
$Smoke = Join-Path $Root 'scripts\package_smoke.py'
$Report = Join-Path (Split-Path $Package) 'smoke-report.json'
$env:PYTHONUTF8 = '1'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

$placed = & $Py $Smoke --package $Package --fixtures $Fixtures --work $Work --place-only
if ($LASTEXITCODE -ne 0) { throw "placing the package failed: $placed" }
$Exe = ($placed | ConvertFrom-Json).exe
# %TEMP% on runners is an 8.3 short path (C:\Users\RUNNER~1\...). Windows Firewall rejects such
# program paths (error 87), so resolve the final long path first (GetFinalPathNameByHandle).
$Exe = (& $Py -c "import os, sys; print(os.path.realpath(sys.argv[1]))" $Exe | Select-Object -Last 1).Trim()
if (-not (Test-Path -LiteralPath $Exe)) { throw "resolved exe path does not exist: $Exe" }
Write-Host "Package placed: $Exe"

$ruleName = 'DataGuardExcel smoke - block outbound'
$offline = 'not enforced'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $AllowNetwork) {
  if ($isAdmin) {
    Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    try {
      New-NetFirewallRule -DisplayName $ruleName -Direction Outbound -Program $Exe -Action Block | Out-Null
    }
    catch {
      # Fallback: netsh takes the same rule through a different API. If both fail, stop: the
      # offline check must not be skipped silently.
      Write-Warning "New-NetFirewallRule failed ($($_.Exception.Message)); trying netsh"
      & netsh advfirewall firewall add rule "name=$ruleName" dir=out action=block "program=$Exe" enable=yes
      if ($LASTEXITCODE -ne 0) { throw "could not add the offline firewall rule for $Exe" }
    }
    $offline = 'outbound blocked by Windows Firewall'
  }
  else { Write-Warning 'not elevated: the offline firewall rule was not added' }
}
Write-Host "Offline: $offline"

try {
  & $Py $Smoke --package $Package --fixtures $Fixtures --work $Work --placed --zip $Package --report $Report
  $code = $LASTEXITCODE
}
finally {
  if ($isAdmin) { Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
}
if (Test-Path $Report) {
  $r = Get-Content $Report -Raw -Encoding UTF8 | ConvertFrom-Json
  $r | Add-Member -NotePropertyName offline -NotePropertyValue $offline -Force
  [System.IO.File]::WriteAllText($Report, ($r | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding($false)))
}
if ($code -ne 0) { throw "package smoke failed (exit $code)" }

# 4. Verify the NSIS Setup.exe silent install + silent uninstall if built alongside the zip
$SetupCandidate = Get-ChildItem (Split-Path $Package) -Filter 'DataGuardExcel-Setup-*-win-x64.exe' -ErrorAction SilentlyContinue |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($SetupCandidate) {
  $InstTarget = Join-Path $Work 'مجلد تثبيت صامت DataGuard'
  if (Test-Path $InstTarget) { Remove-Item $InstTarget -Recurse -Force }
  Write-Host "Testing silent Setup.exe install -> $InstTarget"
  $proc = Start-Process -FilePath $SetupCandidate.FullName -ArgumentList @('/S', "/D=$InstTarget") -Wait -PassThru
  if ($proc.ExitCode -ne 0) { throw "Setup.exe silent install failed (exit $($proc.ExitCode))" }
  $InstalledExe = Join-Path $InstTarget 'DataGuardExcel.exe'
  $Uninstaller = Join-Path $InstTarget 'Uninstall.exe'
  if (-not (Test-Path $InstalledExe)) { throw "Setup.exe did not create $InstalledExe" }
  if (-not (Test-Path $Uninstaller)) { throw "Setup.exe did not create $Uninstaller" }
  $DesktopLink = Join-Path ([Environment]::GetFolderPath('Desktop')) 'DataGuard Excel.lnk'
  if (-not (Test-Path $DesktopLink)) { throw "Setup.exe did not create Desktop shortcut $DesktopLink" }
  $unProc = Start-Process -FilePath $Uninstaller -ArgumentList @('/S', "_?=$InstTarget") -Wait -PassThru
  if ($unProc.ExitCode -ne 0) { throw "Uninstall.exe failed (exit $($unProc.ExitCode))" }
  Remove-Item $InstTarget -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host 'SETUP.EXE INSTALL + DESKTOP SHORTCUT + UNINSTALL PASSED'
}

Write-Host 'PACKAGE SMOKE PASSED'
