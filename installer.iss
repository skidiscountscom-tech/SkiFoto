; Program de instalare SkiFoto (Inno Setup 6)
; Construire:  ISCC.exe /DVersiune=2.0.0 installer.iss   ->  Output\SkiFoto_Setup.exe
; Se instaleaza pentru utilizatorul curent (nu cere drepturi de administrator).

#ifndef Versiune
  #define Versiune "2.0.0"
#endif

[Setup]
AppId={{735D67E1-26EC-43F7-AB47-8A315B7F64A8}
AppName=SkiFoto
AppVersion={#Versiune}
AppVerName=SkiFoto {#Versiune}
AppPublisher=SC SKI-DISCOUNT SRL
DefaultDirName={localappdata}\Programs\SkiFoto
DefaultGroupName=SkiFoto
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename=SkiFoto_Setup
SetupIconFile=skifoto.ico
UninstallDisplayIcon={app}\SkiFoto.exe
UninstallDisplayName=SkiFoto
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Pictogramă SkiFoto pe Desktop"; GroupDescription: "Scurtături:"

[InstallDelete]
; la actualizare se sterg bibliotecile vechi ca sa nu ramana amestecate cu cele noi
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\SkiFoto\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SkiFoto"; Filename: "{app}\SkiFoto.exe"
Name: "{autodesktop}\SkiFoto"; Filename: "{app}\SkiFoto.exe"; Tasks: desktopicon

[Run]
; ruleaza si la actualizarea automata (silentioasa), ca programul sa porneasca din nou singur
Filename: "{app}\SkiFoto.exe"; Description: "Pornește SkiFoto"; Flags: nowait postinstall
