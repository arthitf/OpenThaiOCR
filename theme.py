# -*- coding: utf-8 -*-
"""ธีมหน้าตาโปรแกรม (สว่าง / มืด / ตามระบบ) สำหรับ ttk + tk ทั้งโปรแกรม
ใช้สีชุดเดียวกับโปรแกรม Arunlab ถอดเสียง
- เรียก prepare(root) ก่อนสร้าง widget (ตั้งฟอนต์/ค่าเริ่มต้นของ tk widget)
- เรียก apply(root, mode) ได้ทุกเมื่อเพื่อสลับธีม (ปรับ widget ที่สร้างไปแล้วให้ด้วย)
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PALETTES = {
    "light": dict(BG="#F4F6F8", CARD="#FFFFFF", CARD2="#EEF2F4", BORDER="#DDE3E7", TEXT="#14212B",
                  MUTED="#5B6B73", ACCENT="#0F766E", ACCENT_HOVER="#115E59", ON_ACCENT="#FFFFFF",
                  SEL="#CCEFEA", LOW="#FFF3B0", LOW_FG="#14212B", HEAD="#8A97A0", CANVAS="#8A8F98",
                  OK="#15803D", ERR="#B91C1C"),
    "dark": dict(BG="#0F1417", CARD="#182024", CARD2="#1F2A2F", BORDER="#2A363C", TEXT="#E6EEF1",
                 MUTED="#93A4AC", ACCENT="#2DD4BF", ACCENT_HOVER="#14B8A6", ON_ACCENT="#04211E",
                 SEL="#134E4A", LOW="#5C4A12", LOW_FG="#FFF3C4", HEAD="#7D8C94", CANVAS="#2B3438",
                 OK="#4ADE80", ERR="#F87171"),
}
# สีตัวหนังสือจาง ๆ ที่โค้ดเดิมใส่ไว้ตรง ๆ -> แปลงเป็นสีของธีม
_MUTED_FG = {"#555", "#555555", "#777", "#777777", "#999", "#999999", "#888", "#888888", "#335", "#666"}
_FONT_CANDIDATES = ("Leelawadee UI", "Leelawadee", "Thonburi", "Sukhumvit Set", "Noto Sans Thai UI",
                    "Noto Sans Thai", "IBM Plex Sans Thai", "Sarabun", "Tahoma", "Loma", "Garuda", "Waree")
_CFG = Path.home() / ".arunlab-ocr.json"
_OLD_CFG = Path.home() / ".openthaiocr.json"   # ชื่อเดิมก่อนเปลี่ยนเป็น Arunlab — ย้ายค่าที่ตั้งไว้มาให้ครั้งแรก
if not _CFG.exists() and _OLD_CFG.exists():
    try:
        _CFG.write_text(_OLD_CFG.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

P = dict(PALETTES["light"])
FAMILY = "Tahoma"
_muted_labels: list = []
_mode = "system"


def load_pref() -> str:
    try:
        return json.loads(_CFG.read_text(encoding="utf-8")).get("theme", "system")
    except Exception:  # noqa: BLE001
        return "system"


def save_pref(mode: str):
    try:
        d = json.loads(_CFG.read_text(encoding="utf-8")) if _CFG.exists() else {}
        d["theme"] = mode
        _CFG.write_text(json.dumps(d), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def system_is_dark() -> bool:
    try:
        if sys.platform == "win32":
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        if sys.platform == "darwin":
            r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True,
                               timeout=2)
            return "dark" in r.stdout.lower()
        r = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                           capture_output=True, text=True, timeout=2)
        return "dark" in r.stdout.lower()
    except Exception:  # noqa: BLE001
        return False


def enable_hidpi():
    """Windows: บอกระบบว่าโปรแกรมวาดหน้าจอตามความละเอียดจริงเอง (DPI aware)
    ไม่อย่างนั้นจอที่ตั้ง Scale 125%/150% Windows จะขยายภาพหน้าต่างทั้งบาน ตัวหนังสือจะเบลอ
    ต้องเรียกก่อนสร้างหน้าต่าง Tk"""
    if sys.platform != "win32":
        return
    import ctypes
    for fn in (lambda: ctypes.windll.shcore.SetProcessDpiAwareness(2),   # per-monitor (Windows 8.1+)
               lambda: ctypes.windll.shcore.SetProcessDpiAwareness(1),
               lambda: ctypes.windll.user32.SetProcessDPIAware()):     # Windows Vista/7
        try:
            fn()
            return
        except Exception:  # noqa: BLE001
            continue


def ui_scale(root) -> float:
    """อัตราขยายหน้าจอ (1.0 = 100%, 1.5 = 150%) ใช้ปรับขนาดที่กำหนดเป็นพิกเซล เช่น ขนาดหน้าต่าง ไอคอน"""
    if sys.platform != "win32":
        return 1.0
    try:
        return max(1.0, min(3.0, root.winfo_fpixels("1i") / 96.0))
    except Exception:  # noqa: BLE001
        return 1.0


def ui_family(root) -> str:
    import tkinter.font as tkfont
    fams = set(tkfont.families(root))
    return next((f for f in _FONT_CANDIDATES if f in fams), "TkDefaultFont")


def fonts():
    return {"ui": (FAMILY, 10), "bold": (FAMILY, 10, "bold"), "text": (FAMILY, 11),
            "title": (FAMILY, 16, "bold"), "sub": (FAMILY, 9), "big": (FAMILY, 11, "bold")}


def prepare(root):
    """ตั้งฟอนต์และดัก ttk.Label ที่ใช้สีเทาแบบตายตัว (ให้เปลี่ยนตามธีมได้) — เรียกก่อนสร้าง widget"""
    global FAMILY
    from tkinter import ttk
    import tkinter.font as tkfont
    FAMILY = ui_family(root)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FAMILY, size=10)
        except Exception:  # noqa: BLE001
            pass
    if getattr(ttk.Label, "_themed", False):
        return
    orig = ttk.Label.__init__

    def init(self, master=None, **kw):
        fg = kw.get("foreground")
        muted = isinstance(fg, str) and fg.lower() in _MUTED_FG
        if muted:
            kw["foreground"] = P["MUTED"]
        orig(self, master, **kw)
        if muted:
            _muted_labels.append(self)
    ttk.Label.__init__ = init
    ttk.Label._themed = True


def mode() -> str:
    return _mode


def apply(root, mode: str = "system"):
    global _mode
    _mode = mode
    dark = system_is_dark() if mode == "system" else mode == "dark"
    P.clear()
    P.update(PALETTES["dark" if dark else "light"])
    _style(root)
    _options(root)
    _walk(root)
    root.configure(background=P["BG"])
    try:
        root.event_generate("<<ThemeChanged>>", when="tail")
    except Exception:  # noqa: BLE001
        pass


def _style(root):
    from tkinter import ttk
    st = ttk.Style(root)
    st.theme_use("clam")
    F = fonts()
    c = P
    st.configure(".", background=c["CARD"], foreground=c["TEXT"], font=F["ui"], bordercolor=c["BORDER"],
                 lightcolor=c["CARD"], darkcolor=c["CARD"], troughcolor=c["CARD2"], focuscolor=c["ACCENT"],
                 selectbackground=c["ACCENT"], selectforeground=c["ON_ACCENT"], fieldbackground=c["CARD2"],
                 insertcolor=c["TEXT"], arrowcolor=c["TEXT"])
    st.map(".", foreground=[("disabled", c["MUTED"])])
    # พื้นหลังหน้าต่าง / หัวโปรแกรม
    st.configure("App.TFrame", background=c["BG"])
    st.configure("Head.TFrame", background=c["CARD"])
    st.configure("Head.TLabel", background=c["CARD"], foreground=c["TEXT"], font=F["title"])
    st.configure("HeadSub.TLabel", background=c["CARD"], foreground=c["MUTED"], font=F["sub"])
    st.configure("Foot.TFrame", background=c["BG"])
    st.configure("Foot.TLabel", background=c["BG"], foreground=c["MUTED"], font=F["sub"])
    st.configure("TFrame", background=c["CARD"])
    st.configure("TLabel", background=c["CARD"], foreground=c["TEXT"])
    # การ์ด (LabelFrame)
    st.configure("TLabelframe", background=c["CARD"], bordercolor=c["BORDER"], lightcolor=c["CARD"],
                 darkcolor=c["CARD"], relief="solid", borderwidth=1, padding=(10, 4, 10, 6))
    st.configure("TLabelframe.Label", background=c["CARD"], foreground=c["ACCENT"], font=F["bold"])
    # แท็บ
    st.configure("TNotebook", background=c["BG"], borderwidth=0, tabmargins=(14, 4, 14, 0),
                 lightcolor=c["BG"], darkcolor=c["BG"], bordercolor=c["BG"])
    st.configure("TNotebook.Tab", background=c["BG"], foreground=c["MUTED"], padding=(18, 6), borderwidth=0,
                 font=F["bold"], lightcolor=c["BG"], darkcolor=c["BG"], bordercolor=c["BG"])
    st.map("TNotebook.Tab", background=[("selected", c["CARD"]), ("active", c["CARD2"])],
           foreground=[("selected", c["ACCENT"]), ("active", c["TEXT"])],
           lightcolor=[("selected", c["CARD"])], bordercolor=[("selected", c["CARD"])])
    try:
        st.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nswe", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
                ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    except Exception:  # noqa: BLE001
        pass
    # ปุ่ม
    st.configure("TButton", background=c["CARD2"], foreground=c["TEXT"], bordercolor=c["BORDER"],
                 lightcolor=c["CARD2"], darkcolor=c["CARD2"], padding=(12, 5), relief="flat", focusthickness=0)
    st.map("TButton", background=[("disabled", c["CARD2"]), ("pressed", c["BORDER"]), ("active", c["BORDER"])],
           lightcolor=[("active", c["BORDER"])], darkcolor=[("active", c["BORDER"])],
           foreground=[("disabled", c["MUTED"])])
    st.configure("Accent.TButton", background=c["ACCENT"], foreground=c["ON_ACCENT"], bordercolor=c["ACCENT"],
                 lightcolor=c["ACCENT"], darkcolor=c["ACCENT"], font=F["big"], padding=(20, 8))
    st.map("Accent.TButton",
           background=[("disabled", c["BORDER"]), ("pressed", c["ACCENT_HOVER"]), ("active", c["ACCENT_HOVER"])],
           lightcolor=[("active", c["ACCENT_HOVER"]), ("disabled", c["BORDER"])],
           darkcolor=[("active", c["ACCENT_HOVER"]), ("disabled", c["BORDER"])],
           bordercolor=[("disabled", c["BORDER"])],
           foreground=[("disabled", c["MUTED"])])
    st.configure("Seg.Toolbutton", background=c["CARD2"], foreground=c["MUTED"], padding=(10, 4),
                 bordercolor=c["CARD2"], lightcolor=c["CARD2"], darkcolor=c["CARD2"], font=F["sub"])
    st.map("Seg.Toolbutton", background=[("selected", c["SEL"]), ("active", c["BORDER"])],
           foreground=[("selected", c["TEXT"])], lightcolor=[("selected", c["SEL"])],
           darkcolor=[("selected", c["SEL"])], bordercolor=[("selected", c["SEL"])])
    # ติ๊ก / ตัวเลือก
    for w in ("TCheckbutton", "TRadiobutton"):
        st.configure(w, background=c["CARD"], foreground=c["TEXT"], indicatorbackground=c["CARD2"],
                     indicatorforeground=c["ON_ACCENT"], upperbordercolor=c["BORDER"],
                     lowerbordercolor=c["BORDER"], indicatormargin=(0, 0, 6, 0), padding=(0, 1))
        st.map(w, background=[("active", c["CARD"])],
               indicatorbackground=[("selected", c["ACCENT"]), ("disabled", c["CARD2"]), ("active", c["BORDER"])],
               upperbordercolor=[("selected", c["ACCENT"])], lowerbordercolor=[("selected", c["ACCENT"])])
    # ช่องกรอก
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(w, fieldbackground=c["CARD2"], foreground=c["TEXT"], bordercolor=c["BORDER"],
                     lightcolor=c["CARD2"], darkcolor=c["CARD2"], arrowcolor=c["TEXT"], background=c["CARD2"],
                     padding=4, insertcolor=c["TEXT"])
        st.map(w, fieldbackground=[("readonly", c["CARD2"]), ("disabled", c["CARD"])],
               bordercolor=[("focus", c["ACCENT"])], lightcolor=[("focus", c["ACCENT"])],
               foreground=[("disabled", c["MUTED"])], background=[("readonly", c["CARD2"])])
    # แถบความคืบหน้า / สกรอลล์ / ตัวแบ่ง
    st.configure("Horizontal.TProgressbar", troughcolor=c["CARD2"], background=c["ACCENT"], bordercolor=c["CARD2"],
                 lightcolor=c["ACCENT"], darkcolor=c["ACCENT"], thickness=8)
    for w in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
        st.configure(w, background=c["CARD2"], troughcolor=c["CARD"], bordercolor=c["CARD"], arrowcolor=c["MUTED"],
                     lightcolor=c["CARD2"], darkcolor=c["CARD2"], gripcount=0, arrowsize=12)
        st.map(w, background=[("active", c["BORDER"])])
    st.configure("TPanedwindow", background=c["CARD"])
    st.configure("Sash", sashthickness=6, gripcount=0, background=c["CARD2"], bordercolor=c["CARD"],
                 lightcolor=c["CARD2"], darkcolor=c["CARD2"])
    st.configure("TSeparator", background=c["BORDER"])
    st.configure("Treeview", background=c["CARD2"], fieldbackground=c["CARD2"], foreground=c["TEXT"],
                 bordercolor=c["BORDER"])
    st.map("Treeview", background=[("selected", c["ACCENT"])], foreground=[("selected", c["ON_ACCENT"])])


def _options(root):
    c = P
    o = root.option_add
    for cls in ("Text", "Listbox"):
        o(f"*{cls}.background", c["CARD2"])
        o(f"*{cls}.foreground", c["TEXT"])
        o(f"*{cls}.selectBackground", c["ACCENT"])
        o(f"*{cls}.selectForeground", c["ON_ACCENT"])
        o(f"*{cls}.relief", "flat")
        o(f"*{cls}.borderWidth", 0)
        o(f"*{cls}.highlightThickness", 1)
        o(f"*{cls}.highlightBackground", c["BORDER"])
        o(f"*{cls}.highlightColor", c["ACCENT"])
    o("*Text.insertBackground", c["TEXT"])
    o("*Toplevel.background", c["CARD"])
    o("*Label.background", c["CARD"])
    o("*Label.foreground", c["TEXT"])
    o("*TCombobox*Listbox.background", c["CARD2"])
    o("*TCombobox*Listbox.foreground", c["TEXT"])
    o("*TCombobox*Listbox.selectBackground", c["ACCENT"])
    o("*TCombobox*Listbox.selectForeground", c["ON_ACCENT"])
    o("*Menu.background", c["CARD"])
    o("*Menu.foreground", c["TEXT"])
    o("*Menu.activeBackground", c["ACCENT"])
    o("*Menu.activeForeground", c["ON_ACCENT"])


def _walk(w):
    import tkinter as tk
    c = P
    for ch in w.winfo_children():
        try:
            cls = ch.winfo_class()
            if cls in ("Text", "Listbox"):
                ch.configure(background=c["CARD2"], foreground=c["TEXT"], selectbackground=c["ACCENT"],
                             selectforeground=c["ON_ACCENT"], relief="flat", borderwidth=0, highlightthickness=1,
                             highlightbackground=c["BORDER"], highlightcolor=c["ACCENT"])
                if cls == "Text":
                    ch.configure(insertbackground=c["TEXT"])
                    for tag, opts in (("low", {"background": c["LOW"], "foreground": c["LOW_FG"]}),
                                      ("pagehead", {"foreground": c["HEAD"]})):
                        if tag in ch.tag_names():
                            ch.tag_configure(tag, **opts)
            elif cls == "Canvas":
                if getattr(ch, "_page_canvas", False):
                    ch.configure(background=c["CANVAS"])
                else:
                    ch.configure(background=c["CARD"])
            elif cls == "Toplevel":
                ch.configure(background=c["CARD"])
            elif cls == "Label" and isinstance(ch, tk.Label):
                if not getattr(ch, "_keep_colors", False):
                    ch.configure(background=c["CARD"])
        except Exception:  # noqa: BLE001
            pass
        _walk(ch)
    for lab in list(_muted_labels):
        try:
            lab.configure(foreground=c["MUTED"])
        except Exception:  # noqa: BLE001
            _muted_labels.remove(lab)


def header(root, title: str, subtitle: str, icon_path: Path | None, on_mode=None):
    """แถบหัวโปรแกรม: ไอคอน ชื่อ คำอธิบาย และปุ่มสลับธีม"""
    import tkinter as tk
    from tkinter import ttk
    head = ttk.Frame(root, style="Head.TFrame", padding=(16, 8))
    head.columnconfigure(1, weight=1)
    try:
        if icon_path and icon_path.exists():
            from PIL import Image, ImageTk
            n = int(round(40 * ui_scale(root)))
            im = Image.open(icon_path).convert("RGBA").resize((n, n), Image.LANCZOS)
            head._icon = ImageTk.PhotoImage(im)
            ttk.Label(head, image=head._icon, style="Head.TLabel").grid(row=0, column=0, rowspan=2, padx=(0, 12))
    except Exception:  # noqa: BLE001
        pass
    ttk.Label(head, text=title, style="Head.TLabel", font=fonts()["title"]).grid(row=0, column=1, sticky="sw")
    ttk.Label(head, text=subtitle, style="HeadSub.TLabel", font=fonts()["sub"]).grid(row=1, column=1, sticky="nw")
    seg = ttk.Frame(head, style="Head.TFrame")
    seg.grid(row=0, column=2, rowspan=2, sticky="e")
    v = tk.StringVar(value=_mode)

    def pick():
        apply(root, v.get())
        save_pref(v.get())
        if on_mode:
            on_mode(v.get())
    for val, lab in (("light", "สว่าง"), ("dark", "มืด"), ("system", "ตามระบบ")):
        ttk.Radiobutton(seg, text=lab, value=val, variable=v, style="Seg.Toolbutton",
                        command=pick).pack(side="left", padx=1)
    head._mode_var = v
    return head
