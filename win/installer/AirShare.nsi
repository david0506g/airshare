Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

!ifndef STAGE
  !error "STAGE is required"
!endif
!ifndef OUTFILE
  !error "OUTFILE is required"
!endif
!ifndef APP_VERSION
  !define APP_VERSION "0.2.0"
!endif

Name "AirShare"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\AirShare"
InstallDirRegKey HKLM "Software\AirShare" "Install_Dir"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 128
CRCCheck on
BrandingText "AirShare · 局域网文件传输"

VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "AirShare"
VIAddVersionKey "CompanyName" "AirShare"
VIAddVersionKey "FileDescription" "AirShare 局域网文件传输"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "MIT License"

!define MUI_ICON "AirShare.ico"
!define MUI_UNICON "AirShare.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN_TEXT "打开 AirShare"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchTray
!define MUI_FINISHPAGE_RUN

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "AirShare 需要 64 位 Windows。"
    Abort
  ${EndIf}
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "AirShare 需要 Windows 10 或更高版本（64 位）。"
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd

Function LaunchTray
  ; The service is already running. Open the tray UI; if this is elevated,
  ; the next login still starts a normal, non-elevated tray process.
  ExecShell "open" "$INSTDIR\tray\AirShareTray.exe"
FunctionEnd

Section "AirShare" SEC_MAIN
  SetShellVarContext all
  SetRegView 64
  SetOutPath "$INSTDIR"

  ; Stop an existing tray and service before replacing binaries.
  nsExec::ExecToLog 'taskkill /F /IM AirShareTray.exe'

  ; Migrate from the old batch/Edge package, if present. Ending the task stops
  ; its pythonw backend so it cannot keep port 47824 and race the new service.
  nsExec::ExecToLog 'schtasks /End /TN "AirShare"'
  nsExec::ExecToLog 'schtasks /Delete /TN "AirShare" /F'
  RMDir /r "$LOCALAPPDATA\AirShare\app"
  Delete "$SMPROGRAMS\AirShare\重启 AirShare 后台.lnk"

  IfFileExists "$INSTDIR\service\AirShareService.exe" 0 no_old_service
    nsExec::ExecToLog '"$INSTDIR\service\AirShareService.exe" --uninstall'
    Sleep 1500
  no_old_service:

  RMDir /r "$INSTDIR\tray"
  RMDir /r "$INSTDIR\service"
  RMDir /r "$INSTDIR\runtime"

  CreateDirectory "$INSTDIR\tray"
  CreateDirectory "$INSTDIR\service"
  CreateDirectory "$INSTDIR\runtime"

  SetOutPath "$INSTDIR\tray"
  File /r "${STAGE}\tray\*.*"
  SetOutPath "$INSTDIR\service"
  File "${STAGE}\service\AirShareService.exe"
  SetOutPath "$INSTDIR\runtime"
  File /r "${STAGE}\runtime\*.*"
  SetOutPath "$INSTDIR"
  File "${STAGE}\MicrosoftEdgeWebview2Setup.exe"
  File "${STAGE}\Ensure-DotNet.ps1"
  File "${STAGE}\README.txt"
  File "${STAGE}\README-THIRD-PARTY.md"
  File "${STAGE}\LICENSE.txt"
  SetOutPath "$INSTDIR\licenses"
  File /r "${STAGE}\licenses\*.*"
  SetOutPath "$INSTDIR"

  ; WebView2 is a Windows platform runtime. Run the official bootstrapper every
  ; time: a registry value can exist while the actual runtime is missing/corrupt,
  ; which made the app open with "界面引擎初始化失败".
  DetailPrint "正在启动 Microsoft Edge WebView2 安装程序（如需下载，请查看弹出的进度窗口）..."
  ExecWait '"$INSTDIR\MicrosoftEdgeWebview2Setup.exe" /install' $1
  ${If} $1 != 0
    MessageBox MB_ICONEXCLAMATION "WebView2 运行时安装程序返回 $1。AirShare 界面需要 Microsoft Edge WebView2 Runtime；请连接网络后重新运行安装程序，或手动安装。"
  ${EndIf}
  ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${If} $0 == ""
    ReadRegStr $0 HKLM "SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
  ${If} $0 == ""
    MessageBox MB_ICONEXCLAMATION "没有检测到 Microsoft Edge WebView2 Runtime。请连接网络后手动安装，然后重新打开 AirShare：$\r$\nhttps://go.microsoft.com/fwlink/p/?LinkId=2124703"
  ${EndIf}

  ; .NET 10 Desktop Runtime is not bundled. Start the helper asynchronously so
  ; NSIS can poll its progress file and repaint the install page while the
  ; 60 MB runtime downloads.
  DetailPrint "正在检查 .NET 10 Desktop Runtime…"
  CreateDirectory "$TEMP\AirShare-dotnet"
  Delete "$TEMP\AirShare-dotnet\install-dotnet.phase"
  Delete "$TEMP\AirShare-dotnet\install-dotnet.percent"
  Delete "$TEMP\AirShare-dotnet\install-dotnet.done"
  SetDetailsView show
  SetDetailsPrint both
  ClearErrors
  IfFileExists "$WINDIR\SysNative\WindowsPowerShell\v1.0\powershell.exe" 0 dotnet_powershell32
    Exec '"$WINDIR\SysNative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$INSTDIR\Ensure-DotNet.ps1"'
    Goto dotnet_powershell_started
  dotnet_powershell32:
    Exec '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$INSTDIR\Ensure-DotNet.ps1"'
  dotnet_powershell_started:
  IfErrors dotnet_start_failed

  StrCpy $R1 0
  dotnet_wait:
    Sleep 800
    IntOp $R1 $R1 + 1
    IfFileExists "$TEMP\AirShare-dotnet\install-dotnet.done" 0 dotnet_poll
    Goto dotnet_finished
  dotnet_poll:
    IfFileExists "$TEMP\AirShare-dotnet\install-dotnet.phase" 0 dotnet_timeout
    FileOpen $R2 "$TEMP\AirShare-dotnet\install-dotnet.phase" r
    FileRead $R2 $R3
    FileClose $R2
    FileOpen $R2 "$TEMP\AirShare-dotnet\install-dotnet.percent" r
    FileRead $R2 $R4
    FileClose $R2
    ${If} $R3 == "downloading"
      DetailPrint "正在下载 .NET 10 Desktop Runtime… $R4%"
    ${ElseIf} $R3 == "installing"
      DetailPrint "正在安装 .NET 10 Desktop Runtime…"
    ${ElseIf} $R3 == "verifying"
      DetailPrint "正在校验 .NET 10 Desktop Runtime…"
    ${ElseIf} $R3 == "checking"
      DetailPrint "正在检查 .NET 10 Desktop Runtime…"
    ${EndIf}
  dotnet_timeout:
    ${If} $R1 > 1500
      SetDetailsPrint both
      MessageBox MB_ICONSTOP "下载/安装 .NET 10 Desktop Runtime 超时。请检查网络后重试，或手动安装：$\r$\nhttps://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe$\r$\n$\r$\n详细日志：C:\ProgramData\AirShare\install-dotnet.log"
      Abort
    ${EndIf}
    Goto dotnet_wait

  dotnet_finished:
    SetDetailsPrint both
    FileOpen $R2 "$TEMP\AirShare-dotnet\install-dotnet.done" r
    FileRead $R2 $R0
    FileClose $R2
    Delete "$INSTDIR\Ensure-DotNet.ps1"
    ${If} $R0 != 0
      MessageBox MB_ICONSTOP "AirShare 需要 .NET 10 Desktop Runtime（Windows Desktop Runtime 10.x）。$\r$\n$\r$\n自动下载/安装失败。请连接网络后重新运行安装程序，或先手动安装：$\r$\nhttps://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe$\r$\n$\r$\n详细日志：C:\ProgramData\AirShare\install-dotnet.log"
      Abort
    ${EndIf}
    Goto dotnet_ready

  dotnet_start_failed:
    SetDetailsPrint both
    Delete "$INSTDIR\Ensure-DotNet.ps1"
    MessageBox MB_ICONSTOP "无法启动 PowerShell 来安装 .NET 10 Desktop Runtime。请手动安装：$\r$\nhttps://aka.ms/dotnet/10.0/windowsdesktop-runtime-win-x64.exe"
    Abort

  dotnet_ready:

  ; True Windows service, local system account, automatic startup.
  DetailPrint "正在注册 AirShare 后台服务..."
  nsExec::ExecToLog '"$INSTDIR\service\AirShareService.exe" --install'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "AirShare 后台服务注册失败。请以管理员身份重新运行安装程序。"
    Abort
  ${EndIf}

  ; Allow LAN traffic through Windows Firewall for the bundled Python runtime.
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="AirShare"'
  nsExec::ExecToLog 'netsh advfirewall firewall add rule name="AirShare" dir=in action=allow program="$INSTDIR\runtime\pythonw.exe" enable=yes profile=any'

  ; Service runs as LocalSystem; make its data and received-files folders usable by users.
  ReadEnvStr $0 "PROGRAMDATA"
  ReadEnvStr $1 "PUBLIC"
  CreateDirectory "$0\AirShare"
  CreateDirectory "$1\AirShare"
  nsExec::ExecToLog 'icacls "$0\AirShare" /grant *S-1-5-32-545:(OI)(CI)M /T'
  nsExec::ExecToLog 'icacls "$1\AirShare" /grant *S-1-5-32-545:(OI)(CI)M /T'

  ; Tray starts at login; service starts at boot independently.
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AirShareTray" '"$INSTDIR\tray\AirShareTray.exe" --tray'

  CreateDirectory "$SMPROGRAMS\AirShare"
  CreateShortCut "$DESKTOP\AirShare.lnk" "$INSTDIR\tray\AirShareTray.exe" "--tray" "$INSTDIR\tray\AirShareTray.exe" 0
  CreateShortCut "$SMPROGRAMS\AirShare\AirShare.lnk" "$INSTDIR\tray\AirShareTray.exe" "--tray" "$INSTDIR\tray\AirShareTray.exe" 0
  CreateShortCut "$SMPROGRAMS\AirShare\卸载 AirShare.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKLM "Software\AirShare" "Install_Dir" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "DisplayName" "AirShare"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "Publisher" "AirShare"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "DisplayIcon" "$INSTDIR\tray\AirShareTray.exe"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "InstallLocation" "$INSTDIR"
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "NoModify" 1
  WriteRegDWORD HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare" "NoRepair" 1

  WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  SetRegView 64
  nsExec::ExecToLog 'taskkill /F /IM AirShareTray.exe'
  IfFileExists "$INSTDIR\service\AirShareService.exe" 0 no_service
    nsExec::ExecToLog '"$INSTDIR\service\AirShareService.exe" --uninstall'
    Sleep 1500
  no_service:
  nsExec::ExecToLog 'netsh advfirewall firewall delete rule name="AirShare"'
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AirShareTray"
  Delete "$DESKTOP\AirShare.lnk"
  Delete "$SMPROGRAMS\AirShare\AirShare.lnk"
  Delete "$SMPROGRAMS\AirShare\卸载 AirShare.lnk"
  RMDir "$SMPROGRAMS\AirShare"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\AirShare"
  DeleteRegKey HKLM "Software\AirShare"
  RMDir /r "$INSTDIR"
  MessageBox MB_ICONINFORMATION "AirShare 已卸载。$\r$\n$\r$\n为防止误删，已经收到的文件和历史记录仍然保留：$\r$\nC:\Users\Public\AirShare$\r$\nC:\ProgramData\AirShare"
SectionEnd
