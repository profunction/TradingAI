#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

[Setup]
AppId={{55B78852-CB62-4D7B-BED9-C164DAFF6190}
AppName=Nightbrew AI Trading Terminal
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\Nightbrew
DefaultGroupName=Nightbrew
OutputDir=..\dist\installer
OutputBaseFilename=NightbrewSetup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\Nightbrew\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\DEPLOYMENT.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\TradingAI"; Filename: "{app}\Nightbrew.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\Nightbrew.exe"; Description: "Launch TradingAI"; Flags: postinstall nowait skipifsilent
