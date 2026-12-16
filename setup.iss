; สคริปต์สร้างตัวติดตั้ง Arunlab OCR (Inno Setup 6)
; build.bat จะเรียกไฟล์นี้ให้อัตโนมัติถ้าเครื่องมี Inno Setup

#define AppName "Arunlab OCR"
#define AppVersion "1.9.0"
#define AppPublisher "arthit.f"
#define AppExe "ArunlabOCR.exe"

[Setup]
; รุ่นก่อนชื่อ OpenThai… — ติดตั้งที่โฟลเดอร์ชื่อใหม่ และลบของเดิมออก (AppId เดิม จึงเป็นการอัปเดตทับ)
UsePreviousAppDir=no
UsePreviousGroup=no
AppId={{8F3C2A41-6B7D-4E2A-9C1F-0A5B7E3D2C91}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppCopyright=Developed by {#AppPublisher}. OCR model by iApp Technology (Apache-2.0)
DefaultDirName={autopf}\ArunlabOCR
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; ติดตั้งได้โดยไม่ต้องเป็น admin (ลงเฉพาะผู้ใช้คนนี้) หรือเลือกลงทั้งเครื่องได้
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=ArunlabOCR_Setup_v{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=app_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
CloseApplications=yes
VersionInfoVersion={#AppVersion}.0.0
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Setup
VersionInfoProductName={#AppName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "สร้างไอคอนบนหน้าจอ (Desktop shortcut)"; GroupDescription: "ทางลัด:"
Name: "contextmenu"; Description: "เพิ่มเมนูคลิกขวา ""อ่านด้วย Arunlab OCR"" ให้ไฟล์ PDF และรูปภาพ"; GroupDescription: "เมนูคลิกขวา:"

[Files]
Source: "dist\ArunlabOCR\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; ของรุ่นที่ยังชื่อ OpenThai
Type: filesandordirs; Name: "{autopf}\OpenThaiOCR"
Type: files; Name: "{autoprograms}\OpenThai OCR.lnk"
Type: files; Name: "{autodesktop}\OpenThai OCR.lnk"
; ลบไฟล์ของเวอร์ชันเก่าก่อนลงใหม่ กันไฟล์ค้างปนกัน
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\OpenThaiOCR"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.png\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpg\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.jpeg\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tif\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\ArunlabOCR"; ValueType: string; ValueName: ""; ValueData: "อ่านด้วย Arunlab OCR"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\ArunlabOCR"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#AppExe}"; Tasks: contextmenu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.tiff\shell\ArunlabOCR\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: contextmenu

[Run]
Filename: "{app}\{#AppExe}"; Description: "เปิด Arunlab OCR"; Flags: nowait postinstall skipifsilent
