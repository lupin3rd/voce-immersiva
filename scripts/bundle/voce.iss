; Inno Setup — installer per-utente di voce immersiva (Windows).
;
; Compila dalla radice del repo, dopo scripts/bundle/build.py:
;   ISCC.exe scripts\bundle\voce.iss
; Produce dist\voce-immersiva-setup.exe accanto al bundle dist\voce\.
;
; Perché PrivilegesRequired=lowest: installazione nella cartella utente, senza
; UAC. Un teatro accende il portatile e deve poter installare senza admin.

[Setup]
AppId={{6B2E6C1E-9B0E-4C7A-9E77-6F1E3C2A1D10}
AppName=Voce Immersiva
AppVersion=0.2.0
AppPublisher=voce immersiva
DefaultDirName={autopf}\Voce Immersiva
DefaultGroupName=Voce Immersiva
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=voce-immersiva-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern
UninstallDisplayName=Voce Immersiva

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Files]
; tutto il bundle onedir: python, DLL, lessici, modelli.
; Esclude i file del portable: l'installazione usa %LOCALAPPDATA% per i dati.
Source: "..\..\dist\voce\*"; DestDir: "{app}"; \
  Excludes: "portable,Avvia voce.bat,LEGGIMI.txt"; \
  Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
; vocew.exe = build windowed, niente finestra console: doppio clic -> browser
Name: "{group}\Voce Immersiva"; Filename: "{app}\vocew.exe"
Name: "{group}\Voce Immersiva (demo)"; Filename: "{app}\vocew.exe"; Parameters: "--demo"
Name: "{userdesktop}\Voce Immersiva"; Filename: "{app}\vocew.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Crea un'icona sul desktop"; GroupDescription: "Collegamenti:"

[Run]
Filename: "{app}\vocew.exe"; Description: "Avvia Voce Immersiva"; Flags: nowait postinstall skipifsilent
