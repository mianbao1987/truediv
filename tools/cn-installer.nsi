Unicode True
!include "MUI2.nsh"
!include "x64.nsh"
Name "TrueDiv 国服测试版"
OutFile "TrueDiv-CN-Setup-0.1.0-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\TrueDivCN"
RequestExecutionLevel user
SetCompressor /SOLID zlib
!define MUI_ICON "stage/icon.ico"
!define MUI_UNICON "stage/icon.ico"
!define REGPATH "Software\Microsoft\Windows\CurrentVersion\Uninstall\TrueDivCN"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "stage/resources/engine/LICENSE"
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\TrueDivCN.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "请在 64 位 Windows 上安装。"
    Abort
  ${EndIf}
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\TrueDivCN"
FunctionEnd

!macro Closed
  IfFileExists "$INSTDIR\app\TrueDivCN.exe" 0 done
  ClearErrors
  FileOpen $0 "$INSTDIR\app\TrueDivCN.exe" a
  IfErrors busy
  FileClose $0
  Goto done
  busy:
    MessageBox MB_ICONSTOP "请先退出 TrueDiv 国服，再重试。"
    Abort
  done:
!macroend

Section
  !insertmacro Closed
  SetOutPath "$INSTDIR\app"
  File /r "stage/*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\TrueDiv 国服.lnk" "$INSTDIR\app\TrueDivCN.exe" "" "$INSTDIR\app\icon.ico"
  CreateShortcut "$SMPROGRAMS\TrueDiv 国服.lnk" "$INSTDIR\app\TrueDivCN.exe" "" "$INSTDIR\app\icon.ico"
  WriteRegStr HKCU "${REGPATH}" "DisplayName" "TrueDiv 国服测试版"
  WriteRegStr HKCU "${REGPATH}" "DisplayVersion" "0.1.0"
  WriteRegStr HKCU "${REGPATH}" "DisplayIcon" "$INSTDIR\app\icon.ico"
  WriteRegStr HKCU "${REGPATH}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
SectionEnd

Section "Uninstall"
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\TrueDivCN"
  !insertmacro Closed
  Delete "$DESKTOP\TrueDiv 国服.lnk"
  Delete "$SMPROGRAMS\TrueDiv 国服.lnk"
  DeleteRegKey HKCU "${REGPATH}"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
