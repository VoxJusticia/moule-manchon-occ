; Mini installateur Windows (Inno Setup 6), pour l'utilisateur courant : aucun droit administrateur.
;   iscc /DVERSION=1.3 packaging\windows\installateur.iss     (après packaging/construire.py)
;
; - Installe dans %LOCALAPPDATA%\Programs\Morpheus.
; - Relancé alors que l'appli est déjà installée par lui : autre version -> METTRE À JOUR (ou désinstaller) ;
;   même version -> DÉSINSTALLER (ou réparer).
; - La désinstallation n'enlève que ce que l'installateur a posé (fichiers, raccourcis qu'il a créés,
;   cache de l'exécutable). Une version lancée depuis les sources, ses raccourcis et les moules générés
;   (Documents\Morpheus) ne sont jamais touchés.

#ifndef VERSION
  #define VERSION "0"
#endif
#define NOM "Morpheus"
#define EXE "Morpheus.exe"

[Setup]
AppId={{6F1C2A7E-4B0D-4E8A-9C35-2D7B8E51A9F4}
AppName={#NOM}
AppVersion={#VERSION}
AppVerName={#NOM} {#VERSION}
AppPublisher=Morpheus (open source)
AppPublisherURL=https://github.com/VoxJusticia/morpheus
DefaultDirName={localappdata}\Programs\{#NOM}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=Morpheus-Windows-installateur
SetupIconFile=..\icone.ico
UninstallDisplayIcon={app}\{#EXE}
UninstallDisplayName={#NOM}
Compression=lzma2/ultra64
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
LicenseFile=..\..\LICENSE
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[InstallDelete]
; mise à jour : les bibliothèques de l'ancienne version sont retirées avant la copie (pas de mélange)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\{#NOM}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; raccourcis créés seulement s'il n'en existe pas déjà un du même nom (ex. version lancée depuis les sources) :
; ceux qui existaient ne sont ni remplacés ni supprimés à la désinstallation.
Name: "{userprograms}\{#NOM}"; Filename: "{app}\{#EXE}"; Check: RaccourciLibre(ExpandConstant('{userprograms}\{#NOM}.lnk'))
Name: "{userdesktop}\{#NOM}"; Filename: "{app}\{#EXE}"; Check: RaccourciLibre(ExpandConstant('{userdesktop}\{#NOM}.lnk'))

[Run]
Filename: "{app}\{#EXE}"; Description: "Lancer {#NOM}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; cache de lecture des STEP de l'exécutable (la version source garde le sien dans son dossier)
Type: filesandordirs; Name: "{localappdata}\{#NOM}\cache"
Type: dirifempty; Name: "{localappdata}\{#NOM}"

[Code]
const
  CLE = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1C2A7E-4B0D-4E8A-9C35-2D7B8E51A9F4}_is1';

function RaccourciLibre(Chemin: String): Boolean;
begin
  Result := not FileExists(Chemin);
end;

function InitializeSetup(): Boolean;
var
  Desinst, Version: String;
  Code, Choix: Integer;
begin
  Result := True;
  if not RegQueryStringValue(HKCU, CLE, 'UninstallString', Desinst) then
    Exit;                                   // pas encore installé par cet installateur : installation normale
  RegQueryStringValue(HKCU, CLE, 'DisplayVersion', Version);
  if Version <> '{#VERSION}' then
  begin
    // autre version installée : mise à jour proposée en premier (dossier, raccourcis et réglages conservés)
    Choix := TaskDialogMsgBox('{#NOM} ' + Version + ' est déjà installé.',
                              'Mettre à jour vers la version {#VERSION}, ou le désinstaller ?',
                              mbConfirmation, MB_YESNOCANCEL,
                              ['Mettre à jour vers {#VERSION}', 'Désinstaller'], 0);
    if Choix = IDNO then
    begin
      Exec(RemoveQuotes(Desinst), '', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code);
      Result := False;
    end
    else if Choix = IDCANCEL then
      Result := False;
  end
  else
  begin
    // même version : relancer l'installateur sert à désinstaller (ou à réparer)
    Choix := TaskDialogMsgBox('{#NOM} {#VERSION} est déjà installé.',
                              'Le désinstaller, ou le réinstaller (réparation) ?',
                              mbConfirmation, MB_YESNOCANCEL, ['Désinstaller', 'Réinstaller'], 0);
    if Choix = IDYES then
    begin
      Exec(RemoveQuotes(Desinst), '', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code);
      Result := False;
    end
    else if Choix = IDCANCEL then
      Result := False;
  end;
end;

// Fiche « LiensApplis » (permet aux autres applis de nous envoyer des fichiers) : supprimée seulement si
// elle désigne CETTE installation, pas une version lancée depuis les sources.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Fiche, Cible: String;
  Contenu: AnsiString;
begin
  if CurUninstallStep <> usPostUninstall then
    Exit;
  Fiche := ExpandConstant('{userappdata}\LiensApplis\morpheus.json');
  if not LoadStringFromFile(Fiche, Contenu) then
    Exit;
  Cible := ExpandConstant('{app}');
  StringChangeEx(Cible, '\', '\\', True);
  if Pos(Lowercase(Cible), Lowercase(String(Contenu))) > 0 then
    DeleteFile(Fiche);
end;
