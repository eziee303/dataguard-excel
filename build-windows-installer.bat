@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

echo ============================================================================
echo   DataGuard Excel — Windows Desktop Setup.exe Builder
echo ============================================================================
echo.

cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL% neq 0 (
  where python >nul 2>nul
  if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python 3.13 is required. Install via: winget install Python.Python.3.13
    pause
    exit /b 1
  )
)

where npm >nul 2>nul
if %ERRORLEVEL% neq 0 (
  echo [ERROR] Node.js 24 LTS is required. Install via: winget install OpenJS.NodeJS.LTS
  pause
  exit /b 1
)

where uv >nul 2>nul
if %ERRORLEVEL% neq 0 (
  echo [INFO] Installing uv 0.13.10...
  python -m pip install uv==0.13.10
  if %ERRORLEVEL% neq 0 (
    echo [ERROR] Could not install uv.
    pause
    exit /b 1
  )
)

if not exist "%ProgramFiles(x86)%\NSIS\makensis.exe" (
  if not exist "%ProgramFiles%\NSIS\makensis.exe" (
    where makensis >nul 2>nul
    if %ERRORLEVEL% neq 0 (
      echo [INFO] Installing NSIS 3 via winget to compile Setup.exe...
      winget install --id NSIS.NSIS -e --accept-source-agreements --accept-package-agreements
    )
  )
)

echo.
echo [BUILD] Building DataGuardExcel-Setup-win-x64.exe ...
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\windows\build_package.ps1"
if %ERRORLEVEL% neq 0 (
  echo.
  echo [ERROR] Build failed. Check the messages above.
  pause
  exit /b 1
)

echo.
echo ============================================================================
echo   SUCCESS! Your Windows Installer is ready inside the "release" folder:
dir /b "release\DataGuardExcel-Setup-*-win-x64.exe"
echo ============================================================================
explorer.exe /select,"%CD%\release"
pause
