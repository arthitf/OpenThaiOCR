#!/bin/bash
# สร้างโปรแกรม Arunlab OCR สำหรับ Linux (x86_64)
# วิธีใช้: เปิด Terminal ในโฟลเดอร์นี้ แล้วพิมพ์   bash build_linux.sh
# ต้องมี Python 3.10+ ที่มี Tkinter (Ubuntu/Debian: sudo apt install python3-venv python3-tk)
set -euo pipefail
cd "$(dirname "$0")"

echo "=========================================================="
echo "  สร้างโปรแกรม Arunlab OCR สำหรับ Linux"
echo "=========================================================="

# ---- 1) หา Python ที่มี Tkinter
PY=""
for c in python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c "import tkinter" >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "[ผิดพลาด] ไม่พบ Python ที่มี Tkinter"
  echo "  Ubuntu/Debian: sudo apt install python3-venv python3-tk"
  echo "  Fedora:        sudo dnf install python3-tkinter"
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

# ---- 4) สร้างโปรแกรม
echo "[4/4] กำลังสร้างโปรแกรม..."
"$VPY" -m PyInstaller --noconfirm --clean --onedir --windowed \
  --name ArunlabOCR \
  --add-data "app_icon.png:assets" \
  --paths model \
  --hidden-import runtime.line_engine \
  --hidden-import runtime.thai_norm \
  --hidden-import runtime.dewarp \
  --hidden-import onnxruntime \
  --hidden-import thai_tables --hidden-import pdf_ops --hidden-import pdf_editor \
  --hidden-import thai_wordseg --hidden-import wordseg_latte --hidden-import wordseg_tab --hidden-import theme \
  --add-data "wordseg:wordseg" \
  --hidden-import PIL._tkinter_finder \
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

cp README_TH.txt dist/ArunlabOCR/ 2>/dev/null || true

# ---- ตัวติดตั้ง: ใส่เมนูโปรแกรม + คำสั่ง arunlab-ocr (ติดตั้งเฉพาะผู้ใช้ ไม่ต้อง sudo)
cat > dist/ArunlabOCR/install.sh <<'INSTALL'
#!/bin/bash
# ติดตั้ง Arunlab OCR ให้ผู้ใช้คนนี้ (ไม่ต้องใช้ sudo)
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.local/share/ArunlabOCR"
if [ "$SRC" != "$DEST" ]; then
  rm -rf "$DEST"; mkdir -p "$DEST"; cp -a "$SRC/." "$DEST/"
fi
chmod +x "$DEST/ArunlabOCR"
rm -rf "$HOME/.local/share/OpenThaiOCR" "$HOME/.local/bin/openthaiocr" "$HOME/.local/share/applications/openthaiocr.desktop"  # รุ่นเดิมที่ยังชื่อ OpenThai
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
ln -sf "$DEST/ArunlabOCR" "$HOME/.local/bin/arunlab-ocr"
cat > "$HOME/.local/share/applications/arunlab-ocr.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Arunlab OCR
Comment=อ่านข้อความภาษาไทยจากภาพและ PDF · แก้ไข PDF (by arthit.f)
Exec="$DEST/ArunlabOCR" %F
Icon=$DEST/_internal/assets/app_icon.png
Terminal=false
Categories=Office;Graphics;
MimeType=application/pdf;image/png;image/jpeg;image/tiff;
EOF
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
echo "ติดตั้งเสร็จแล้ว — หา 'Arunlab OCR' ในเมนูโปรแกรม หรือพิมพ์ arunlab-ocr ใน Terminal"
command -v xclip >/dev/null 2>&1 || command -v wl-paste >/dev/null 2>&1 || \
  echo "หมายเหตุ: ถ้าจะใช้ 'วางภาพหน้าจอ' ให้ติดตั้ง xclip (sudo apt install xclip) หรือ wl-clipboard"
fc-list :lang=th 2>/dev/null | grep -q . || \
  echo "หมายเหตุ: ไม่พบฟอนต์ไทยในเครื่อง แนะนำ sudo apt install fonts-thai-tlwg"
INSTALL

# ---- ลดขนาด: OpenVINO ใช้แค่ CPU -> ตัดไดรเวอร์ NPU/GPU และตัวแปลงโมเดล TensorFlow/PyTorch/Paddle/JAX/GGUF (~175 MB)
OVD="dist/ArunlabOCR/_internal/openvino"
rm -f "$OVD"/libs/libopenvino_intel_npu_* "$OVD"/libs/libopenvino_intel_gpu_plugin* "$OVD"/libs/cache.json \
      "$OVD"/libs/libopenvino_tensorflow_frontend* "$OVD"/libs/libopenvino_tensorflow_lite_frontend* \
      "$OVD"/libs/libopenvino_pytorch_frontend* "$OVD"/libs/libopenvino_paddle_frontend* \
      "$OVD"/libs/libopenvino_jax_frontend* "$OVD"/libs/libopenvino_gguf_frontend*
rm -rf "$OVD"/frontend/pytorch "$OVD"/frontend/tensorflow "$OVD"/frontend/paddle "$OVD"/frontend/jax
find dist/ArunlabOCR \( -name 'libopenvino_intel_npu_*' -o -name 'libopenvino_intel_gpu_plugin*' \
     -o -name 'libopenvino_*tensorflow*frontend*' -o -name 'libopenvino_pytorch_frontend*' \
     -o -name 'libopenvino_paddle_frontend*' -o -name 'libopenvino_jax_frontend*' -o -name 'libopenvino_gguf_frontend*' \) \
     -print -delete
rm -rf dist/ArunlabOCR/_internal/pymupdf/layout  # โมเดลวิเคราะห์หน้ากระดาษของ PyMuPDF ที่โปรแกรมไม่ใช้
rm -f dist/ArunlabOCR/_internal/cv2/opencv_videoio_ffmpeg* 2>/dev/null || true

cat > dist/ArunlabOCR/uninstall.sh <<'UNINSTALL'
#!/bin/bash
rm -rf "$HOME/.local/share/ArunlabOCR" "$HOME/.local/bin/arunlab-ocr" "$HOME/.local/share/applications/arunlab-ocr.desktop"
echo "ลบ Arunlab OCR แล้ว"
UNINSTALL
chmod +x dist/ArunlabOCR/install.sh dist/ArunlabOCR/uninstall.sh

rm -f dist/ArunlabOCR_linux_x64.tar.gz
tar -C dist -czf dist/ArunlabOCR_linux_x64.tar.gz ArunlabOCR

echo
echo "ขนาดโปรแกรม: $(du -sh dist/ArunlabOCR | cut -f1)   tar.gz: $(du -sh dist/ArunlabOCR_linux_x64.tar.gz | cut -f1)"
echo "=========================================================="
echo "  เสร็จแล้ว!  ไฟล์แจก: dist/ArunlabOCR_linux_x64.tar.gz"
echo "  ผู้ใช้: แตกไฟล์ แล้วรัน  bash ArunlabOCR/install.sh"
echo "=========================================================="
