; ตัวติดตั้ง Arunlab จับคู่ข้อมูล (Inno Setup 6) — build.py เรียกให้อัตโนมัติ พร้อมส่ง /DAppVersion

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Arunlab Merge"
#define AppPublisher "arthit.f"
#define AppExe "ArunlabMerge.exe"

[Setup]
; รุ่นก่อนชื่อ OpenThai… — ติดตั้งที่โฟลเดอร์ชื่อใหม่ และลบของเดิมออก (AppId เดิม จึงเป็นการอัปเดตทับ)
UsePreviousAppDir=no
UsePreviousGroup=no
AppId={{9B2F6C41-7E3D-4A58-9C1B-5D0E8F27A3C6}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Developed by {#AppPublisher}
DefaultDirName={autopf}\ArunlabMerge
DefaultGroupName=Arunlab จับคู่ข้อมูล
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=ArunlabMerge_Setup_v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; ของรุ่นที่ยังชื่อ OpenThai
Type: filesandordirs; Name: "{autopf}\OpenThaiMerge"
Type: files; Name: "{userdesktop}\OpenThai จับคู่ข้อมูล.lnk"
Type: filesandordirs; Name: "{autoprograms}\OpenThai จับคู่ข้อมูล"
; ลบไฟล์ของรุ่นเก่าก่อนติดตั้งทับ (ค่าตั้งของผู้ใช้เก็บใน registry/AppData ไม่ถูกลบ)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\ArunlabMerge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Arunlab จับคู่ข้อมูล"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\Arunlab จับคู่ข้อมูล"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open Arunlab Merge"; Flags: nowait postinstall skipifsilent
