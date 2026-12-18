; Inno Setup script: makes Hyphae-<version>-windows-setup.exe from the packed program.
; tools/package.py runs it when Inno Setup (iscc) is installed; it passes the version and the folders:
;   iscc /DAppVersion=0.1.0 /DSourceDir=...\Hyphae /DIconDir=...\icons /DOutputDir=...\dist hyphae.iss
; The installer asks no questions it does not need, installs for the current user (no admin rights),
; and puts a Start menu entry with its own icon for the menu and for every app.
; Your own files are in %APPDATA%\Hyphae and are never removed by the uninstaller.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6D1F3C52-8B3E-4E1B-9F7A-48A1D0C3B7E1}
AppName=Hyphae
AppVersion={#AppVersion}
AppPublisher=thomas666-beast
AppPublisherURL=https://github.com/thomas666-beast/Hyphae
DefaultDirName={localappdata}\Programs\Hyphae
DefaultGroupName=Hyphae
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename=Hyphae-{#AppVersion}-windows-setup
SetupIconFile={#IconDir}\hyphae.ico
UninstallDisplayIcon={app}\Hyphae.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Hyphae"; Filename: "{app}\Hyphae.exe"; IconFilename: "{app}\icons\hyphae.ico"
Name: "{group}\Hyphae Radio"; Filename: "{app}\Hyphae.exe"; Parameters: "--run radio"; IconFilename: "{app}\icons\radio.ico"
Name: "{group}\Hyphae Site"; Filename: "{app}\Hyphae.exe"; Parameters: "--run site"; IconFilename: "{app}\icons\site.ico"
Name: "{group}\Hyphae Tube"; Filename: "{app}\Hyphae.exe"; Parameters: "--run tube"; IconFilename: "{app}\icons\tube.ico"
Name: "{group}\Hyphae Movie"; Filename: "{app}\Hyphae.exe"; Parameters: "--run movie"; IconFilename: "{app}\icons\movie.ico"
Name: "{group}\Hyphae Chat"; Filename: "{app}\Hyphae.exe"; Parameters: "--run chat"; IconFilename: "{app}\icons\chat.ico"
Name: "{group}\Hyphae Social"; Filename: "{app}\Hyphae.exe"; Parameters: "--run social"; IconFilename: "{app}\icons\social.ico"
Name: "{group}\Hyphae Drive"; Filename: "{app}\Hyphae.exe"; Parameters: "--run drive"; IconFilename: "{app}\icons\drive.ico"
Name: "{group}\Uninstall Hyphae"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Hyphae"; Filename: "{app}\Hyphae.exe"; IconFilename: "{app}\icons\hyphae.ico"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "A Hyphae icon on the desktop"; Flags: unchecked

[Run]
Filename: "{app}\Hyphae.exe"; Description: "Start Hyphae"; Flags: nowait postinstall skipifsilent
