"""สร้างหน้าคู่มือ https://arthitf.github.io/arunlab/merge/ (docs/merge/index.html) จากคู่มือ merge/docs/MANUAL_TH.md
หน้าแรก docs/index.html (รวม 3 โปรแกรม) เป็นไฟล์เขียนเอง สคริปต์นี้ไม่แตะ

วิธีใช้:  pip install markdown  แล้ว  python tools/build_site.py
แก้คู่มือที่ MANUAL_TH.md ที่เดียว แล้วรันสคริปต์นี้ใหม่ หน้าเว็บจะตรงกับคู่มือเสมอ
ปุ่มดาวน์โหลดอ่านไฟล์จาก GitHub Release ล่าสุดที่ tag ขึ้นต้นด้วย merge-v (ถ้ายังไม่มี จะพาไปหน้า Releases)
"""
import html
import re
import shutil
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
MANUAL = ROOT / "merge" / "docs" / "MANUAL_TH.md"
IMG_SRC = ROOT / "merge" / "docs" / "images"
OUT = ROOT / "docs"
REPO = "arthitf/arunlab"

CSS = """
:root{--ink:#0b3b3a;--mute:#5b7472;--teal:#0f766e;--bg:#f6fbfa;--line:#d7e9e6;--soft:#e6f4f1}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 "Prompt","Leelawadee UI","Noto Sans Thai",Tahoma,sans-serif}
.wrap{max-width:900px;margin:0 auto;padding:24px 18px 56px}
img.cover{width:100%;height:auto;border-radius:14px;display:block}
h1{font-size:28px;line-height:1.35;margin:22px 0 4px}
.lead{color:var(--mute);margin:0 0 16px}
.card{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin:16px 0}
.btns{display:flex;flex-wrap:wrap;gap:8px}
.btns a{text-decoration:none;font-size:14px;padding:7px 14px;border-radius:999px;border:1px solid var(--line);color:var(--ink);background:#fff}
.btns a.main{background:var(--teal);border-color:var(--teal);color:#fff}
.btns a:hover{border-color:var(--teal)}
.ver{font-size:13px;color:var(--mute);font-weight:400;margin-left:6px}
.small{font-size:13.5px;color:var(--mute);margin:10px 0 0}
nav.toc{columns:2;column-gap:28px;font-size:14.5px}
@media(max-width:640px){nav.toc{columns:1}h1{font-size:23px}}
nav.toc a{display:block;color:var(--ink);text-decoration:none;padding:2px 0;break-inside:avoid}
nav.toc a b{color:var(--mute);font-weight:500;margin-right:6px}
nav.toc a:hover{color:var(--teal)}
section{background:#fff;border:1px solid var(--line);border-radius:14px;padding:6px 22px 14px;margin:16px 0}
h2{font-size:21px;margin:16px 0 8px}
h2 b{color:var(--teal);font-weight:600;margin-right:8px}
h3{font-size:17px;margin:18px 0 6px}
a{color:var(--teal)}
code{font:14px ui-monospace,Consolas,Menlo,monospace;background:var(--soft);padding:1px 5px;border-radius:4px}
pre{background:var(--ink);color:#e9f6f3;padding:12px 14px;border-radius:8px;overflow:auto;font-size:13.5px;line-height:1.55}
pre code{background:none;padding:0;color:inherit}
table{width:100%;border-collapse:collapse;font-size:14.5px;margin:8px 0;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}
th{background:var(--soft)}
section img{max-width:100%;height:auto;display:block;margin:12px 0;border:1px solid var(--line);border-radius:10px}
.more{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.more .card{margin:0}
.more h3{margin:0 0 2px}
.more p{margin:0 0 10px;color:var(--mute);font-size:14.5px}
.top{position:fixed;right:16px;bottom:16px;background:var(--teal);color:#fff;text-decoration:none;border-radius:999px;padding:6px 12px;font-size:14px;opacity:.9}
footer{margin-top:28px;font-size:13px;color:var(--mute);text-align:center}
"""

JS = """
const REL = "https://github.com/%s/releases";
const KINDS = [["_Setup_v[\\\\d.]+\\\\.exe$", "Windows ตัวติดตั้ง", true], ["_win\\\\.zip$", "Windows zip", false],
               ["_mac\\\\.dmg$", "Mac (ชิป M)", false], ["_linux_x64\\\\.tar\\\\.gz$", "Linux", false]];
const box = document.getElementById("dl");
fetch("https://api.github.com/repos/%s/releases?per_page=50").then(r => r.ok ? r.json() : []).then(list => {
  const r = list.find(x => !x.draft && !x.prerelease && x.tag_name.startsWith("merge-v"));
  if (!r) return;
  document.getElementById("ver").textContent = "รุ่น " + r.tag_name.slice(7);
  const h = KINDS.map(([pat, label, main]) => {
    const a = r.assets.find(x => new RegExp("^ArunlabMerge" + pat).test(x.name));
    return a ? `<a class="${main ? "main" : ""}" href="${a.browser_download_url}">${label} · ${(a.size / 1048576).toFixed(0)} MB</a>` : "";
  }).join("");
  if (h) box.innerHTML = h;
}).catch(() => {});
""" % (REPO, REPO)


def main():
    md = MANUAL.read_text(encoding="utf-8")
    title = re.search(r"^# (.+)$", md, re.M)[1]
    body = md.split("\n## ", 1)[1]
    conv = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists"])
    sections, toc = [], []
    for p in ("## " + body).split("\n## "):
        p = p if p.startswith("## ") else "## " + p
        head, _, rest = p.partition("\n")
        m = re.match(r"## (\d+)\.\s*(.+)", head)
        num, name = (int(m[1]), m[2].strip()) if m else (None, head[3:].strip())
        sid = f"s{num}" if num else re.sub(r"\W+", "-", name)
        inner = conv.reset().convert(rest).replace('src="images/', 'src="../img/').replace("<img ", '<img loading="lazy" ')
        h2 = f"<h2><b>{num}</b>{html.escape(name)}</h2>" if num else f"<h2>{html.escape(name)}</h2>"
        sections.append(f'<section id="{sid}">{h2}{inner}</section>')
        toc.append(f'<a href="#{sid}">{f"<b>{num}</b>" if num else ""}{html.escape(name)}</a>')

    page = f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Arunlab จับคู่ข้อมูล — จับคู่และรวมข้อมูล Excel / CSV ทำงานออฟไลน์</title>
<meta name="description" content="จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ ใช้แทน VLOOKUP ทำงานออฟไลน์ ข้อมูลไม่ออกจากเครื่อง ฟรี Windows / Mac / Linux">
<meta property="og:title" content="Arunlab จับคู่ข้อมูล — ใช้แทน VLOOKUP ทำงานออฟไลน์">
<meta property="og:description" content="จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ ข้อมูลไม่ออกจากเครื่อง">
<meta property="og:image" content="https://arthitf.github.io/arunlab/img/banner.png">
<meta property="og:url" content="https://arthitf.github.io/arunlab/merge/">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/png" href="../img/icon.png">
<link href="https://fonts.googleapis.com/css2?family=Prompt:wght@400;500;600&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<p class="small" style="margin:0 0 10px"><a href="../">← หน้าแรก Arunlab</a></p>
<img class="cover" src="../img/banner.png" alt="Arunlab จับคู่ข้อมูล">
<h1>Arunlab จับคู่ข้อมูล<span class="ver" id="ver"></span></h1>
<p class="lead">จับคู่และรวมข้อมูลจากไฟล์ Excel หรือ CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ ใช้แทน VLOOKUP · ฟรี ทำงานในเครื่อง ข้อมูลไม่ออกจากเครื่อง · Windows · Mac ชิป M · Linux</p>

<div class="card" id="download">
  <div class="btns" id="dl">
    <a class="main" href="https://apps.microsoft.com/detail/9NL2BDWVLC0W">Microsoft Store (Windows)</a>
    <a href="https://github.com/{REPO}/releases">ดาวน์โหลดไฟล์ทุกระบบ</a>
  </div>
  <p class="small">Windows ติดตั้งจาก Microsoft Store ได้เลย หรือโหลดตัวติดตั้งเอง (ถ้าขึ้น "Windows protected your PC" ให้กด More info แล้ว Run anyway) · Mac ครั้งแรกให้คลิกขวาที่โปรแกรมแล้วเลือก Open</p>
</div>

<div class="card"><nav class="toc">{"".join(toc)}</nav></div>

{"".join(sections)}

<h2 id="more">โปรแกรมอื่นจาก Arunlab</h2>
<div class="more">
  <div class="card"><h3>Arunlab OCR</h3><p>แปลง PDF และรูปสแกนเป็นข้อความภาษาไทย ส่งออก Word / Excel พร้อมเครื่องมือ PDF ทำงานออฟไลน์</p>
    <div class="btns"><a href="../">ดาวน์โหลด / รายละเอียด</a></div></div>
  <div class="card"><h3>Arunlab ถอดเสียง</h3><p>ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ เป็น Word / txt / srt / vtt ไม่ต้องต่อเน็ต</p>
    <div class="btns"><a href="../">ดาวน์โหลด / รายละเอียด</a></div></div>
</div>

<footer>พัฒนาโดย arthit.f (Arthit Fischer) · <a href="https://github.com/{REPO}">GitHub</a> · <a href="https://github.com/{REPO}/blob/main/merge/PRIVACY.md">นโยบายความเป็นส่วนตัว</a> · <a href="https://github.com/{REPO}/issues">แจ้งปัญหา</a><br>
โมเดล OCR / ตัดคำ / ถอดเสียง โดย iApp Technology ("OpenThai" เป็นเครื่องหมายการค้าของ iApp Technology)</footer>
</div>
<a class="top" href="#">↑ บนสุด</a>
<script>{JS}</script>
</body>
</html>
"""
    (OUT / "img").mkdir(parents=True, exist_ok=True)
    for f in IMG_SRC.glob("*.png"):
        shutil.copy2(f, OUT / "img" / f.name)
    shutil.copy2(ROOT / "merge" / "assets" / "app_icon.png", OUT / "img" / "icon.png")
    for old in ("banner.png", "icon.png"):          # ไฟล์ของหน้าแบบเดิม ย้ายไปไว้ใน img/
        (OUT / old).unlink(missing_ok=True)
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    (OUT / "merge").mkdir(exist_ok=True)
    (OUT / "merge" / "index.html").write_text(page, encoding="utf-8")
    print("docs/merge/index.html", len(page), "bytes,", len(sections), "sections")


if __name__ == "__main__":
    main()
