; The Windows installer of OpenDocs HWP (run by build.py, which passes VERSION, PAYLOAD, SIZE_KB and OUT).
; For the person who runs it only: no administrator rights, files in %LOCALAPPDATA%\Programs, registry in HKCU.
; OpenDocs-HWP-Setup.exe /S installs without questions; /D=C:\folder (last on the line) chooses the folder.
!ifdef X64
  Target amd64-unicode ; a 64-bit installer (build.py --x64)
!else
  Unicode true
!endif
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!define APP "OpenDocs HWP"
!define PROGID "OpenDocsHWP"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP}"
!define RUN '"$INSTDIR\python\pythonw.exe" -m opendocs_hwp app'

Name "${APP}"
OutFile "${OUT}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "Software\${APP}" "InstallDir"
BrandingText "${APP} ${VERSION}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1042 "ProductName" "${APP}"
VIAddVersionKey /LANG=1042 "FileDescription" "${APP} 설치"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "Apache License 2.0"

!define MUI_ICON "opendocs-hwp.ico"
!define MUI_UNICON "opendocs-hwp.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APP} ${VERSION} 설치"
!define MUI_WELCOMEPAGE_TEXT "한글 문서(HWP·HWPX)를 만들고 고치는 편집기를 이 컴퓨터에 설치합니다. 관리자 권한은 필요 없습니다.$\r$\n$\r$\n본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다. 한글과컴퓨터와 관계없는 독립 프로젝트이며, Apache License 2.0으로 배포합니다."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "${APP} 실행"
!define MUI_FINISHPAGE_RUN_FUNCTION RunApp
!define MUI_FINISHPAGE_SHOWREADME ""
!define MUI_FINISHPAGE_SHOWREADME_TEXT "바탕 화면에 바로 가기 만들기"
!define MUI_FINISHPAGE_SHOWREADME_FUNCTION DesktopShortcut
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

Function .onInit
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "64비트 Windows 10 이상이 필요합니다." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

Function RunApp
  Exec '${RUN}'
FunctionEnd

Function DesktopShortcut
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\python\pythonw.exe" "-m opendocs_hwp app" "$INSTDIR\opendocs-hwp.ico"
FunctionEnd

; A running editor keeps its pythonw.exe from being written: ask to close it.
!macro WaitForClose
  ${If} ${FileExists} "$INSTDIR\python\pythonw.exe"
    ${Do}
      ClearErrors
      FileOpen $0 "$INSTDIR\python\pythonw.exe" a
      ${IfNot} ${Errors}
        FileClose $0
        ${ExitDo}
      ${EndIf}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${APP}이(가) 실행 중입니다. 편집기 창을 모두 닫고 몇 초 뒤에 다시 시도해 주세요." /SD IDCANCEL IDRETRY +2
      Abort "${APP}이(가) 실행 중이어서 멈췄습니다."
    ${Loop}
  ${EndIf}
!macroend

; "연결 프로그램" for one extension. It becomes the program of a double click only where there is none yet.
!macro Associate EXT TITLE
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}" "" "${TITLE}"
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}\DefaultIcon" "" "$INSTDIR\opendocs-hwp.ico"
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}\Application" "ApplicationName" "${APP}"
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}\Application" "ApplicationIcon" "$INSTDIR\opendocs-hwp.ico"
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}\shell\open" "FriendlyAppName" "${APP}"
  WriteRegStr HKCU "Software\Classes\${PROGID}.${EXT}\shell\open\command" "" '${RUN} "%1"'
  WriteRegStr HKCU "Software\Classes\.${EXT}\OpenWithProgids" "${PROGID}.${EXT}" ""
  WriteRegStr HKCU "Software\${APP}\Capabilities\FileAssociations" ".${EXT}" "${PROGID}.${EXT}"
  ReadRegStr $0 HKCR ".${EXT}" ""
  ${If} $0 == ""
    WriteRegStr HKCU "Software\Classes\.${EXT}" "" "${PROGID}.${EXT}"
  ${EndIf}
!macroend

!macro Dissociate EXT
  ReadRegStr $0 HKCU "Software\Classes\.${EXT}" ""
  ${If} $0 == "${PROGID}.${EXT}"
    DeleteRegValue HKCU "Software\Classes\.${EXT}" ""
  ${EndIf}
  DeleteRegValue HKCU "Software\Classes\.${EXT}\OpenWithProgids" "${PROGID}.${EXT}"
  DeleteRegKey /ifempty HKCU "Software\Classes\.${EXT}\OpenWithProgids"
  DeleteRegKey /ifempty HKCU "Software\Classes\.${EXT}"
  DeleteRegKey HKCU "Software\Classes\${PROGID}.${EXT}"
!macroend

Section
  !insertmacro WaitForClose
  ; only the program's own two folders are emptied: the folder chosen may hold other things
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  SetOutPath "$INSTDIR"
  File /r "${PAYLOAD}/*.*"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\python\pythonw.exe" "-m opendocs_hwp app" "$INSTDIR\opendocs-hwp.ico"

  WriteRegStr HKCU "Software\${APP}" "InstallDir" "$INSTDIR"
  !insertmacro Associate "hwp" "한글 문서 (HWP)"
  !insertmacro Associate "hwpx" "한글 문서 (HWPX)"
  WriteRegStr HKCU "Software\${APP}\Capabilities" "ApplicationName" "${APP}"
  WriteRegStr HKCU "Software\${APP}\Capabilities" "ApplicationDescription" "한글 문서(HWP·HWPX) 편집기"
  WriteRegStr HKCU "Software\${APP}\Capabilities" "ApplicationIcon" "$INSTDIR\opendocs-hwp.ico"
  WriteRegStr HKCU "Software\RegisteredApplications" "${APP}" "Software\${APP}\Capabilities"

  WriteRegStr HKCU "${UNINST}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\opendocs-hwp.ico"
  WriteRegStr HKCU "${UNINST}" "Publisher" "opendocs-hwp"
  WriteRegStr HKCU "${UNINST}" "URLInfoAbout" "https://github.com/seongho-code/opendocs-hwp"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNINST}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST}" "EstimatedSize" ${SIZE_KB}
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

Section "Uninstall"
  !insertmacro WaitForClose
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\NOTICE.txt"
  Delete "$INSTDIR\opendocs-hwp.ico"
  Delete "$INSTDIR\opendocs-hwp.cmd"
  Delete "$INSTDIR\uninstall.exe"
  SetOutPath "$TEMP"
  RMDir "$INSTDIR" ; stays when something else is in it
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  !insertmacro Dissociate "hwp"
  !insertmacro Dissociate "hwpx"
  DeleteRegValue HKCU "Software\RegisteredApplications" "${APP}"
  DeleteRegKey HKCU "Software\${APP}"
  DeleteRegKey HKCU "${UNINST}"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  ${If} ${FileExists} "$LOCALAPPDATA\opendocs-hwp\*.*"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "편집기 설정·단축키·매크로·상용구와 자동 저장한 사본도 지울까요?$\r$\n(문서 파일은 지우지 않습니다.)" /SD IDNO IDNO +2
    RMDir /r "$LOCALAPPDATA\opendocs-hwp"
  ${EndIf}
SectionEnd
