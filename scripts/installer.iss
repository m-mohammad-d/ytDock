; Inno Setup recipe for the Windows YTDock installer.
; Build with: ISCC.exe /DVersion=<MAJOR.MINOR.PATCH> scripts\installer.iss

#ifndef Version
#error Version must be provided, for example /DVersion=1.0.0
#endif

[Setup]
AppId=com.ytdock.YTDock
AppName=YTDock
AppVersion={#Version}
AppVerName=YTDock {#Version}
AppPublisher=YTDock Contributors
AppPublisherURL=https://github.com/m-mohammad-d/ytDock
AppSupportURL=https://github.com/m-mohammad-d/ytDock
AppUpdatesURL=https://github.com/m-mohammad-d/ytDock
AppCopyright=Copyright (c) 2026 YTDock Contributors
DefaultDirName={localappdata}\Programs\YTDock
DefaultGroupName=YTDock
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\src\ytdl_studio\resources\icon.ico
UninstallDisplayIcon={app}\YTDock.exe
UninstallDisplayName=YTDock
OutputDir=..\dist
OutputBaseFilename=YTDock-{#Version}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
VersionInfoVersion={#Version}
VersionInfoProductVersion={#Version}
VersionInfoProductTextVersion={#Version}
VersionInfoTextVersion={#Version}
VersionInfoCompany=YTDock Contributors
VersionInfoDescription=A desktop interface for yt-dlp
VersionInfoCopyright=Copyright (c) 2026 YTDock Contributors
VersionInfoProductName=YTDock
VersionInfoOriginalFileName=YTDock-{#Version}-windows-x64-setup.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\YTDock.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\YTDock"; Filename: "{app}\YTDock.exe"; IconFilename: "{app}\YTDock.exe"
Name: "{autoprograms}\Uninstall YTDock"; Filename: "{uninstallexe}"
Name: "{autodesktop}\YTDock"; Filename: "{app}\YTDock.exe"; IconFilename: "{app}\YTDock.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\YTDock.exe"; Description: "Launch YTDock"; Flags: nowait postinstall skipifsilent
