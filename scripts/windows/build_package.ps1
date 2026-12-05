# Builds the DataGuard Excel ready-to-run folder + zip for Windows (Phase 9, ADR-035).
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows\build_package.ps1 [-OutDir release]
#       [-SkipFrontend] [-SkipScan] [-CertThumbprint <sha1>]
#
# Requires: Python 3.13 (python.org, x64), Node 24 LTS, uv 0.13.x (`py -3.13 -m pip install uv==0.13.10`).
# Output (in -OutDir, default <repo>\release):
#   DataGuardExcel-Setup-<ver>-win-x64.exe          Windows desktop installer (Desktop + Start Menu icons)
#   DataGuardExcel-Setup-<ver>-win-x64.exe.sha256
#   DataGuardExcel\                                 DataGuardExcel.exe (GUI, no black console) + _internal\
#   DataGuardExcel-<ver>-win-x64.zip                portable folder archive
#   DataGuardExcel-<ver>-win-x64.zip.sha256
#   build-info.json                                 version, commit, sizes, hashes, Defender result
# Works in Windows PowerShell 5.1 and PowerShell 7. Requires NSIS 3 (`winget install NSIS.NSIS`) unless -SkipInstaller.
[CmdletBinding()]
param(
  [string]$OutDir,
  [switch]$SkipFrontend,
  [switch]$SkipInstaller,
  [switch]$SkipScan,
  [string]$CertThumbprint,
  [string]$TimestampUrl = 'http://timestamp.digicert.com'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3.0
$started = Get-Date
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $Root 'release' }
$OutDir = [System.IO.Path]::GetFullPath($OutDir)

function Invoke-Native {
  param([string]$File, [string[]]$Arguments, [string]$WorkDir = $Root)
  Push-Location $WorkDir
  try {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$File $($Arguments -join ' ') failed with exit code $LASTEXITCODE" }
  }
  finally { Pop-Location }
}

$configPy = Get-Content (Join-Path $Root 'backend\app\core\config.py') -Raw
if ($configPy -notmatch 'APP_VERSION = "([^"]+)"') { throw 'APP_VERSION not found in backend\app\core\config.py' }
$Version = $Matches[1]
$Name = "DataGuardExcel-$Version-win-x64"
Write-Host "== DataGuard Excel $Version -> $OutDir"

# 1. Frontend (offline build, verified to reference no remote resources)
if (-not $SkipFrontend) {
  Invoke-Native 'npm.cmd' @('ci', '--no-audit', '--no-fund')
  Invoke-Native 'npm.cmd' @('run', 'build')
}

# 2. Build environment: runtime + PyInstaller, hash-verified (backend\requirements-build.lock)
$Venv = Join-Path $Root 'backend\.venv-build'
$Py = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $Py)) {
  Invoke-Native 'uv' @('venv', '--python', '3.13', $Venv)
}
$env:VIRTUAL_ENV = $Venv
Invoke-Native 'uv' @('pip', 'install', '--require-hashes', '-r', (Join-Path $Root 'backend\requirements-build.lock'))
Remove-Item Env:\VIRTUAL_ENV
Invoke-Native $Py @((Join-Path $Root 'scripts\check_offline_dist.py'), (Join-Path $Root 'apps\web\dist'))

# 3. PyInstaller (onedir, console, no UPX) - packaging\DataGuardExcel.spec
$Work = Join-Path $OutDir 'build'
$Pkg = Join-Path $OutDir 'DataGuardExcel'
foreach ($p in @($Work, $Pkg)) { if (Test-Path $p) { Remove-Item $p -Recurse -Force } }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
Invoke-Native $Py @('-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
  '--distpath', (Join-Path $Work 'dist'), '--workpath', (Join-Path $Work 'work'),
  (Join-Path $Root 'packaging\DataGuardExcel.spec'))
Move-Item (Join-Path $Work 'dist\DataGuardExcel') $Pkg

# 4. Notices + user guides + readme (UTF-8 with BOM so Notepad shows the Arabic text)
$utf8Bom = New-Object System.Text.UTF8Encoding($true)
$readme = Get-Content (Join-Path $Root 'packaging\README.txt') -Raw -Encoding UTF8
[System.IO.File]::WriteAllText((Join-Path $Pkg 'README.txt'), ($readme -replace "`r?`n", "`r`n"), $utf8Bom)
foreach ($doc in @('USER_GUIDE_AR.md', 'KNOWN_LIMITATIONS.md')) {
  $content = Get-Content (Join-Path $Root "docs\$doc") -Raw -Encoding UTF8
  [System.IO.File]::WriteAllText((Join-Path $Pkg $doc), ($content -replace "`r?`n", "`r`n"), $utf8Bom)
}
$notices = (Get-Content (Join-Path $Root 'packaging\NOTICES_HEADER.md') -Raw -Encoding UTF8) +
  (Get-Content (Join-Path $Root 'docs\reports\licenses_runtime.md') -Raw -Encoding UTF8)
[System.IO.File]::WriteAllText((Join-Path $Pkg 'THIRD_PARTY_LICENSES.md'), $notices, $utf8Bom)

$Exe = Join-Path $Pkg 'DataGuardExcel.exe'
if (-not (Test-Path $Exe)) { throw "build produced no $Exe" }

# 5. Optional Authenticode signature (RM-06): certificate in the CurrentUser\My store
$signed = $false
$cert = $null
if ($CertThumbprint) {
  $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $CertThumbprint }
  if (-not $cert) { throw "certificate $CertThumbprint not found in Cert:\CurrentUser\My" }
  $sig = Set-AuthenticodeSignature -FilePath $Exe -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampUrl
  if ($sig.Status -ne 'Valid') { throw "signing failed: $($sig.StatusMessage)" }
  $signed = $true
}

# 6. Windows Desktop Setup.exe Installer (NSIS 3 Modern UI, Arabic RTL + Desktop Shortcut)
function Find-MakeNsis {
  $cmd = Get-Command 'makensis.exe' -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  $candidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'NSIS\makensis.exe'),
    (Join-Path $env:ProgramFiles 'NSIS\makensis.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\NSIS\makensis.exe')
  )
  foreach ($c in $candidates) { if ($c -and (Test-Path $c)) { return $c } }
  return $null
}

$SetupName = "DataGuardExcel-Setup-$Version-win-x64.exe"
$SetupExe = Join-Path $OutDir $SetupName
$setupHash = $null
$setupMb = $null
if (-not $SkipInstaller) {
  $makensis = Find-MakeNsis
  if (-not $makensis) {
    throw "makensis.exe (NSIS 3) not found. Install NSIS (`winget install NSIS.NSIS`) or pass -SkipInstaller."
  }
  if (Test-Path $SetupExe) { Remove-Item $SetupExe -Force }
  Invoke-Native $makensis @(
    '-WX', '-INPUTCHARSET', 'UTF8', '-V2',
    "-DAPP_VERSION=$Version",
    "-DPKG_DIR=$Pkg",
    "-DOUT_EXE=$SetupExe",
    "-DICON_FILE=$(Join-Path $Root 'packaging\assets\DataGuardExcel.ico')",
    (Join-Path $Root 'packaging\installer.nsi')
  )
  if ($cert) {
    $sigSetup = Set-AuthenticodeSignature -FilePath $SetupExe -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampUrl
    if ($sigSetup.Status -ne 'Valid') { throw "Setup.exe signing failed: $($sigSetup.StatusMessage)" }
  }
  $setupHash = (Get-FileHash $SetupExe -Algorithm SHA256).Hash.ToLowerInvariant()
  [System.IO.File]::WriteAllText("$SetupExe.sha256", "$setupHash  $SetupName`n")
  $setupMb = [math]::Round((Get-Item $SetupExe).Length / 1MB, 1)
  Write-Host "Built installer: $SetupExe ($setupMb MB)"
}

# 7. Defender scan of the folder and Setup.exe (no remediation: report only)
$defender = 'skipped'
if (-not $SkipScan) {
  $mp = Join-Path $env:ProgramFiles 'Windows Defender\MpCmdRun.exe'
  if (Test-Path $mp) {
    $targets = @($Pkg)
    if (Test-Path $SetupExe) { $targets += $SetupExe }
    $defender = 'no threats found'
    foreach ($scanTarget in $targets) {
      # Windows PowerShell 5.1 turns redirected native stderr into errors under 'Stop'.
      $ErrorActionPreference = 'Continue'
      $scanLog = & $mp -Scan -ScanType 3 -File $scanTarget -DisableRemediation 2>&1 | Out-String
      $ErrorActionPreference = 'Stop'
      switch ($LASTEXITCODE) {
        0 { }
        2 { $defender = 'THREATS FOUND'; Write-Host $scanLog }
        default { $defender = "scan error (exit $LASTEXITCODE)"; Write-Host $scanLog }
      }
      if ($defender -eq 'THREATS FOUND') { break }
    }
  }
  else { $defender = 'MpCmdRun.exe not found' }
  Write-Host "Defender: $defender"
  if ($defender -eq 'THREATS FOUND') { throw 'Defender reported threats in the package' }
}

# 8. Zip (top-level DataGuardExcel\ folder; UTF-8 entry names) + checksum
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Zip = Join-Path $OutDir "$Name.zip"
if (Test-Path $Zip) { Remove-Item $Zip -Force }
[System.IO.Compression.ZipFile]::CreateFromDirectory($Pkg, $Zip, [System.IO.Compression.CompressionLevel]::Optimal, $true)
$hash = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText("$Zip.sha256", "$hash  $Name.zip`n")

# 9. Measurements
$files = Get-ChildItem $Pkg -Recurse -File
$bytes = ($files | Measure-Object -Property Length -Sum).Sum
$commit = 'unknown'
try { $commit = (& git -C $Root rev-parse --short HEAD).Trim() } catch { $commit = 'unknown (git not available)' }
$info = [ordered]@{
  version         = $Version
  platform        = 'win-x64'
  commit          = $commit
  python          = (& $Py -c 'import platform; print(platform.python_version())').Trim()
  pyinstaller     = (& $Py -m PyInstaller --version).Trim()
  uiMode          = 'desktop-window (console=False)'
  folderBytes     = $bytes
  folderMb        = [math]::Round($bytes / 1MB, 1)
  files           = $files.Count
  installer       = $(if ($setupHash) { $SetupName } else { $null })
  installerMb     = $setupMb
  installerSha256 = $setupHash
  archive         = "$Name.zip"
  archiveMb       = [math]::Round((Get-Item $Zip).Length / 1MB, 1)
  sha256          = $hash
  signed          = $signed
  defender        = $defender
  buildSeconds    = [int]((Get-Date) - $started).TotalSeconds
}
$json = $info | ConvertTo-Json
[System.IO.File]::WriteAllText((Join-Path $OutDir 'build-info.json'), $json, (New-Object System.Text.UTF8Encoding($false)))
Write-Host $json
Remove-Item $Work -Recurse -Force
