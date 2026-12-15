Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!define APP "RHM Äänitalkoot"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\RHM-Aanitalkoot"
!define PYKEY "Software\Python\PythonCore\3.12\InstallPath"
!define MUI_ICON "voice.ico"
!define MUI_UNICON "voice.ico"
Name "${APP}"
OutFile "build/Aanitalkoot-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\RHM-Aanitalkoot"
SetCompressor zlib
ShowInstDetails show
Var GPU
Var Nvidia
Var Radeon
Var Python

Page custom ChooseGPU SaveGPU
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION OpenClient
!define MUI_FINISHPAGE_RUN_TEXT "Avaa Äänitalkoot"
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "Poistetaanko Äänitalkoot, sen malli, koeäänet, asetukset, historia ja paikallinen kirjautuminen? Windowsin Python ja oma WAV säilyvät."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Finnish"

Function OpenClient
  Exec '"$INSTDIR\.venv\Scripts\pythonw.exe" "$INSTDIR\launcher.py"'
FunctionEnd

; Both installation and removal must wait until the worker releases its model.
!macro CheckRunning
  check_running:
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\RHM-Aanitalkoot-Active") p.r0'
  ${If} $0 != 0
    System::Call 'kernel32::CloseHandle(p r0)'
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Sulje Äänitalkoot myös ilmaisinalueelta ja lopeta näytönohjaintesti. Valitse sitten Yritä uudelleen." IDRETRY check_running
    Abort
  ${EndIf}
!macroend

Function un.onInit
  IfSilent 0 +2
    Abort
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\RHM-Aanitalkoot"
  !insertmacro CheckRunning
FunctionEnd

Function .onInit
  !insertmacro CheckRunning
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\RHM-Aanitalkoot"
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Asennus vaatii 64-bittisen Windowsin."
    Abort
  ${EndIf}
  IfSilent 0 +2
    Abort
  SetRegView 64
FunctionEnd

Function ChooseGPU
  !insertmacro MUI_HEADER_TEXT "Äänitalkoot" "Retro Hockey Manager  /  Windows"
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 28u "Valitse näytönohjain. Asennus lataa puhemallin ja tarvittavat ohjelmistot verkosta. Varaa useita gigatavuja levytilaa."
  Pop $0
  ${NSD_CreateRadioButton} 0 34u 100% 15u "NVIDIA GeForce – CUDA"
  Pop $Nvidia
  ${NSD_CreateRadioButton} 0 54u 100% 15u "AMD Radeon – ROCm (kokeellinen, Windows 11)"
  Pop $Radeon
  ${NSD_CreateLabel} 0 82u 100% 52u "Asennus koskee omaa Windows-käyttäjääsi. Jos Python 3.12 puuttuu, sen asennus pyytää erillisen vahvistuksen.$\r$\n$\r$\nÄänien luonti käynnistyy vain omalla suostumuksellasi."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function SaveGPU
  ${NSD_GetState} $Nvidia $0
  ${NSD_GetState} $Radeon $1
  ${If} $0 == ${BST_CHECKED}
    StrCpy $GPU "nvidia"
  ${ElseIf} $1 == ${BST_CHECKED}
    StrCpy $GPU "amd"
  ${Else}
    MessageBox MB_ICONINFORMATION "Valitse näytönohjain."
    Abort
  ${EndIf}
FunctionEnd

Function FindPython
  ReadRegStr $Python HKCU "${PYKEY}" "ExecutablePath"
  IfFileExists "$Python" found
  ReadRegStr $Python HKLM "${PYKEY}" "ExecutablePath"
  found:
FunctionEnd

Section "Äänitalkoot"
  Call FindPython
  IfFileExists "$Python" pythonReady
  MessageBox MB_YESNO|MB_ICONQUESTION "Asennetaanko Python 3.12.10 (64-bittinen) Windows-käyttäjällesi? Python jää käyttöön, jos poistat Äänitalkoot." IDYES installPython
  Abort
  installPython:
  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  File "build/python.exe"
  ClearErrors
  ExecWait '"$PLUGINSDIR\python.exe" /passive InstallAllUsers=0 Include_launcher=0 Include_test=0 Include_tcltk=1 Include_pip=1 PrependPath=0' $0
  IfErrors failed
  IntCmp $0 0 +2
  Goto failed
  Call FindPython
  IfFileExists "$Python" pythonReady failed
  pythonReady:
  SetOutPath "$INSTDIR"
  File "launcher.py"
  File "updates.py"
  File "update_panel.py"
  File "contributor.pyw"
  File "client.py"
  File "session.py"
  File "synthesis.py"
  File "install.py"
  File "uninstall.py"
  File "check_gpu.py"
  File "Test.cmd"
  File "desktop.py"
  File "device.py"
  File "worker.py"
  File "windows.py"
  File "tray.py"
  File "totals.py"
  File "voice.ico"
  File "TIETOSUOJA.md"
  File "browser_login.py"
  File "dashboard.py"
  File "resources_local.py"
  File "README.md"
  File "LICENSE"
  File "THIRD_PARTY.md"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\voice.ico"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  DetailPrint "Valmistellaan Python-ympäristöä…"
  ClearErrors
  ExecWait '"$Python" -m venv "$INSTDIR\.venv"' $0
  IfErrors failed
  IntCmp $0 0 +2
  Goto failed
  DetailPrint "Ladataan ohjelmistot ja puhemalli. Lataus voi kestää pitkään."
  ClearErrors
  ExecWait '"$INSTDIR\.venv\Scripts\python.exe" "$INSTDIR\install.py" $GPU' $0
  IfErrors failed
  IntCmp $0 0 +2
  Goto failed
  CreateDirectory "$SMPROGRAMS\${APP}"
  CreateShortcut "$SMPROGRAMS\${APP}\Äänitalkoot.lnk" "$INSTDIR\.venv\Scripts\pythonw.exe" '"$INSTDIR\launcher.py"' "$INSTDIR\voice.ico"
  CreateShortcut "$SMPROGRAMS\${APP}\Testaa näytönohjain.lnk" "$INSTDIR\Test.cmd" "" "$INSTDIR\voice.ico"
  CreateShortcut "$SMPROGRAMS\${APP}\Poista Äänitalkoot.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\Uninstall.exe"
  Goto done
  failed:
  MessageBox MB_ICONSTOP "Asennus epäonnistui. Tarkista näytönohjaimen ajuri, verkkoyhteys ja levytila. Voit ajaa asennuksen uudelleen."
  Abort
  done:
SectionEnd

Section "Uninstall"
  SetRegView 64
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\RHM-Aanitalkoot"
  ; Run from the system interpreter because cleanup removes the private venv.
  ReadRegStr $Python HKCU "${PYKEY}" "ExecutablePath"
  IfFileExists "$Python" cleanup
  ReadRegStr $Python HKLM "${PYKEY}" "ExecutablePath"
  IfFileExists "$Python" cleanup cleanupFailed
  cleanup:
  ClearErrors
  ExecWait '"$Python" -B "$INSTDIR\uninstall.py" --nsis' $0
  IfErrors cleanupFailed
  IntCmp $0 0 cleaned
  cleanupFailed:
  MessageBox MB_ICONSTOP "Poisto jäi kesken. Sulje sovellus, tarkista Python 3.12 ja käyttöoikeudet ja yritä uudelleen."
  SetErrorLevel 1
  Abort
  ; Only remove the uninstall entry after successful credential and data cleanup.
  cleaned:
  ClearErrors
  Delete "$INSTDIR\launcher.py"
  Delete "$INSTDIR\updates.py"
  Delete "$INSTDIR\update_panel.py"
  Delete "$INSTDIR\contributor.pyw"
  Delete "$INSTDIR\client.py"
  Delete "$INSTDIR\session.py"
  Delete "$INSTDIR\synthesis.py"
  Delete "$INSTDIR\install.py"
  Delete "$INSTDIR\check_gpu.py"
  Delete "$INSTDIR\Test.cmd"
  Delete "$INSTDIR\device.py"
  Delete "$INSTDIR\worker.py"
  Delete "$INSTDIR\tray.py"
  Delete "$INSTDIR\totals.py"
  Delete "$INSTDIR\voice.ico"
  Delete "$INSTDIR\TIETOSUOJA.md"
  Delete "$INSTDIR\browser_login.py"
  Delete "$INSTDIR\dashboard.py"
  Delete "$INSTDIR\resources_local.py"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\THIRD_PARTY.md"
  IfErrors cleanupFailed
  Delete "$INSTDIR\desktop.py"
  Delete "$INSTDIR\windows.py"
  Delete "$INSTDIR\uninstall.py"
  Delete "$SMPROGRAMS\${APP}\Äänitalkoot.lnk"
  Delete "$SMPROGRAMS\${APP}\Testaa näytönohjain.lnk"
  Delete "$SMPROGRAMS\${APP}\Poista Äänitalkoot.lnk"
  RMDir "$SMPROGRAMS\${APP}"
  DeleteRegKey HKCU "${UNKEY}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
