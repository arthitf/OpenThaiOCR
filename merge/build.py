# -*- coding: utf-8 -*-
"""สร้างโปรแกรม OpenThai จับคู่ข้อมูล (Windows / Mac / Linux) ด้วย PyInstaller
python build.py   (รันในโฟลเดอร์ merge หลังติดตั้ง requirements.txt)
เวอร์ชันอ่านจาก openthai_merge/__init__.py ที่เดียว แล้วส่งต่อให้ version_info / Inno Setup / Mac
"""
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
NAME = "OpenThaiMerge"
SEP = ";" if os.name == "nt" else ":"
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (HERE / "openthai_merge/__init__.py").read_text("utf-8"))[1]
V4 = tuple(int(x) for x in (VERSION.split(".") + ["0"] * 4)[:4])
print("version", VERSION)

# 1) ข้อมูลเวอร์ชันของ exe (Windows)
(HERE / "version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={V4}, prodvers={V4}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
        StringStruct('CompanyName', 'arthit.f'),
        StringStruct('FileDescription', 'OpenThai Merge - match and merge Excel/CSV files (offline)'),
        StringStruct('FileVersion', '{VERSION}'),
        StringStruct('InternalName', '{NAME}'),
        StringStruct('LegalCopyright', 'Developed by arthit.f'),
        StringStruct('OriginalFilename', '{NAME}.exe'),
        StringStruct('ProductName', 'OpenThai Merge'),
        StringStruct('ProductVersion', '{VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")

# 2) PyInstaller — ตัด Qt/โมดูลที่ไม่ใช้ออกให้ไฟล์เล็ก
excludes = ["tkinter", "numpy", "pandas", "pyarrow", "matplotlib", "scipy", "openpyxl", "IPython", "pytest",
            "_polars_runtime_compat", "_polars_runtime_64",   # ใช้ runtime ปกติของ Polars (CPU ปี 2013 ขึ้นไป)
            "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtSql",
            "PySide6.QtTest", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDBus",
            "PySide6.QtSvg", "PySide6.QtSvgWidgets", "PySide6.QtPrintSupport", "PySide6.QtConcurrent",
            "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtUiTools", "PySide6.QtXml"]
icon = {"Windows": "assets/app_icon.ico", "Darwin": "assets/app_icon.icns"}.get(platform.system())
args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", NAME, "--add-data", f"assets{SEP}assets", "--add-data", f"README_TH.txt{SEP}.",
        "--collect-submodules", "_polars_runtime_32", "--collect-binaries", "_polars_runtime_32",
        "--hidden-import", "fastexcel"]
for m in excludes:
    args += ["--exclude-module", m]
if icon:
    args += ["--icon", icon]
if platform.system() == "Darwin":
    args += ["--osx-bundle-identifier", "com.arthitf.openthaimerge"]
if platform.system() == "Linux":
    args += ["--strip"]   # ตัด debug symbol ให้ไฟล์เล็กลง (Mac ไม่ตัด เพราะลายเซ็นไลบรารีจะเสีย)
if platform.system() == "Windows":
    args += ["--version-file", "version_info.txt"]
args += ["app.py"]
print(" ".join(args))
subprocess.check_call(args)

dist = HERE / "dist"
# 3) ห่อเป็นไฟล์แจก
if platform.system() == "Windows":
    shutil.make_archive(str(dist / f"{NAME}_win"), "zip", dist, NAME)
    iscc = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"
    if iscc.exists():
        subprocess.check_call([str(iscc), f"/DAppVersion={VERSION}", "setup.iss"])
elif platform.system() == "Darwin":
    plist = dist / f"{NAME}.app" / "Contents" / "Info.plist"
    if plist.exists():
        import plistlib
        d = plistlib.loads(plist.read_bytes())
        d.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, CFBundleDisplayName="OpenThai Merge",
                 NSHighResolutionCapable=True)
        plist.write_bytes(plistlib.dumps(d))
    stage = dist / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    shutil.copytree(dist / f"{NAME}.app", stage / f"{NAME}.app", symlinks=True)
    os.symlink("/Applications", stage / "Applications")
    subprocess.check_call(["hdiutil", "create", "-volname", "OpenThai Merge", "-srcfolder", str(stage),
                           "-ov", "-format", "UDZO", str(dist / f"{NAME}_mac.dmg")])
else:
    root = dist / NAME
    (root / "install.sh").write_text(r'''#!/bin/bash
# ติดตั้ง OpenThai จับคู่ข้อมูล ให้ผู้ใช้คนนี้ (~/.local) และเพิ่มในเมนูโปรแกรม
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/OpenThaiMerge"
mkdir -p "$DEST" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp -a "$HERE/." "$DEST/"
ln -sf "$DEST/OpenThaiMerge" "$HOME/.local/bin/openthai-merge"
cat > "$HOME/.local/share/applications/openthai-merge.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=OpenThai จับคู่ข้อมูล
Comment=จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ (ออฟไลน์)
Exec="$DEST/OpenThaiMerge" %F
Icon=$DEST/_internal/assets/app_icon.png
Terminal=false
Categories=Office;Spreadsheet;
MimeType=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;text/csv;
DESK
echo "ติดตั้งแล้ว: เปิดจากเมนูโปรแกรม หรือพิมพ์ openthai-merge"
''', encoding="utf-8")
    os.chmod(root / "install.sh", 0o755)
    subprocess.check_call(["tar", "-czf", str(dist / f"{NAME}_linux_x64.tar.gz"), "-C", str(dist), NAME])
print("done")
