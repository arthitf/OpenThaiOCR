# -*- coding: utf-8 -*-
"""สร้างโปรแกรม Arunlab จับคู่ข้อมูล (Windows / Mac / Linux) ด้วย PyInstaller
python build.py   (รันในโฟลเดอร์ merge หลังติดตั้ง requirements.txt)
เวอร์ชันอ่านจาก arunlab_merge/__init__.py ที่เดียว แล้วส่งต่อให้ version_info / Inno Setup / Mac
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
NAME = "ArunlabMerge"
SEP = ";" if os.name == "nt" else ":"
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"', (HERE / "arunlab_merge/__init__.py").read_text("utf-8"))[1]
V4 = tuple(int(x) for x in (VERSION.split(".") + ["0"] * 4)[:4])
print("version", VERSION)

# 1) ข้อมูลเวอร์ชันของ exe (Windows)
(HERE / "version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={V4}, prodvers={V4}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
        StringStruct('CompanyName', 'arthit.f'),
        StringStruct('FileDescription', 'Arunlab Merge - match and merge Excel/CSV files (offline)'),
        StringStruct('FileVersion', '{VERSION}'),
        StringStruct('InternalName', '{NAME}'),
        StringStruct('LegalCopyright', 'Developed by arthit.f'),
        StringStruct('OriginalFilename', '{NAME}.exe'),
        StringStruct('ProductName', 'Arunlab Merge'),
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
        "--hidden-import", "fastexcel", "--collect-submodules", "rapidfuzz",
        "--hidden-import", "cryptography.hazmat.primitives.ciphers.aead"]
for m in excludes:
    args += ["--exclude-module", m]
if icon:
    args += ["--icon", icon]
if platform.system() == "Darwin":
    args += ["--osx-bundle-identifier", "com.arthitf.arunlabmerge"]
if platform.system() == "Linux":
    args += ["--strip"]   # ตัด debug symbol ให้ไฟล์เล็กลง (Mac ไม่ตัด เพราะลายเซ็นไลบรารีจะเสีย)
if platform.system() == "Windows":
    args += ["--version-file", "version_info.txt"]
args += ["app.py"]
print(" ".join(args))
subprocess.check_call(args)

dist = HERE / "dist"

# 3) ตัดส่วนของ Qt ที่โปรแกรมไม่ได้ใช้ออก ให้ไฟล์แจกเล็กลง (ทดสอบซ้ำด้วย self-test ใน CI ทุกระบบ)
PRUNE = [
    # ไฟล์แปลภาษาของ Qt (ข้อความในโปรแกรมเป็นภาษาไทยอยู่แล้ว)
    "PySide6/Qt/translations", "PySide6/translations",
    # OpenGL ซอฟต์แวร์ / Direct3D compiler (Windows) — หน้าจอแบบ Widgets ไม่ใช้
    "opengl32sw.dll", "d3dcompiler_47.dll",
    # โมดูล Qt ที่ไม่ได้ใช้: เครือข่าย, OpenGL, SVG, PDF, QML/Quick, Wayland, EGLFS
    "Qt6Network", "Qt6OpenGL", "Qt6Svg", "Qt6Pdf", "Qt6Qml", "Qt6Quick", "Qt6VirtualKeyboard",
    "libQt6Network", "libQt6OpenGL", "libQt6Svg", "libQt6Pdf", "libQt6Qml", "libQt6Quick",
    "libQt6WaylandClient", "libQt6WlShellIntegration", "libQt6EglFs",
    "QtNetwork.framework", "QtOpenGL.framework", "QtSvg.framework", "QtPdf.framework",
    "QtQml.framework", "QtQuick.framework",
    # plugin ที่ไม่ใช้
    "plugins/iconengines", "plugins/generic", "plugins/networkinformation", "plugins/tls",
    "plugins/egldeviceintegrations", "plugins/wayland-decoration-client", "plugins/wayland-graphics-integration-client",
    "plugins/wayland-shell-integration", "plugins/xcbglintegrations", "plugins/platformthemes",
    "platforms/libqeglfs", "platforms/libqlinuxfb", "platforms/libqvnc", "platforms/libqwayland",
    "platforms/libqvkkhrdisplay", "platforms/libqminimalegl",
    # ไลบรารี GTK ที่ติดมากับ platformtheme ของ Linux
    "libgtk-3.so", "libgdk-3.so",
]
KEEP_IMAGEFORMATS = ("qico", "qjpeg")   # .ico ของหน้าต่าง Windows


def prune(root: Path) -> int:
    removed = 0
    for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if not path.exists():
            continue
        rel = path.relative_to(root).as_posix()
        hit = any(rel.endswith(pat) or ("/" + pat) in ("/" + rel) or path.name.startswith(pat) for pat in PRUNE)
        if not hit and "/imageformats/" in "/" + rel and path.is_file():
            hit = not any(k in path.name for k in KEEP_IMAGEFORMATS)
        if hit:
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else path.stat().st_size
            removed += size
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    return removed


app_root = dist / (f"{NAME}.app" if platform.system() == "Darwin" else NAME)
print(f"pruned {prune(app_root) / 1e6:.1f} MB")
if platform.system() == "Darwin":   # แก้ไฟล์ใน .app แล้วต้องเซ็นใหม่ (ad-hoc) ไม่งั้นลายเซ็นเสีย
    subprocess.check_call(["codesign", "--force", "--deep", "--sign", "-", str(app_root)])

# 4) ห่อเป็นไฟล์แจก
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
        d.update(CFBundleShortVersionString=VERSION, CFBundleVersion=VERSION, CFBundleDisplayName="Arunlab Merge",
                 NSHighResolutionCapable=True)
        plist.write_bytes(plistlib.dumps(d))
    stage = dist / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    shutil.copytree(dist / f"{NAME}.app", stage / f"{NAME}.app", symlinks=True)
    os.symlink("/Applications", stage / "Applications")
    subprocess.check_call(["hdiutil", "create", "-volname", "Arunlab Merge", "-srcfolder", str(stage),
                           "-ov", "-format", "UDZO", str(dist / f"{NAME}_mac.dmg")])
else:
    root = dist / NAME
    (root / "install.sh").write_text(r'''#!/bin/bash
# ติดตั้ง Arunlab จับคู่ข้อมูล ให้ผู้ใช้คนนี้ (~/.local) และเพิ่มในเมนูโปรแกรม
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/ArunlabMerge"
rm -rf "$HOME/.local/share/OpenThaiMerge" "$HOME/.local/bin/openthai-merge" "$HOME/.local/share/applications/openthai-merge.desktop"  # รุ่นเดิมที่ยังชื่อ OpenThai
mkdir -p "$DEST" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp -a "$HERE/." "$DEST/"
ln -sf "$DEST/ArunlabMerge" "$HOME/.local/bin/arunlab-merge"
cat > "$HOME/.local/share/applications/arunlab-merge.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Arunlab จับคู่ข้อมูล
Comment=จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ (ออฟไลน์)
Exec="$DEST/ArunlabMerge" %F
Icon=$DEST/_internal/assets/app_icon.png
Terminal=false
Categories=Office;Spreadsheet;
MimeType=application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;text/csv;
DESK
echo "ติดตั้งแล้ว: เปิดจากเมนูโปรแกรม หรือพิมพ์ arunlab-merge"
''', encoding="utf-8")
    os.chmod(root / "install.sh", 0o755)
    subprocess.check_call(["tar", "-czf", str(dist / f"{NAME}_linux_x64.tar.gz"), "-C", str(dist), NAME])
print("done")
