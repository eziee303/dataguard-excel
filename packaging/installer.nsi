; DataGuard Excel — Windows Desktop Setup.exe Installer (NSIS 3 Modern UI 2, Unicode, Arabic RTL + English)
;
; Built automatically by scripts\windows\build_package.ps1 (and verified on Linux via makensis):
;   makensis -WX -INPUTCHARSET UTF8 -V2 -DAPP_VERSION=0.1.0 -DPKG_DIR=release\DataGuardExcel ^
;     -DOUT_EXE=release\DataGuardExcel-Setup-0.1.0-win-x64.exe ^
;     -DICON_FILE=packaging\assets\DataGuardExcel.ico packaging\installer.nsi
;
; Features:
;   - Per-user installation (%LOCALAPPDATA%\Programs\DataGuardExcel) — no Administrator prompt needed
;   - Installs the fast onedir desktop bundle (console=False, standalone desktop app window)
;   - Creates Desktop shortcut ("DataGuard Excel") + Start Menu shortcuts with brand icon
;   - Registers clean entry in Windows "Installed Apps" (Add/Remove Programs)
;   - Launches DataGuard Excel immediately from the Finish screen
;   - Preserves user workspaces & Vault data (%LOCALAPPDATA%\DataGuardExcel\data) across upgrades/uninstall

Unicode True
SetCompressor /SOLID lzma

!ifndef APP_VERSION
  !define APP_VERSION "0.1.0"
!endif
!ifndef PKG_DIR
  !error "PKG_DIR must be defined (path to PyInstaller dist\DataGuardExcel folder)"
!endif
!ifndef OUT_EXE
  !error "OUT_EXE must be defined (output Setup.exe path)"
!endif
!ifndef ICON_FILE
  !error "ICON_FILE must be defined (path to DataGuardExcel.ico)"
!endif

!define APP_NAME "DataGuard Excel"
!define APP_PUBLISHER "DataGuard"
!define APP_EXE "DataGuardExcel.exe"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DataGuardExcel"

Name "${APP_NAME} ${APP_VERSION}"
OutFile "${OUT_EXE}"
InstallDir "$LOCALAPPDATA\Programs\DataGuardExcel"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
RequestExecutionLevel user
BrandingText "${APP_NAME} ${APP_VERSION}"

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey "FileDescription" "${APP_NAME} Setup (Offline Desktop Application)"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "DataGuard Excel"

!include "MUI2.nsh"
!include "FileFunc.nsh"

!define MUI_ABORTWARNING
!define MUI_ICON "${ICON_FILE}"
!define MUI_UNICON "${ICON_FILE}"

; Launch immediately when the user clicks Finish
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_NOREBOOTSUPPORT

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

; Arabic first (RTL default), English fallback
!insertmacro MUI_LANGUAGE "Arabic"
!insertmacro MUI_LANGUAGE "English"

Section "DataGuard Excel" SecMain
  SectionIn RO

  ; Stop any running instance quietly before updating files
  nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /IM "${APP_EXE}"'
  Pop $0
  Pop $1
  Sleep 400

  SetOutPath "$INSTDIR"
  ; Remove previous _internal runtime cleanly on upgrade before copying fresh files
  RMDir /r "$INSTDIR\_internal"

!ifdef NSIS_WIN32_MAKENSIS
  File /r "${PKG_DIR}\*"
!else
  ; makensis on Linux/macOS (CI validation only) needs a POSIX separator
  File /r "${PKG_DIR}/*"
!endif

  ; Write uninstaller
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; Desktop shortcut (opens standalone desktop window immediately on double-click)
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL "" "DataGuard Excel — منصة جودة ومطابقة بيانات Excel بدون إنترنت"

  ; Start Menu shortcuts
  CreateDirectory "$SMPROGRAMS\${APP_NAME}"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL "" "DataGuard Excel"
  CreateShortcut "$SMPROGRAMS\${APP_NAME}\Uninstall ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\Uninstall.exe" 0

  ; Windows "Installed apps" registry metadata (HKCU, no admin required)
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE},0"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" "$0"
SectionEnd

Section "Uninstall"
  ; Stop running instance quietly if open
  nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /IM "${APP_EXE}"'
  Pop $0
  Pop $1
  Sleep 400

  ; Remove shortcuts
  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\${APP_NAME}.lnk"
  Delete "$SMPROGRAMS\${APP_NAME}\Uninstall ${APP_NAME}.lnk"
  RMDir "$SMPROGRAMS\${APP_NAME}"

  ; Remove application folder (user workspaces in %LOCALAPPDATA%\DataGuardExcel\data are intentionally kept)
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\README.txt"
  Delete "$INSTDIR\USER_GUIDE_AR.md"
  Delete "$INSTDIR\KNOWN_LIMITATIONS.md"
  Delete "$INSTDIR\THIRD_PARTY_LICENSES.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
