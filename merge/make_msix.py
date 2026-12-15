"""ทำแพ็กเกจ MSIX สำหรับส่ง Microsoft Store (รันบน Windows หลัง build.py)

ไฟล์ที่ได้: dist/OpenThaiMerge_<รุ่น>.0_x64.msix (ยังไม่ลงลายเซ็น — Store จะลงลายเซ็นให้หลังผ่านการตรวจ)
ค่า Identity ต้องตรงกับหน้า Product identity ใน Partner Center ทุกตัวอักษร
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
SRC = DIST / "OpenThaiMerge"
STAGE = DIST / "msix_stage"

# จาก Partner Center › OpenThai Merge › Product management › Product identity
IDENTITY_NAME = "arthit.f.OpenThaiMerge"
PUBLISHER = "CN=CA435B1F-1987-4413-8F57-38C5118F8BB5"
PUBLISHER_DISPLAY = "arthit.f"
DISPLAY_NAME = "OpenThai Merge"          # ต้องตรงกับชื่อที่จองไว้
DESCRIPTION = "จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ทำงานออฟไลน์ ข้อมูลไม่ออกจากเครื่อง"

ASSETS = {  # ชื่อไฟล์: (กว้าง, สูง)
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square44x44Logo.targetsize-256_altform-unplated.png": (256, 256),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
}


def version() -> str:
    txt = (HERE / "openthai_merge" / "__init__.py").read_text(encoding="utf-8")
    v = re.search(r'__version__\s*=\s*"([\d.]+)"', txt)[1]
    parts = (v.split(".") + ["0", "0", "0"])[:3]
    return ".".join(parts) + ".0"   # Store ต้องการเลขตัวที่ 4 = 0


def manifest(ver: str) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
         xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
         xmlns:uap3="http://schemas.microsoft.com/appx/manifest/uap/windows10/3"
         xmlns:desktop="http://schemas.microsoft.com/appx/manifest/desktop/windows10"
         xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
         IgnorableNamespaces="uap uap3 desktop rescap">
  <Identity Name="{IDENTITY_NAME}" Publisher="{PUBLISHER}" Version="{ver}" ProcessorArchitecture="x64" />
  <Properties>
    <DisplayName>{DISPLAY_NAME}</DisplayName>
    <PublisherDisplayName>{PUBLISHER_DISPLAY}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.17763.0" MaxVersionTested="10.0.26100.0" />
  </Dependencies>
  <Resources>
    <Resource Language="th-TH" />
    <Resource Language="en-US" />
  </Resources>
  <Applications>
    <Application Id="OpenThaiMerge" Executable="OpenThaiMerge.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="{DISPLAY_NAME}" Description="{DESCRIPTION}" BackgroundColor="transparent"
                          Square150x150Logo="Assets\\Square150x150Logo.png" Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile Wide310x150Logo="Assets\\Wide310x150Logo.png" />
      </uap:VisualElements>
      <Extensions>
        <uap3:Extension Category="windows.appExecutionAlias" Executable="OpenThaiMerge.exe"
                        EntryPoint="Windows.FullTrustApplication">
          <uap3:AppExecutionAlias>
            <desktop:ExecutionAlias Alias="openthaimerge.exe" />
          </uap3:AppExecutionAlias>
        </uap3:Extension>
      </Extensions>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def make_assets(dest: Path) -> None:
    """สร้างไอคอนทุกขนาดจาก assets/app_icon.png (ใช้ Qt ที่มีอยู่แล้ว ไม่ต้องลงไลบรารีเพิ่ม)"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter

    app = QGuiApplication.instance() or QGuiApplication(["x", "-platform", "offscreen"])
    src = QImage(str(HERE / "assets" / "app_icon.png"))
    if src.isNull():
        raise SystemExit("อ่าน assets/app_icon.png ไม่ได้")
    dest.mkdir(parents=True, exist_ok=True)
    for name, (w, h) in ASSETS.items():
        side = min(w, h) if w == h else int(h * 0.8)
        icon = src.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        canvas = QImage(w, h, QImage.Format_ARGB32)
        canvas.fill(Qt.transparent)
        p = QPainter(canvas)
        p.drawImage((w - icon.width()) // 2, (h - icon.height()) // 2, icon)
        p.end()
        if not canvas.save(str(dest / name)):
            raise SystemExit(f"บันทึก {name} ไม่ได้")
    del app


def sdk_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    base = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    cands = sorted(base.glob(f"10.*/x64/{name}"), key=lambda p: [int(x) for x in p.parent.parent.name.split(".")])
    if not cands:
        raise SystemExit(f"ไม่พบ {name} (ต้องมี Windows 10/11 SDK)")
    return str(cands[-1])


def main() -> int:
    if not (SRC / "OpenThaiMerge.exe").exists():
        raise SystemExit("ยังไม่มี dist/OpenThaiMerge/OpenThaiMerge.exe — รัน build.py ก่อน")
    ver = version()
    if STAGE.exists():
        shutil.rmtree(STAGE)
    shutil.copytree(SRC, STAGE)
    make_assets(STAGE / "Assets")
    (STAGE / "AppxManifest.xml").write_text(manifest(ver), encoding="utf-8")

    makepri, makeappx = sdk_tool("makepri.exe"), sdk_tool("makeappx.exe")
    cfg = DIST / "priconfig.xml"
    subprocess.run([makepri, "createconfig", "/cf", str(cfg), "/dq", "th-TH_en-US", "/pv", "10.0.0", "/o"], check=True)
    subprocess.run([makepri, "new", "/pr", str(STAGE), "/cf", str(cfg), "/mn", str(STAGE / "AppxManifest.xml"),
                    "/of", str(STAGE / "resources.pri"), "/o"], check=True)
    out = DIST / f"OpenThaiMerge_{ver}_x64.msix"
    subprocess.run([makeappx, "pack", "/d", str(STAGE), "/p", str(out), "/o"], check=True)
    print(f"MSIX: {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
