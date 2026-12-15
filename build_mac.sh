#!/bin/bash
# สร้างโปรแกรม OpenThai OCR สำหรับ Mac ชิป M (Apple Silicon)
# วิธีใช้: เปิด Terminal ในโฟลเดอร์นี้ แล้วพิมพ์   bash build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"

echo "=========================================================="
echo "  สร้างโปรแกรม OpenThai OCR (.app) สำหรับ Mac ชิป M"
echo "=========================================================="

# ---- 1) หา Python ที่มี Tkinter (แนะนำ Python 3.12 จาก python.org)
PY=""
for c in python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import tkinter" >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "[ผิดพลาด] ไม่พบ Python ที่มี Tkinter"
  echo "  ติดตั้ง Python 3.12 จาก https://www.python.org/downloads/macos/"
  echo "  (ถ้าใช้ Homebrew: brew install python-tk@3.12)"
  exit 1
fi
echo "[1/4] ใช้ $($PY --version) ($(uname -m))"

# ---- 2) virtual environment
[ -x .venv/bin/python ] || "$PY" -m venv .venv
VPY=.venv/bin/python
echo "[2/4] ติดตั้งไลบรารี..."
"$VPY" -m pip install --upgrade pip --quiet
"$VPY" -m pip install -r requirements.txt --quiet

# ---- 3) โมเดล
echo "[3/4] โหลดโมเดล iapp/OpenThai2.2-OCR-Text v2.2.1..."
if [ ! -f model/rec2.onnx ]; then
  "$VPY" -c "from huggingface_hub import snapshot_download as s; s('iapp/OpenThai2.2-OCR-Text-20261127', revision='v2.2.1', local_dir='model', allow_patterns=['*.onnx','*.yml','config.json','rec_dict.txt','runtime/*','NOTICE','README.md','SHA256SUMS']); from huggingface_hub import hf_hub_download as h; h('PaddlePaddle/UVDoc_onnx', 'inference.onnx', local_dir='model/dewarp')"
fi
[ -f model/runtime/line_engine.py ] || { echo "[ผิดพลาด] โหลดโมเดลไม่ครบ ลบโฟลเดอร์ model แล้วรันใหม่"; exit 1; }

# ---- 4) สร้าง .app
echo "[4/4] กำลังสร้าง .app..."
# Mac: OpenVINO 2026.x มี dylib (libtbb/libhwloc) ที่ install_name_tool/codesign แก้ไม่ได้ ทำให้ PyInstaller พัง
# รุ่น 2025.4.1 แพ็กได้ปกติ จึงล็อกรุ่นนี้เฉพาะ Mac
"$VPY" -m pip install "openvino==2025.4.1" --quiet
# libtbbbind (จัดสรรเธรดตาม NUMA ใช้ hwloc) แพ็กไม่ผ่านเช่นกัน TBB ทำงานได้ปกติเมื่อไม่มีไฟล์นี้ -> ลบออก
OVLIBS=$("$VPY" -c "import openvino, pathlib; print(pathlib.Path(openvino.__file__).parent / 'libs')")
for f in "$OVLIBS"/*.dylib "$OVLIBS"/*.so; do otool -L "$f" | grep -E "tbbmalloc|tbbbind|hwloc" | sed "s|^|  $(basename "$f") -> |" || true; done
# libtbbmalloc แพ็กไม่ผ่านเช่นกัน TBB จะใช้ malloc ของระบบแทนเมื่อไม่มีไฟล์นี้
rm -f "$OVLIBS"/libtbbbind*.dylib "$OVLIBS"/libhwloc*.dylib "$OVLIBS"/libtbbmalloc.2.dylib "$OVLIBS"/libtbbmalloc_proxy*.dylib
# ลดขนาด: ใช้แค่ CPU -> ตัดไดรเวอร์ GPU/NPU และตัวแปลงโมเดล TensorFlow/PyTorch/Paddle/JAX/GGUF
rm -f "$OVLIBS"/libopenvino_intel_npu_* "$OVLIBS"/libopenvino_intel_gpu_plugin* "$OVLIBS"/cache.json \
      "$OVLIBS"/libopenvino_tensorflow_frontend* "$OVLIBS"/libopenvino_tensorflow_lite_frontend* \
      "$OVLIBS"/libopenvino_pytorch_frontend* "$OVLIBS"/libopenvino_paddle_frontend* \
      "$OVLIBS"/libopenvino_jax_frontend* "$OVLIBS"/libopenvino_gguf_frontend*
rm -rf "$OVLIBS"/../frontend/pytorch "$OVLIBS"/../frontend/tensorflow "$OVLIBS"/../frontend/paddle "$OVLIBS"/../frontend/jax
# โมเดลวิเคราะห์หน้ากระดาษของ PyMuPDF (pymupdf/layout ~50 MB) โปรแกรมไม่ใช้
rm -rf "$("$VPY" -c "import pymupdf, pathlib; print(pathlib.Path(pymupdf.__file__).parent / 'layout')")"
"$VPY" -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name OpenThaiOCR \
  --osx-bundle-identifier com.arthitf.openthaiocr \
  --icon app_icon.icns \
  --add-data "app_icon.png:assets" \
  --paths model \
  --hidden-import runtime.line_engine \
  --hidden-import runtime.thai_norm \
  --hidden-import runtime.dewarp \
  --hidden-import onnxruntime \
  --hidden-import thai_tables --hidden-import pdf_ops --hidden-import pdf_editor \
  --hidden-import thai_wordseg --hidden-import wordseg_latte --hidden-import wordseg_tab --hidden-import theme \
  --add-data "wordseg:wordseg" \
  --collect-data docx \
  --collect-all tkinterdnd2 \
  --collect-data rapidocr --collect-submodules rapidocr \
  --exclude-module paddle --exclude-module tensorrt --exclude-module MNN \
  --collect-all openvino --exclude-module torch --exclude-module matplotlib \
  --exclude-module pandas --exclude-module scipy --exclude-module IPython \
  --exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide6 \
  --add-data "model/det.onnx:model" \
  --add-data "model/det.yml:model" \
  --add-data "model/rec.onnx:model" \
  --add-data "model/rec_dict.txt:model" \
  --add-data "model/config.json:model" \
  --add-data "model/NOTICE:model" \
  --add-data "model/rec2.onnx:model" \
  --add-data "model/judge9.onnx:model" \
  --add-data "model/README.md:model" \
  --add-data "model/dewarp/dewarp_mask.onnx:model/dewarp" \
  --add-data "model/dewarp/inference.onnx:model/dewarp" \
  app.py

# zip สำหรับแจก (ใช้ ditto เพื่อให้ .app ไม่เสีย)
rm -f dist/OpenThaiOCR_mac.zip
ditto -c -k --keepParent dist/OpenThaiOCR.app dist/OpenThaiOCR_mac.zip
cp README_TH.txt dist/ 2>/dev/null || true

# ตัวติดตั้งแบบ .dmg (เปิดแล้วลาก OpenThai OCR ไปใส่ Applications)
rm -rf dist/dmg dist/OpenThaiOCR_mac.dmg
mkdir -p dist/dmg
ditto dist/OpenThaiOCR.app "dist/dmg/OpenThai OCR.app"
ln -s /Applications dist/dmg/Applications
hdiutil create -volname "OpenThai OCR" -srcfolder dist/dmg -ov -format UDZO dist/OpenThaiOCR_mac.dmg >/dev/null
rm -rf dist/dmg

echo
echo "ขนาด .app: $(du -sh dist/OpenThaiOCR.app | cut -f1)   zip: $(du -sh dist/OpenThaiOCR_mac.zip | cut -f1)   dmg: $(du -sh dist/OpenThaiOCR_mac.dmg | cut -f1)"
echo "=========================================================="
echo "  เสร็จแล้ว!  โปรแกรม: dist/OpenThaiOCR.app"
echo "  ตัวติดตั้งสำหรับแจก: dist/OpenThaiOCR_mac.dmg"
echo "=========================================================="
[ -n "${CI:-}" ] || open dist
