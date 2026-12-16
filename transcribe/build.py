# -*- coding: utf-8 -*-
"""สร้างโปรแกรม Arunlab ถอดเสียง (Windows / Mac / Linux) ด้วย PyInstaller
python build.py   (รันในโฟลเดอร์ transcribe หลังติดตั้ง requirements.txt)
"""
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
REPO = "iapp/OpenThai2.1-ASR-Edge-20261205"
REV = "783ff111a86527de0997a4ab9293a4b5fec84096"   # ล็อกรุ่นโมเดล
NAME = "ArunlabTranscribe"
SEP = ";" if os.name == "nt" else ":"

# 1) โมเดล (TDT: encoder + decoder_joint) + สัญญาอนุญาต
mdir = HERE / "model"
need = ["onnx/encoder.onnx", "onnx/decoder_joint.onnx", "onnx/tokenizer.model", "onnx/frontend.npz",
        "onnx/meta.json", "onnx/edge_onnx.py", "LICENSE", "NOTICE", "README.md"]
if not (mdir / "encoder.onnx").exists():
    from huggingface_hub import hf_hub_download
    mdir.mkdir(exist_ok=True)
    for f in need:
        p = hf_hub_download(REPO, f, revision=REV)
        shutil.copy(p, mdir / Path(f).name)
print("model files:", sorted(x.name for x in mdir.iterdir()))

# 2) PyInstaller
icon = {"Windows": "assets/app_icon.ico", "Darwin": "assets/app_icon.icns"}.get(platform.system())
args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--onedir",
        "--name", NAME,
        "--add-data", f"model{SEP}model", "--add-data", f"assets{SEP}assets", "--add-data", f"README_TH.txt{SEP}.",
        "--paths", "model", "--hidden-import", "edge_onnx", "--hidden-import", "asr_core",
        "--collect-data", "customtkinter", "--collect-all", "tkinterdnd2",
        "--collect-submodules", "av", "--hidden-import", "sentencepiece",
        "--exclude-module", "torch", "--exclude-module", "matplotlib", "--exclude-module", "scipy",
        "--exclude-module", "pandas", "--exclude-module", "librosa", "--exclude-module", "soundfile"]
if icon:
    args += ["--icon", icon]
if platform.system() == "Darwin":
    args += ["--osx-bundle-identifier", "com.arthitf.arunlabtranscribe"]
if platform.system() == "Windows" and Path("version_info.txt").exists():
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
        subprocess.check_call([str(iscc), "setup.iss"])
elif platform.system() == "Darwin":
    stage = dist / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    shutil.copytree(dist / f"{NAME}.app", stage / f"{NAME}.app", symlinks=True)
    os.symlink("/Applications", stage / "Applications")
    subprocess.check_call(["hdiutil", "create", "-volname", "Arunlab Transcribe", "-srcfolder", str(stage),
                           "-ov", "-format", "UDZO", str(dist / f"{NAME}_mac.dmg")])
else:
    root = dist / NAME
    (root / "install.sh").write_text(r'''#!/bin/bash
# ติดตั้ง Arunlab ถอดเสียง ให้ผู้ใช้คนนี้ (~/.local) และเพิ่มในเมนูโปรแกรม
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/ArunlabTranscribe"
rm -rf "$HOME/.local/share/OpenThaiTranscribe" "$HOME/.local/bin/openthai-transcribe" "$HOME/.local/share/applications/openthai-transcribe.desktop"  # รุ่นเดิมที่ยังชื่อ OpenThai
mkdir -p "$DEST" "$HOME/.local/bin" "$HOME/.local/share/applications"
cp -a "$HERE/." "$DEST/"
ln -sf "$DEST/ArunlabTranscribe" "$HOME/.local/bin/arunlab-transcribe"
cat > "$HOME/.local/share/applications/arunlab-transcribe.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Arunlab ถอดเสียง
Comment=ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ
Exec="$DEST/ArunlabTranscribe" %F
Icon=$DEST/_internal/assets/app_icon.png
Terminal=false
Categories=AudioVideo;Office;
DESK
echo "ติดตั้งแล้ว: เปิดจากเมนูโปรแกรม หรือพิมพ์ arunlab-transcribe"
''', encoding="utf-8")
    os.chmod(root / "install.sh", 0o755)
    subprocess.check_call(["tar", "-czf", str(dist / f"{NAME}_linux_x64.tar.gz"), "-C", str(dist), NAME])
print("done")
