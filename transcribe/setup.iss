; ตัวติดตั้ง Arunlab ถอดเสียง (Inno Setup 6) — build.py เรียกให้อัตโนมัติ

#define AppName "Arunlab Transcribe"
#define AppVersion "1.2.0"
#define AppPublisher "arthit.f"
#define AppExe "ArunlabTranscribe.exe"

[Setup]
; รุ่นก่อนชื่อ OpenThai… — ติดตั้งที่โฟลเดอร์ชื่อใหม่ และลบของเดิมออก (AppId เดิม จึงเป็นการอัปเดตทับ)
UsePreviousAppDir=no
UsePreviousGroup=no
AppId={{4C1E7B92-2D5A-4F6E-8B3C-91A0D7E5F264}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Developed by {#AppPublisher}. ASR model by iApp Technology (OpenThai Community License 1.0)
DefaultDirName={autopf}\ArunlabTranscribe
DefaultGroupName=Arunlab ถอดเสียง
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=ArunlabTranscribe_Setup_v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExe}

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; ของรุ่นที่ยังชื่อ OpenThai
Type: filesandordirs; Name: "{autopf}\OpenThaiTranscribe"
Type: files; Name: "{userdesktop}\OpenThai ถอดเสียง.lnk"
Type: filesandordirs; Name: "{autoprograms}\OpenThai ถอดเสียง"

[Files]
Source: "dist\ArunlabTranscribe\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Arunlab ถอดเสียง"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\Arunlab ถอดเสียง"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open Arunlab Transcribe"; Flags: nowait postinstall skipifsilent
