[Setup]
AppName=YTDL Studio
AppVersion={#Version}
AppId=YTDLStudio
DefaultDirName={localappdata}\Programs\YTDL Studio
PrivilegesRequired=lowest
SetupIconFile=..\src\ytdl_studio\resources\icon.ico
OutputDir=..\dist
OutputBaseFilename=YTDLStudio-{#Version}-windows-x64-setup
Compression=lzma2
[Files]
Source: "..\dist\YTDLStudio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"
[Icons]
Name: "{autoprograms}\YTDL Studio"; Filename: "{app}\YTDLStudio.exe"
