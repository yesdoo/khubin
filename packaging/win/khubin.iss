; The installer of Khubin for Windows. build.py --setup compiles it with Inno Setup 6.7 or 7.
; This file is UTF-8 with a BOM, because it contains Thai.
;
; For one person, without administrator rights: everything lies below %LOCALAPPDATA%\Programs\Khubin and in HKEY_CURRENT_USER.
; What the person sees: one page that says what Khubin does with pictures and sound, "Install", and "Start Khubin".
;
;   Khubin-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART        installs or updates without a word, and starts nothing
;   Khubin-Setup.exe /SILENT /UPDATE=1                               for khubin/update.py: shows its progress and starts Khubin afterwards
;   both end a Khubin that is running
;   unins000.exe /VERYSILENT                                         removes it and keeps the settings, because nobody could be asked

#ifndef Version
  #error "build.py passes /DVersion, /DNumbers, /DArch, /DSource and /DWebView2"
#endif
#define Site "https://github.com/yesdoo/khubin"
; The same in khubin.c
#define AppUserModelId "KhubinDesktop.Khubin"

[Setup]
; Never change this one: Windows recognises an installed Khubin by it.
AppId={{5B0F7D62-94C4-4F0C-9C0B-6E1B6B0C7A31}
AppName={cm:Name}
AppVersion={#Version}
AppVerName={cm:Name} {#Version}
AppPublisher=The Khubin project
AppPublisherURL={#Site}
AppSupportURL={#Site}/issues
AppUpdatesURL={#Site}/releases
VersionInfoVersion={#Numbers}
VersionInfoProductName=Khubin
VersionInfoDescription=Khubin
SetupIconFile=..\..\khubin\ui\icons\khubin.ico
WizardSmallImageFile=khubin.png
WizardImageFile=side.png
WizardSizePercent=120,125
UninstallDisplayIcon={app}\khubinw.exe
UninstallDisplayName={cm:Name}

PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Khubin
; Windows 10 22H2, as in khubin/host/win.py; and Windows Server 2022, on which it is tested
MinVersion=10.0.19045
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
; also on Windows 11 for ARM, where it runs translated
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

; As few questions as possible
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
; Thai on a Thai Windows, otherwise English. "auto" would ask everybody whose language is neither of the two.
ShowLanguageDialog=no
WizardStyle=modern dynamic
SetupMutex=Khubin.Setup
; {app}\bin comes into the person's PATH, see AddToPath
ChangesEnvironment=yes

; We end Khubin ourselves, see StopKhubin. The way of Windows, the Restart Manager, asks windows to close; most of our processes have none,
; and the person would get a page with a question that they cannot answer.
CloseApplications=no
; This switch would protect an installer with administrator rights. Ours has none, but would pass the restriction on to Khubin and from
; there to every program that Khubin opens.
RedirectionGuard=no

Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
#ifdef Signed
; signs Setup itself, the copy of itself that it runs from the folder for temporary files, and the uninstaller
SignTool=khubin
#endif

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"; InfoBeforeFile: "before.en.txt"
Name: "th"; MessagesFile: "compiler:Languages\Thai.isl"; InfoBeforeFile: "before.th.txt"

[Messages]
en.InfoBeforeLabel=Good to know before you install it
th.InfoBeforeLabel=ควรรู้ก่อนติดตั้ง
; This page is the only one before the installation, see CurPageChanged
en.InfoBeforeClickLabel=Read this, then click Install.
th.InfoBeforeClickLabel=อ่านแล้วกด ติดตั้ง

en.FinishedHeadingLabel=[name] is ready
en.FinishedLabel=You find it in the Start menu.
; Inno Setup's own Thai is hard to read in these
th.WizardInstalling=กำลังติดตั้ง
th.InstallingLabel=รอสักครู่
th.FinishedHeadingLabel=[name]พร้อมแล้ว
th.FinishedLabel=เปิดได้จากเมนูเริ่ม
th.ClickFinish=กด เสร็จสิ้น เพื่อปิดหน้าต่างนี้
th.ConfirmUninstall=ลบ%1ออกจากเครื่องนี้ใช่ไหม?
th.UninstallStatusLabel=รอสักครู่
th.UninstalledAll=ลบ%1ออกแล้ว

[LangOptions]
; Its small Tahoma is hard to read as well. This font is part of Windows 10 and 11
th.DialogFontName=Leelawadee UI
th.DialogFontSize=10

[CustomMessages]
en.Name=Khubin
th.Name=คู่บิน
en.Shortcut=Khubin
; Start finds it under both names
th.Shortcut=คู่บิน (Khubin)
en.About=Run your computer by talking or typing
th.About=สั่งคอมด้วยเสียงหรือพิมพ์
en.Start=Start Khubin
th.Start=เปิดคู่บิน
en.WebView=Getting the part of Windows that shows Khubin (WebView2 by Microsoft) ...
th.WebView=กำลังติดตั้งส่วนของ Windows ที่ใช้แสดงคู่บิน (WebView2 ของ Microsoft) ...
en.StillRunning=Khubin is still running and does not close. Restart Windows, then try again.
th.StillRunning=คู่บินยังทำงานอยู่และปิดไม่ลง เปิด Windows ใหม่ แล้วลองอีกครั้ง
en.AlsoSettings=Khubin is being removed.%n%nAlso delete your settings, the keys you have given Khubin and the list of your phones?
th.AlsoSettings=กำลังลบคู่บินออก%n%nลบการตั้งค่า คีย์ที่ให้คู่บินไว้ และรายชื่อมือถือที่จับคู่ไว้ด้วยไหม?

[InstallDelete]
; What an older version has left must not mix with the new one: Python would load it.
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\licences"
Type: files; Name: "{app}\*.pyd"
Type: files; Name: "{app}\*.dll"
Type: files; Name: "{app}\python*"
; An update in another language than the first installation. The one that stays is only overwritten: people pin it to Start.
Type: files; Name: "{autoprograms}\Khubin.lnk"; Languages: th
Type: files; Name: "{autoprograms}\คู่บิน (Khubin).lnk"; Languages: en

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Windows 11 has WebView2, which shows our pages; a small number of Windows 10 does not. 2 MB by Microsoft, which fetch the rest.
Source: "{#WebView2}"; DestDir: "{tmp}"; DestName: "WebView2Setup.exe"; Flags: deleteafterinstall; Check: not HasWebView2

[Icons]
; The AppUserModelID joins the shortcut, the taskbar button and the notifications.
Name: "{autoprograms}\{cm:Shortcut}"; Filename: "{app}\khubinw.exe"; WorkingDir: "{%USERPROFILE}"; Comment: "{cm:About}"; IconFilename: "{app}\app\khubin\ui\icons\khubin.ico"; AppUserModelID: "{#AppUserModelId}"

[Run]
; Without administrator rights it installs for this person only. When it fails, for lack of internet for instance, Khubin says so itself.
Filename: "{tmp}\WebView2Setup.exe"; Parameters: "/silent /install"; StatusMsg: "{cm:WebView}"; Flags: waituntilterminated; Check: not HasWebView2
; Somebody may have started Setup "as administrator". Khubin must not get these rights: everything that it opens would have them too. The
; Explorer that is running already starts it like any other program of the person.
Filename: "{app}\khubinw.exe"; Description: "{cm:Start}"; Flags: nowait postinstall skipifsilent; Check: not IsAdmin
Filename: "{win}\explorer.exe"; Parameters: """{app}\khubinw.exe"""; Description: "{cm:Start}"; Flags: nowait postinstall skipifsilent; Check: IsAdmin
; After an update that the person has started inside Khubin it comes back by itself.
Filename: "{app}\khubinw.exe"; Flags: nowait; Check: IsUpdate and not IsAdmin
Filename: "{win}\explorer.exe"; Parameters: """{app}\khubinw.exe"""; Flags: nowait; Check: IsUpdate and IsAdmin

[UninstallDelete]
; Nothing of ours writes there, but should something have come into it the folder would stay.
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\app"

[Code]
const
  // Every process of Khubin holds this mutex as long as it lives, and ends itself when this event is set (khubin.c).
  Alive = 'Local\Khubin.Alive';
  Leave = 'Local\Khubin.Leave';
  EVENT_MODIFY_STATE = 2;
  // What Khubin itself writes into the registry (khubin/host/win.py): starting with Windows, and its name and icon for notifications
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  ApprovedKey = 'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run';
  ToastKey = 'Software\Classes\AppUserModelId\{#AppUserModelId}';

function OpenEvent(Access: DWORD; Inherit: BOOL; Name: String): THandle;
external 'OpenEventW@kernel32.dll stdcall';

function SetEvent(Event: THandle): BOOL;
external 'SetEvent@kernel32.dll stdcall';

function CloseHandle(Handle: THandle): BOOL;
external 'CloseHandle@kernel32.dll stdcall';

function WebView2At(const Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version)
    and (Version <> '') and (Version <> '0.0.0.0');
end;

// For the whole computer it stands in the 32 bit part of the registry, for one person in their own:
// learn.microsoft.com/microsoft-edge/webview2/concepts/distribution
function HasWebView2: Boolean;
begin
  Result := WebView2At(HKLM32) or WebView2At(HKCU);
end;

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function Gone(const Seconds: Integer): Boolean;
var
  I: Integer;
begin
  for I := 1 to Seconds * 5 do begin
    if not CheckForMutexes(Alive) then
      break;
    Sleep(200);
  end;
  Result := not CheckForMutexes(Alive);
end;

// Ask Khubin to leave, wait for it, and end it when it does not. True when nothing of it runs any more. Never by the name of the program:
// whatever else is called so belongs to somebody else.
function StopKhubin: Boolean;
var
  Exe: String;
  Code, Patience: Integer;
  Event: THandle;
begin
  Result := not CheckForMutexes(Alive);
  if Result then
    exit;
  Exe := ExpandConstant('{app}\khubinw.exe');
  Patience := 1;                        // nobody has heard it, or Khubin has said no
  if FileExists(Exe) and Exec(Exe, 'quit', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code) and (Code = 0) then
    Patience := 10;
  Result := Gone(Patience);
  if not Result then begin
    Event := OpenEvent(EVENT_MODIFY_STATE, False, Leave);
    if Event <> 0 then begin
      SetEvent(Event);
      Result := Gone(5);
      CloseHandle(Event);
    end;
  end;
end;

// The PATH of the person without our folder. Windows itself leaves entries as they were typed, so upper and lower case may differ.
function PathWithoutUs(const Path: String): String;
var
  Rest, Entry, Ours: String;
  I: Integer;
begin
  Ours := Lowercase(ExpandConstant('{app}\bin'));
  Rest := Path;
  while Rest <> '' do begin
    I := Pos(';', Rest);
    if I = 0 then
      I := Length(Rest) + 1;
    Entry := Copy(Rest, 1, I - 1);
    Delete(Rest, 1, I);
    if (Entry <> '') and (Lowercase(RemoveBackslash(Entry)) <> Ours) then begin
      if Result <> '' then
        Result := Result + ';';
      Result := Result + Entry;
    end;
  end;
end;

procedure SetPath(const Us: Boolean);
var
  Before, After: String;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Before) then begin
    // A PATH that is there but cannot be read as text is not ours to replace
    if RegValueExists(HKCU, 'Environment', 'Path') then
      exit;
    Before := '';
  end;
  After := PathWithoutUs(Before);
  if Us then begin
    if Pos(';' + Lowercase(ExpandConstant('{app}\bin')) + ';', ';' + Lowercase(Before) + ';') > 0 then
      exit;                             // an update: leave it as the person has it
    if After <> '' then
      After := After + ';';
    After := After + ExpandConstant('{app}\bin');
  end;
  if After = Before then
    exit;
  if After = '' then
    RegDeleteValue(HKCU, 'Environment', 'Path')
  else
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', After);
end;

// The button of the last page before the installation says "Install". Setup does that by itself only for the page that we skip.
procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpInfoBefore then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall)
  else if CurPageID = wpFinished then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonFinish)
  else
    WizardForm.NextButton.Caption := SetupMessage(msgButtonNext);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if not StopKhubin then
    Result := CustomMessage('StillRunning');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    SetPath(True);
end;

// msedgewebview2.exe, which shows our pages, lives a moment longer than Khubin and holds its files.
procedure RemoveFolder(const Name: String);
var
  I: Integer;
begin
  for I := 1 to 100 do begin
    if not DirExists(Name) or DelTree(Name, True, True, True) then
      break;
    Sleep(200);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
begin
  if CurUninstallStep = usAppMutexCheck then begin
    // This step comes after "Are you sure?". InitializeUninstall comes before: whoever then said no would find Khubin ended.
    if not StopKhubin then begin
      SuppressibleMsgBox(CustomMessage('StillRunning'), mbError, MB_OK, IDOK);
      Abort;
    end;
  end else if CurUninstallStep = usUninstall then begin
    SetPath(False);
    RegDeleteValue(HKCU, RunKey, 'Khubin');
    RegDeleteValue(HKCU, ApprovedKey, 'Khubin');
    RegDeleteKeyIncludingSubkeys(HKCU, ToastKey);
    // The keys lie in the Credential Manager, and only our program can take them out: so the question comes before it goes.
    if not UninstallSilent then
      if MsgBox(CustomMessage('AlsoSettings'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then begin
        Exec(ExpandConstant('{app}\khubinw.exe'), '--forget-keys', '', SW_SHOWNORMAL, ewWaitUntilTerminated, Code);
        RemoveFolder(ExpandConstant('{userappdata}\Khubin'));
      end;
  end else if CurUninstallStep = usPostUninstall then
    // The log, the speech models, what WebView2 keeps, and updates: all that can be made or fetched again
    RemoveFolder(ExpandConstant('{localappdata}\Khubin'));
end;
