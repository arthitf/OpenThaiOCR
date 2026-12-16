"""สร้างหน้าเว็บ docs/index.html (GitHub Pages) จากคู่มือ merge/docs/MANUAL_TH.md

วิธีใช้:  pip install markdown  แล้ว  python tools/build_site.py
แก้คู่มือที่ MANUAL_TH.md ที่เดียว แล้วรันสคริปต์นี้ใหม่ หน้าเว็บจะตรงกับคู่มือเสมอ
ลิงก์ดาวน์โหลดในหน้าเว็บอ่านจาก GitHub Releases ล่าสุดของแต่ละโปรแกรม (tag merge-v / ocr-v / transcribe-v)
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

APPS = [  # (คีย์, ชื่อ, คำอธิบาย, tag prefix, ชื่อไฟล์ขึ้นต้น)
    ("merge", "Arunlab จับคู่ข้อมูล", "จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ ใช้แทน VLOOKUP",
     "merge-v", "ArunlabMerge"),
    ("ocr", "Arunlab OCR", "แปลง PDF และรูปสแกนเป็นข้อความภาษาไทย ส่งออก Word / Excel พร้อมเครื่องมือ PDF",
     "ocr-v", "ArunlabOCR"),
    ("transcribe", "Arunlab ถอดเสียง", "ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ เป็น Word / txt / srt / vtt",
     "transcribe-v", "ArunlabTranscribe"),
]
TARGETS = [  # (ชนิด, ชื่อระบบ, ชื่อไฟล์ (regex ต่อท้ายชื่อโปรแกรม), ป้าย)
    ("_Setup_v….exe", "Windows · ตัวติดตั้ง", r"_Setup_v[\d.]+\.exe$", "แนะนำ"),
    ("_win.zip", "Windows · แบบ zip", r"_win\.zip$", "ไม่ต้องติดตั้ง"),
    ("_mac.dmg", "macOS (ชิป M1 ขึ้นไป)", r"_mac\.dmg$", ""),
    ("_linux_x64.tar.gz", "Linux x64", r"_linux_x64\.tar\.gz$", ""),
]

CSS = """
:root{--paper:#e9f6f3;--panel:#fcfffe;--ink:#0b3b3a;--mute:#4f6f6c;--line:#0b3b3a;--red:#d9472b;--green:#16a34a;
--amber:#f59e0b;--blue:#0f766e;--sky:#d5efe9;
--mono:ui-monospace,"Cascadia Mono",Consolas,Menlo,"DejaVu Sans Mono",monospace;
--thai:"Prompt","Leelawadee UI","Thonburi","Noto Sans Thai","Sarabun",Tahoma,sans-serif}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.75 var(--thai);
  background-image:radial-gradient(rgba(11,59,58,.07) 1px,transparent 1px);background-size:14px 14px}
a{color:var(--blue)}
.wrap{max-width:1060px;margin:0 auto;padding:22px 16px 60px;display:grid;grid-template-columns:230px 1fr;gap:22px}
@media(max-width:820px){.wrap{grid-template-columns:1fr}nav.toc{position:static!important}.hero h1{font-size:23px}}
.win{background:var(--panel);border:2px solid var(--line);box-shadow:5px 5px 0 var(--line);border-radius:6px}
.titlebar{display:flex;align-items:center;gap:10px;padding:7px 10px;border-bottom:2px solid var(--line);
  background:repeating-linear-gradient(0deg,var(--blue) 0 3px,#0c625b 3px 4px);border-radius:4px 4px 0 0}
.dots{display:flex;gap:6px}.dots i{width:12px;height:12px;border:2px solid #fff;border-radius:3px;display:block}
.dots i:nth-child(1){background:var(--red)}.dots i:nth-child(2){background:var(--amber)}.dots i:nth-child(3){background:var(--green)}
.tt{font:700 13px var(--mono);letter-spacing:.06em;background:var(--blue);color:#fff;padding:0 8px;margin:0 auto}
header.hero{grid-column:1/-1}
.hero .in{padding:0 0 22px}
.hero img.cover{display:block;width:100%;height:auto;border-bottom:2px solid var(--line)}
.hero .txt{padding:20px 26px 0}
.hero h1{margin:0;font-size:30px;line-height:1.3}
.hero h1 span{font:700 14px var(--mono);display:block;color:var(--amber);letter-spacing:.12em;margin-bottom:6px}
.hero p{margin:10px 0 0;color:var(--mute)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.by{display:inline-block;font:700 13px var(--mono);border:2px solid var(--line);border-radius:999px;padding:2px 12px;background:var(--blue);color:#fff;text-decoration:none}
.by.alt{background:#fff;color:var(--ink)}
nav.toc{position:sticky;top:16px;align-self:start}
nav.toc .in{padding:10px 0;max-height:calc(100vh - 80px);overflow:auto}
nav.toc a{display:block;padding:5px 14px;color:var(--ink);text-decoration:none;font-size:14px;line-height:1.5}
nav.toc a:hover{background:var(--sky)}
nav.toc a b{font:700 11px var(--mono);color:var(--mute);margin-right:6px}
main{display:flex;flex-direction:column;gap:22px;min-width:0}
section .in{padding:18px 22px}
h2{margin:0 0 10px;font-size:21px}
h2 b{font:700 13px var(--mono);color:var(--mute);margin-right:8px}
h3{font-size:16px;margin:18px 0 6px}
.app{margin:4px 0 18px}.app h3{margin:6px 0 2px;font-size:18px}.app p{margin:0 0 6px;color:var(--mute);font-size:14px}
.ver{font:700 12px var(--mono);color:var(--mute);margin-left:6px}
.dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin-top:6px}
.dl a{display:block;text-decoration:none;color:var(--ink);border:2px solid var(--line);border-radius:6px;padding:12px 14px;background:#fff;box-shadow:3px 3px 0 var(--line);transition:transform .05s}
.dl a:active{transform:translate(3px,3px);box-shadow:none}
.dl a:hover{background:#e2f5f0}
.dl .os{font-weight:700;font-size:16px}.dl .f{font:12px var(--mono);color:var(--mute);word-break:break-all}
.dl .go{display:inline-block;margin-top:8px;font:700 13px var(--mono);background:var(--blue);color:#fff;padding:3px 10px;border-radius:4px;border:2px solid var(--line)}
.tag{display:inline-block;font:700 11px var(--mono);background:var(--amber);color:var(--ink);border:1.5px solid var(--line);border-radius:4px;padding:0 6px;margin-left:6px;vertical-align:2px}
code,kbd{font:14px var(--mono);background:var(--sky);padding:1px 5px;border-radius:3px}
pre{font:13.5px/1.55 var(--mono);background:var(--ink);color:#e9f6f3;padding:12px 14px;border-radius:5px;overflow:auto;margin:8px 0}
pre code{background:none;padding:0;color:inherit}
table{width:100%;border-collapse:collapse;font-size:14px;margin:8px 0;display:block;overflow-x:auto}
th,td{border:1.5px solid var(--line);padding:6px 9px;text-align:left;vertical-align:top}
th{background:var(--sky);font-weight:700}
img{max-width:100%;height:auto}
section img{display:block;margin:12px 0;border:2px solid var(--line);border-radius:6px;box-shadow:3px 3px 0 var(--line)}
.note{border:2px solid var(--line);border-left-width:8px;border-left-color:var(--blue);border-radius:4px;padding:8px 12px;margin:10px 0;background:#fff}
footer{grid-column:1/-1;text-align:center;font:13px var(--mono);color:var(--mute)}
footer b{color:var(--ink)}
"""

JS = """
const REPO = "%s";
const base = "https://github.com/" + REPO;
document.querySelectorAll("a[data-app]").forEach(a => a.href = base + "/releases");
fetch("https://api.github.com/repos/" + REPO + "/releases?per_page=50")
  .then(r => r.ok ? r.json() : [])
  .then(list => {
    const latest = {};
    for (const r of list) {
      if (r.draft || r.prerelease) continue;
      const pre = (r.tag_name.match(/^([a-z]+-v)/) || [])[1];
      if (pre && !latest[pre]) latest[pre] = r;            // รายการเรียงจากใหม่ไปเก่าอยู่แล้ว
    }
    document.querySelectorAll("a[data-app]").forEach(a => {
      const r = latest[a.dataset.pre]; if (!r) return;
      const re = new RegExp("^" + a.dataset.app + a.dataset.pat);
      const asset = r.assets.find(x => re.test(x.name));
      if (asset) { a.href = asset.browser_download_url; a.querySelector(".f").textContent = asset.name +
        " · " + (asset.size / 1048576).toFixed(0) + " MB"; }
      const v = document.getElementById("ver-" + a.dataset.pre); if (v) v.textContent = "รุ่น " + r.tag_name.slice(a.dataset.pre.length);
    });
  }).catch(() => {});
""" % REPO


def win(title, inner, sid="", cls=""):
    return (f'<section{f" id={chr(34)}{sid}{chr(34)}" if sid else ""} class="win {cls}"><div class="titlebar"><div class="dots">'
            f'<i></i><i></i><i></i></div><span class="tt">{html.escape(title)}</span></div><div class="in">{inner}</div></section>')


def main():
    md = MANUAL.read_text(encoding="utf-8")
    # ตัดหัวเรื่อง ภาพปก และบรรทัดวันที่ (แสดงใน hero แทน)
    title = re.search(r"^# (.+)$", md, re.M)[1]
    body = md.split("\n## ", 1)[1]
    parts = ["## " + p for p in ("\n## " + body).split("\n## ") if p.strip()]
    conv = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists"])
    sections, toc = [], ['<a href="#download"><b>00</b>ดาวน์โหลด</a>']
    for p in parts:
        head, rest = p.split("\n", 1)
        m = re.match(r"## (\d+)\.\s*(.+)", head)
        num, name = (m[1], m[2]) if m else ("", head[3:])
        sid = f"s{num}" if num else re.sub(r"\W+", "-", name)
        inner_html = conv.reset().convert(rest).replace('src="images/', 'src="img/')
        inner_html = inner_html.replace("<img ", '<img loading="lazy" ')
        h2 = f"<h2><b>{int(num):02d}</b>{html.escape(name)}</h2>" if num else f"<h2>{html.escape(name)}</h2>"
        sections.append(win(f"{int(num):02d} · {name}" if num else name, h2 + inner_html, sid))
        toc.append(f'<a href="#{sid}"><b>{int(num):02d}</b>{html.escape(name)}</a>' if num else "")

    apps = []
    for key, name, desc, pre, stem in APPS:
        cards = "".join(
            f'<a data-app="{stem}" data-pre="{pre}" data-pat="{html.escape(pat)}">'
            f'<div class="os">{os_}{f"<span class=tag>{tag}</span>" if tag else ""}</div>'
            f'<div class="f">{stem}{label}</div>'
            f'<span class="go">ดาวน์โหลด ↓</span></a>'
            for label, os_, pat, tag in TARGETS)
        apps.append(f'<div class="app" id="app-{key}"><h3>{html.escape(name)}<span class="ver" id="ver-{pre}"></span></h3>'
                    f'<p>{html.escape(desc)}</p><div class="dl">{cards}</div></div>')
    dl = win("00 · ดาวน์โหลด", '<h2><b>00</b>ดาวน์โหลด</h2>'
             '<p>เลือกไฟล์ตามระบบของเครื่อง ทุกโปรแกรมฟรี ทำงานออฟไลน์ ข้อมูลไม่ออกจากเครื่อง '
             f'· รุ่นเก่าทั้งหมดอยู่ที่ <a href="https://github.com/{REPO}/releases">Releases</a></p>'
             + "".join(apps)
             + '<div class="note">Windows อาจขึ้นหน้าจอสีน้ำเงิน "Windows protected your PC" เพราะโปรแกรมยังไม่ได้ลงลายเซ็นดิจิทัล '
             'ให้กด More info แล้ว Run anyway · Mac ให้คลิกขวาที่โปรแกรมแล้วเลือก Open ในครั้งแรก</div>',
             "download")

    hero = (f'<header class="hero win"><div class="titlebar"><div class="dots"><i></i><i></i><i></i></div>'
            f'<span class="tt">ARUNLAB</span></div><div class="in">'
            f'<img class="cover" src="img/banner.png" alt="Arunlab จับคู่ข้อมูล">'
            f'<div class="txt"><h1><span>ARUNLAB · ชุดโปรแกรมภาษาไทย</span>{html.escape(title)}</h1>'
            '<p>ชุดโปรแกรมเดสก์ท็อปสำหรับงานเอกสารและข้อมูล ทำงานในเครื่อง ไม่ต้องต่อเน็ต ใช้ได้ทั้ง Windows, Mac ชิป M และ Linux</p>'
            f'<div class="chips"><a class="by" href="#download">ดาวน์โหลด ↓</a>'
            f'<a class="by alt" href="https://github.com/{REPO}">GitHub</a>'
            f'<a class="by alt" href="https://github.com/{REPO}/releases">Releases</a></div></div></div></header>')

    page = f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Arunlab — จับคู่ข้อมูล · OCR · ถอดเสียง ภาษาไทย ทำงานออฟไลน์</title>
<meta name="description" content="ชุดโปรแกรมภาษาไทย ทำงานออฟไลน์: จับคู่และรวมข้อมูล Excel/CSV, OCR เอกสารไทย, ถอดเสียงภาษาไทย ดาวน์โหลดฟรีสำหรับ Windows, Mac และ Linux">
<meta property="og:title" content="Arunlab — ชุดโปรแกรมภาษาไทย ทำงานออฟไลน์">
<meta property="og:description" content="จับคู่และรวมข้อมูล Excel/CSV · OCR เอกสารไทย · ถอดเสียงภาษาไทย ข้อมูลไม่ออกจากเครื่อง">
<meta property="og:image" content="https://arthitf.github.io/arunlab/img/banner.png">
<meta property="og:url" content="https://arthitf.github.io/arunlab/">
<meta property="og:type" content="website">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/png" href="img/icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Prompt:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
{hero}
<nav class="toc win"><div class="titlebar"><div class="dots"><i></i><i></i><i></i></div><span class="tt">สารบัญ</span></div>
<div class="in">{"".join(toc)}</div></nav>
<main>
{dl}
{"".join(sections)}
</main>
<footer>Arunlab · พัฒนาโดย <b>arthit.f</b> (Arthit Fischer) · <a href="https://github.com/{REPO}/blob/main/merge/PRIVACY.md">นโยบายความเป็นส่วนตัว</a>
 · <a href="https://github.com/{REPO}/issues">แจ้งปัญหา</a><br>โมเดล OCR / ตัดคำ / ถอดเสียง โดย iApp Technology ("OpenThai" เป็นเครื่องหมายการค้าของ iApp Technology)</footer>
</div>
<script>{JS}</script>
</body>
</html>
"""
    OUT.mkdir(exist_ok=True)
    (OUT / "img").mkdir(exist_ok=True)
    for f in IMG_SRC.glob("*.png"):
        shutil.copy2(f, OUT / "img" / f.name)
    shutil.copy2(ROOT / "merge" / "assets" / "app_icon.png", OUT / "img" / "icon.png")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    (OUT / "index.html").write_text(page, encoding="utf-8")
    print("docs/index.html", len(page), "bytes,", len(sections), "sections")


if __name__ == "__main__":
    main()
