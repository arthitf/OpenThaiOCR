# -*- coding: utf-8 -*-
"""
Arunlab OCR - โปรแกรมแปลง PDF/รูปสแกน เป็นข้อความภาษาไทย (ออฟไลน์)
ใช้โมเดล iapp/OpenThai2.0-OCR-Text (Apache-2.0)
- ลากไฟล์มาวางในหน้าต่าง หรือบนไอคอนโปรแกรม
- กด Ctrl+V (Mac: Cmd+V) เพื่อวางภาพหน้าจอแล้วอ่านทันที
"""
import multiprocessing
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    import ocr_core

    APP = "Arunlab OCR"
    VERSION = "1.9.1"
    AUTHOR = "arthit.f"
    IS_MAC = sys.platform == "darwin"
    IS_LINUX = sys.platform.startswith("linux")
    MOD = "Command" if IS_MAC else "Control"
    MOD_TXT = "Cmd" if IS_MAC else "Ctrl"
    LOW_CONF = 0.90

    import theme
    theme.enable_hidpi()   # ต้องก่อนสร้างหน้าต่าง: จอ Scale 125%/150% ตัวหนังสือจะคมเหมือนโปรแกรมอื่น

    # ลากไฟล์มาวาง (ถ้ามีไลบรารี tkinterdnd2)
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
        root = TkinterDnD.Tk()
        HAS_DND = True
    except Exception:  # noqa: BLE001
        root = tk.Tk()
        HAS_DND = False

    theme.prepare(root)
    UI_FONT = theme.fonts()["ui"]
    TEXT_FONT = theme.fonts()["text"]
    theme.apply(root, theme.load_pref())
    root.title(f"{APP} — แปลงเอกสารสแกนเป็นข้อความ (ออฟไลน์)")
    _base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    try:  # ไอคอนหน้าต่าง/แถบงาน
        _ico = _base / "assets" / "app_icon.png"
        if _ico.exists():
            root._app_icon = tk.PhotoImage(file=str(_ico))
            root.iconphoto(True, root._app_icon)
        if sys.platform == "win32" and (_base / "assets" / "icon.ico").exists():
            root.iconbitmap(default=str(_base / "assets" / "icon.ico"))
    except Exception:  # noqa: BLE001
        pass
    _s = theme.ui_scale(root)
    _w = min(int(1180 * _s), root.winfo_screenwidth() - 40)
    _h = min(int(760 * _s), root.winfo_screenheight() - 80)
    root.geometry(f"{_w}x{_h}")
    root.minsize(min(int(960 * _s), _w), min(int(640 * _s), _h))

    files: list[Path] = []
    results: list[dict] = []          # [{"name", "path", "pages"}]
    msgq: queue.Queue = queue.Queue()
    state = {"running": False, "stop": False, "last_dirs": set(), "clip_busy": False}

    # ---------------- หัวโปรแกรม + footer
    _icon_png = next((p for p in (_base / "assets" / "app_icon.png", _base / "app_icon.png") if p.exists()), None)
    theme.header(root, APP, "แปลงเอกสารสแกนและรูปภาพเป็นข้อความภาษาไทย · Word · Excel · PDF ค้นหาได้ · "
                            "ทำงานในเครื่อง ไม่ต้องต่อเน็ต", _icon_png).pack(side="top", fill="x")
    footer = ttk.Frame(root, style="Foot.TFrame")
    footer.pack(side="bottom", fill="x", padx=16, pady=(0, 8))
    ttk.Label(footer, text=f"พัฒนาโดย {AUTHOR}", style="Foot.TLabel").pack(side="left")
    ttk.Label(footer, text=f"{APP} v{VERSION}  ·  โมเดล OCR และตัดคำ: iApp Technology, PaddleOCR/RapidOCR",
              style="Foot.TLabel").pack(side="right")

    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=12, pady=(6, 6))
    tab_run = ttk.Frame(nb)
    tab_txt = ttk.Frame(nb)
    nb.add(tab_run, text="  แปลงไฟล์  ")
    nb.add(tab_txt, text="  ข้อความ  ")
    tab_ws = ttk.Frame(nb)
    nb.add(tab_ws, text="  ตัดคำ  ")
    tab_edit = ttk.Frame(nb)
    nb.add(tab_edit, text="  แก้ไข / เครื่องมือ PDF  ")
    import pdf_editor
    _dnd = DND_FILES if HAS_DND else None
    editor = pdf_editor.EditorTab(tab_edit, ocr_core.ocr_image, HAS_DND, _dnd, MOD, MOD_TXT)

    def active_tab():
        cur = nb.select()
        return {str(tab_edit): "edit", str(tab_ws): "ws"}.get(cur, "ocr")

    def open_in_editor(path):
        if path:
            nb.select(tab_edit)
            editor.open_path(path)

    # ================================================================ แท็บ ตัดคำ
    import wordseg_tab
    wordseg_tab.WordSegTab(tab_ws, APP, TEXT_FONT, get_ocr_text=lambda: txt.get("1.0", "end-1c"),
                           has_dnd=HAS_DND, dnd_files=_dnd)

    # ================================================================ แท็บ 1: แปลงไฟล์
    hint = "ลากไฟล์มาวางที่นี่ได้" if HAS_DND else "เลือกได้หลายไฟล์พร้อมกัน"
    tab_run.columnconfigure(0, weight=1)
    tab_run.rowconfigure(0, weight=1)
    col_l = ttk.Frame(tab_run)
    col_l.grid(row=0, column=0, sticky="nsew", padx=(10, 6), pady=10)
    col_r = ttk.Frame(tab_run, width=470)
    col_r.grid(row=0, column=1, sticky="ns", padx=(6, 10), pady=10)
    f_in = ttk.LabelFrame(col_l, text=f" 1. เลือกไฟล์ (PDF, JPG, PNG, TIFF) — {hint} ")
    f_in.pack(fill="both", expand=True, pady=(0, 8))
    lst = tk.Listbox(f_in, height=6, selectmode="extended", activestyle="none", font=UI_FONT)
    sb = ttk.Scrollbar(f_in, orient="vertical", command=lst.yview)
    lst.configure(yscrollcommand=sb.set)
    lst.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
    sb.grid(row=0, column=1, sticky="ns", pady=8)
    btns = ttk.Frame(f_in)
    btns.grid(row=0, column=2, sticky="n", padx=8, pady=8)
    f_in.columnconfigure(0, weight=1)
    f_in.rowconfigure(0, weight=1)
    lst.bind("<Double-Button-1>", lambda e: lst.curselection() and open_in_editor(files[lst.curselection()[0]]))
    lbl_count = ttk.Label(f_in, text="ยังไม่ได้เลือกไฟล์ (ดับเบิลคลิกชื่อไฟล์เพื่อแก้ไข)", foreground="#555")
    lbl_count.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 6))

    def refresh_list():
        lst.delete(0, "end")
        for f in files:
            lst.insert("end", str(f))
        lbl_count.config(text=f"{len(files)} ไฟล์" if files else "ยังไม่ได้เลือกไฟล์")

    def add_paths(paths):
        new = ocr_core.collect_inputs(paths)
        have = {str(f).lower() for f in files}
        added = [f for f in new if str(f).lower() not in have]
        files.extend(added)
        refresh_list()
        return len(added)

    def pick_files():
        ps = filedialog.askopenfilenames(
            title="เลือกไฟล์ (เลือกได้หลายไฟล์)",
            filetypes=[("PDF และรูปภาพ", "*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp"),
                       ("ทุกไฟล์", "*.*")])
        if ps:
            add_paths(ps)

    def pick_folder():
        d = filedialog.askdirectory(title="เลือกโฟลเดอร์ (รวมโฟลเดอร์ย่อย)")
        if d:
            add_paths([d])

    def remove_sel():
        for i in reversed(lst.curselection()):
            files.pop(i)
        refresh_list()

    def clear_all():
        files.clear()
        refresh_list()

    def move_sel(step):
        sel = list(lst.curselection())
        if not sel:
            return
        if step < 0 and sel[0] == 0 or step > 0 and sel[-1] == len(files) - 1:
            return
        for i in (sel if step < 0 else reversed(sel)):
            files[i], files[i + step] = files[i + step], files[i]
        refresh_list()
        for i in sel:
            lst.selection_set(i + step)
        lst.see(sel[0] + step)

    def sort_name():
        import re as _re
        def key(f):  # เรียงแบบธรรมชาติ: ภาพ2 มาก่อน ภาพ10
            return [int(t) if t.isdigit() else t.lower() for t in _re.split(r"(\d+)", f.name)]
        files.sort(key=key)
        refresh_list()

    for txt, cmd in (("เพิ่มไฟล์...", pick_files), ("เพิ่มโฟลเดอร์...", pick_folder),
                     ("ลบที่เลือก", remove_sel), ("ล้างทั้งหมด", clear_all)):
        ttk.Button(btns, text=txt, command=cmd, width=16).pack(fill="x", pady=2)
    mv = ttk.Frame(btns)
    mv.pack(fill="x", pady=(8, 2))
    ttk.Button(mv, text="▲ ขึ้น", width=7, command=lambda: move_sel(-1)).pack(side="left", expand=True, fill="x")
    ttk.Button(mv, text="▼ ลง", width=7, command=lambda: move_sel(1)).pack(side="left", expand=True, fill="x")
    ttk.Button(btns, text="เรียงตามชื่อ", command=sort_name, width=16).pack(fill="x", pady=2)

    f_opt = ttk.LabelFrame(col_r, text=" 2. บันทึกผลเป็นไฟล์ (ไม่ติ๊ก = ดูข้อความอย่างเดียว) ")
    f_opt.pack(fill="x", pady=(0, 8))
    v_pdf, v_txt, v_docx = tk.BooleanVar(value=True), tk.BooleanVar(value=True), tk.BooleanVar(value=True)
    row = ttk.Frame(f_opt)
    row.pack(fill="x", padx=4, pady=(4, 2))
    row.columnconfigure((0, 1), weight=1)
    ttk.Checkbutton(row, text="PDF ค้นหาข้อความได้", variable=v_pdf).grid(row=0, column=0, sticky="w", pady=1)
    ttk.Checkbutton(row, text="Word (.docx)", variable=v_docx).grid(row=0, column=1, sticky="w", pady=1)
    ttk.Checkbutton(row, text="ข้อความ (.txt)", variable=v_txt).grid(row=1, column=0, sticky="w", pady=1)
    v_xlsx = tk.BooleanVar(value=True)
    ttk.Checkbutton(row, text="ตาราง → Excel (.xlsx)", variable=v_xlsx).grid(row=1, column=1, sticky="w", pady=1)
    v_xsingle = tk.BooleanVar(value=True)
    cb_xsingle = ttk.Checkbutton(row, text="Excel: รวมตารางในชีตเดียว", variable=v_xsingle)
    cb_xsingle.grid(row=2, column=1, sticky="w", pady=1)
    v_xsingle.trace_add("write", lambda *_: ocr_core.set_xlsx_single_sheet(v_xsingle.get()))
    v_xlsx.trace_add("write", lambda *_: cb_xsingle.configure(state="normal" if v_xlsx.get() else "disabled"))

    v_combine = tk.BooleanVar(value=False)
    v_cname = tk.StringVar()
    ttk.Separator(f_opt).pack(fill="x", padx=4, pady=4)
    rc = ttk.Frame(f_opt)
    rc.pack(fill="x", padx=4, pady=2)
    ttk.Checkbutton(rc, text="รวมทุกไฟล์เป็นไฟล์เดียว (ตามลำดับในรายการ)",
                    variable=v_combine).pack(side="left")
    rc2 = ttk.Frame(f_opt)
    rc2.pack(fill="x", padx=4, pady=2)
    ttk.Label(rc2, text="    ชื่อไฟล์:").pack(side="left")
    e_cname = ttk.Entry(rc2, textvariable=v_cname, width=22)
    e_cname.pack(side="left", padx=4, fill="x", expand=True)
    ttk.Label(rc2, text="(ว่าง = อัตโนมัติ)", foreground="#555").pack(side="left")

    def _combine_state(*_):
        e_cname.configure(state="normal" if v_combine.get() else "disabled")
    v_combine.trace_add("write", _combine_state)
    _combine_state()

    v_mode = tk.StringVar(value="beside")
    v_outdir = tk.StringVar()
    ttk.Separator(f_opt).pack(fill="x", padx=4, pady=4)
    r1 = ttk.Frame(f_opt)
    r1.pack(fill="x", padx=4, pady=2)
    ttk.Radiobutton(r1, text="เก็บในโฟลเดอร์ OCR_output ข้างไฟล์ต้นฉบับ",
                    variable=v_mode, value="beside").pack(side="left")
    r2 = ttk.Frame(f_opt)
    r2.pack(fill="x", padx=4, pady=(2, 4))
    ttk.Radiobutton(r2, text="เก็บที่:", variable=v_mode, value="folder").pack(side="left")
    ttk.Entry(r2, textvariable=v_outdir).pack(side="left", fill="x", expand=True, padx=6)

    def pick_out():
        d = filedialog.askdirectory(title="เลือกโฟลเดอร์เก็บผลลัพธ์")
        if d:
            v_outdir.set(d)
            v_mode.set("folder")

    ttk.Button(r2, text="เลือก...", command=pick_out).pack(side="left")

    f_adv = ttk.LabelFrame(col_r, text=" 3. ตั้งค่า ")
    f_adv.pack(fill="x")
    ra = ttk.Frame(f_adv)
    ra.pack(fill="x", padx=4, pady=(4, 4))
    ttk.Label(ra, text="ความละเอียด:").pack(side="left")
    v_dpi = tk.StringVar(value="200")
    ttk.Combobox(ra, textvariable=v_dpi, values=["200", "300"], width=5,
                 state="readonly").pack(side="left", padx=(4, 2))
    ttk.Label(ra, text="dpi", foreground="#555").pack(side="left", padx=(0, 14))
    ncpu = os.cpu_count() or 2
    ttk.Label(ra, text="ใช้ CPU:").pack(side="left")
    v_workers = tk.IntVar(value=max(1, min(4, ncpu // 2)))
    ttk.Spinbox(ra, from_=1, to=max(1, ncpu), textvariable=v_workers, width=4).pack(side="left", padx=4)
    ttk.Label(ra, text="core", foreground="#555").pack(side="left")
    rl = ttk.Frame(f_adv)
    rl.pack(fill="x", padx=4, pady=(0, 2))
    ttk.Label(rl, text="ภาษา:").pack(side="left")
    lang_names = list(ocr_core.LANGS.values())
    lang_keys = list(ocr_core.LANGS.keys())
    v_lang = tk.StringVar(value=lang_names[0])
    cb_lang = ttk.Combobox(rl, textvariable=v_lang, values=lang_names, width=40, state="readonly")
    cb_lang.pack(side="left", padx=4, fill="x", expand=True)
    lbl_lang = ttk.Label(f_adv, text="", foreground="#555")  # แสดงเฉพาะเมื่อมีข้อความ

    def cur_lang():
        try:
            return lang_keys[lang_names.index(v_lang.get())]
        except ValueError:
            return "th"

    def on_lang(*_):
        lg = cur_lang()
        ocr_core.set_language(lg)  # ใช้กับภาพจากคลิปบอร์ดและหน้าแก้ไขด้วย
        if lg == "latin":
            lbl_lang.config(text="(ใช้กับคลิปบอร์ด/หน้าแก้ไขด้วย)" if ocr_core.lang_available("latin")
                            else "⚠ ไม่พบโมเดลภาษาละตินในโปรแกรมนี้")
            lbl_lang.pack(anchor="w", padx=4, after=rl)
        else:
            lbl_lang.config(text="")
            lbl_lang.pack_forget()
    v_lang.trace_add("write", on_lang)

    v_tables = tk.BooleanVar(value=True)
    ttk.Checkbutton(f_adv, variable=v_tables,
                    text="หาตาราง (ทำเป็นตารางใน Word / Excel)"
                    ).pack(anchor="w", padx=4, pady=1)
    v_fixsp = tk.BooleanVar(value=True)
    ttk.Checkbutton(f_adv, variable=v_fixsp,
                    text="แก้ช่องว่างผิดกลางคำ (\"โรงพ ยาบาล\" → \"โรงพยาบาล\")"
                    ).pack(anchor="w", padx=4, pady=1)
    v_fixsp.trace_add("write", lambda *_: ocr_core.set_fix_spaces(v_fixsp.get()))
    v_dewarp = tk.BooleanVar(value=False)
    ttk.Checkbutton(f_adv, variable=v_dewarp,
                    text="แก้ภาพกระดาษงอ/เอียง (ภาพถ่ายมือถือ ช้าลง ~3 เท่า)"
                    ).pack(anchor="w", padx=4, pady=1)
    v_dewarp.trace_add("write", lambda *_: ocr_core.set_dewarp(v_dewarp.get()))
    v_textlayer = tk.BooleanVar(value=True)
    ttk.Checkbutton(f_adv, variable=v_textlayer,
                    text="PDF ที่มีข้อความอยู่แล้ว ใช้ข้อความเดิม (ไม่ต้อง OCR)"
                    ).pack(anchor="w", padx=4, pady=(1, 4))

    f_run = ttk.Frame(col_l)
    f_run.pack(fill="x", pady=(0, 6))
    btn_start = ttk.Button(f_run, text="▶  เริ่มแปลง", width=16, style="Accent.TButton")
    btn_start.pack(side="left")
    btn_stop = ttk.Button(f_run, text="หยุด", width=8, state="disabled")
    btn_stop.pack(side="left", padx=6)
    btn_open = ttk.Button(f_run, text="เปิดโฟลเดอร์ผลลัพธ์", state="disabled")
    btn_open.pack(side="right")
    pbar = ttk.Progressbar(col_l, mode="determinate")
    pbar.pack(fill="x")
    lbl_status = ttk.Label(col_l, text="พร้อม", foreground="#555")
    lbl_status.pack(anchor="w", pady=(4, 0))
    logbox = tk.Text(col_l, height=7, wrap="word", state="disabled", padx=8, pady=6, font=UI_FONT)
    logbox.pack(fill="x", pady=(4, 0))

    # ================================================================ แท็บ 2: ข้อความ
    bar = ttk.Frame(tab_txt)
    bar.pack(fill="x", padx=6, pady=(8, 4))
    btn_copy_all = ttk.Button(bar, text="คัดลอกทั้งหมด")
    btn_copy_all.pack(side="left")
    btn_paste = ttk.Button(bar, text=f"วางภาพหน้าจอ ({MOD_TXT}+V)")
    btn_paste.pack(side="left", padx=6)
    btn_save = ttk.Button(bar, text="บันทึกเป็น...")
    btn_save.pack(side="left")
    btn_edit_res = ttk.Button(bar, text="แก้ไขไฟล์นี้")
    btn_edit_res.pack(side="left", padx=6)
    btn_clear_res = ttk.Button(bar, text="ล้างรายการ")
    btn_clear_res.pack(side="right")
    lbl_txt_status = ttk.Label(tab_txt, foreground="#555",
                               text=f"แคปหน้าจอแล้วกด {MOD_TXT}+V เพื่ออ่านทันที  ·  "
                                    "แถบสีเหลือง = บรรทัดที่ควรตรวจ (ความมั่นใจต่ำกว่า 90%)")
    lbl_txt_status.pack(anchor="w", padx=8, pady=(0, 4))

    pw = ttk.PanedWindow(tab_txt, orient="horizontal")
    pw.pack(fill="both", expand=True, padx=6, pady=(0, 6))
    left = ttk.Frame(pw)
    right = ttk.Frame(pw)
    pw.add(left, weight=1)
    pw.add(right, weight=4)
    res_list = tk.Listbox(left, activestyle="none", exportselection=False)
    res_list.pack(fill="both", expand=True)
    txt = tk.Text(right, wrap="word", font=TEXT_FONT, undo=True, padx=8, pady=6)
    tsb = ttk.Scrollbar(right, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=tsb.set)
    tsb.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)
    txt.tag_configure("low", background="#fff3b0")
    txt.tag_configure("pagehead", foreground="#888")

    def build_text(pages, with_heads=True):
        parts = []
        multi = len(pages) > 1
        for p in pages:
            body = (p.get("text") or "").strip()
            if p.get("error"):
                body = f"[อ่านหน้านี้ไม่ได้: {p['error']}]"
            parts.append((f"— หน้า {p['index'] + 1} —" if (multi and with_heads) else None, body))
        return parts

    def show_result(i):
        if i < 0 or i >= len(results):
            return
        r = results[i]
        txt.delete("1.0", "end")
        for head, body in build_text(r["pages"]):
            if head:
                txt.insert("end", head + "\n", "pagehead")
            txt.insert("end", body + "\n\n")
        # ไฮไลต์บรรทัดความมั่นใจต่ำ
        for p in r["pages"]:
            for ln in p.get("lines", []):
                if ln["confidence"] < LOW_CONF and ln["text"].strip():
                    start = "1.0"
                    while True:
                        pos = txt.search(ln["text"].strip(), start, stopindex="end")
                        if not pos:
                            break
                        end = f"{pos}+{len(ln['text'].strip())}c"
                        txt.tag_add("low", pos, end)
                        start = end
        txt.mark_set("insert", "1.0")
        txt.see("1.0")

    def add_result(name, path, pages, select=True):
        results.append({"name": name, "path": path, "pages": pages})
        res_list.insert("end", name)
        if select:
            res_list.selection_clear(0, "end")
            res_list.selection_set("end")
            res_list.see("end")
            show_result(len(results) - 1)

    def copy_text(s):
        root.clipboard_clear()
        root.clipboard_append(s)
        root.update()  # ให้ข้อความยังอยู่ในคลิปบอร์ดหลังปิดโปรแกรม

    def copy_all():
        s = txt.get("1.0", "end").strip()
        if not s:
            lbl_txt_status.config(text="ยังไม่มีข้อความให้คัดลอก")
            return
        copy_text(s)
        lbl_txt_status.config(text=f"✓ คัดลอกแล้ว {len(s):,} ตัวอักษร — นำไปวางที่อื่นได้เลย")

    def save_as():
        s = txt.get("1.0", "end").strip()
        if not s:
            return
        sel = res_list.curselection()
        base = Path(results[sel[0]]["name"]).stem if sel else "ocr"
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile=f"{base}.txt",
                                         filetypes=[("ข้อความ", "*.txt")])
        if p:
            Path(p).write_text(s + "\n", encoding="utf-8-sig")
            lbl_txt_status.config(text=f"✓ บันทึกแล้ว: {p}")

    def clear_results():
        results.clear()
        res_list.delete(0, "end")
        txt.delete("1.0", "end")

    res_list.bind("<<ListboxSelect>>", lambda e: res_list.curselection() and show_result(res_list.curselection()[0]))
    btn_copy_all.configure(command=copy_all)
    btn_save.configure(command=save_as)
    btn_clear_res.configure(command=clear_results)

    def edit_result():
        sel = res_list.curselection()
        if sel and results[sel[0]]["path"]:
            open_in_editor(results[sel[0]]["path"])
        else:
            lbl_txt_status.config(text="เลือกไฟล์ในรายการด้านซ้ายก่อน (ภาพหน้าจอแก้ไขไม่ได้)")
    btn_edit_res.configure(command=edit_result)

    # ---------------- วางจากคลิปบอร์ด
    def paste_clipboard(event=None):
        if event is not None and active_tab() != "ocr":
            return None  # อยู่ในแท็บแก้ไข/เครื่องมือ ไม่ต้อง OCR คลิปบอร์ด
        # ถ้าโฟกัสอยู่ในช่องพิมพ์ ให้ทำงานวางข้อความตามปกติ
        if event is not None and isinstance(event.widget, (tk.Entry, ttk.Entry)):
            return None
        try:
            from PIL import ImageGrab
            data = ImageGrab.grabclipboard()
        except Exception as e:  # noqa: BLE001
            hint = " (Linux: ติดตั้ง xclip หรือ wl-clipboard ก่อน)" if IS_LINUX else ""
            lbl_txt_status.config(text=f"อ่านคลิปบอร์ดไม่ได้: {e}{hint}")
            return "break"
        if isinstance(data, list):  # คัดลอกไฟล์มาจาก Explorer/Finder
            n = add_paths(data)
            nb.select(tab_run)
            lbl_status.config(text=f"เพิ่มไฟล์จากคลิปบอร์ด {n} ไฟล์")
            return "break"
        if data is None:
            if event is None or event.widget is not txt:
                nb.select(tab_txt)
                lbl_txt_status.config(text=f"ในคลิปบอร์ดไม่มีรูปภาพ — แคปหน้าจอก่อน "
                                           f"({'Cmd+Ctrl+Shift+4' if IS_MAC else ('Shift+PrtSc → คัดลอก' if IS_LINUX else 'Win+Shift+S')}) แล้วกด {MOD_TXT}+V")
                return "break"
            return None  # วางข้อความในช่องข้อความตามปกติ
        if state["running"] or state["clip_busy"]:
            lbl_txt_status.config(text="กำลังประมวลผลอยู่ รอสักครู่แล้วลองใหม่")
            return "break"
        if not ocr_core.lang_available(cur_lang()):
            messagebox.showerror(APP, f"ไม่พบไฟล์โมเดลสำหรับภาษา \"{v_lang.get()}\"\n{ocr_core.model_dir()}")
            return "break"
        state["clip_busy"] = True
        nb.select(tab_txt)
        lbl_txt_status.config(text="กำลังอ่านภาพจากคลิปบอร์ด...")
        img = data.copy()

        def work():
            try:
                t0 = time.time()
                page = ocr_core.ocr_image(img)
                msgq.put(("clip", (page, time.time() - t0)))
            except Exception as e:  # noqa: BLE001
                msgq.put(("clip_err", f"{type(e).__name__}: {e}"))

        threading.Thread(target=work, daemon=True).start()
        return "break"

    btn_paste.configure(command=paste_clipboard)
    root.bind_all(f"<{MOD}-v>", paste_clipboard)
    root.bind_all(f"<{MOD}-V>", paste_clipboard)
    if sys.platform == "win32" or IS_LINUX:
        KC_V, KC_Z = (86, 90) if sys.platform == "win32" else (55, 52)  # รหัสปุ่ม V/Z (Windows / Linux X11)
        # ตอนแป้นพิมพ์เป็นภาษาไทย Ctrl+V จะไม่ตรงกับ <Control-v> จึงดักด้วยรหัสปุ่ม V แทน
        def ctrl_key(event):
            if event.keycode == KC_V and event.keysym.lower() != "v":
                if isinstance(event.widget, (tk.Text, tk.Entry, ttk.Entry)):
                    try:
                        event.widget.event_generate("<<Paste>>")
                    except tk.TclError:
                        pass
                return paste_clipboard(event)
            if event.keycode == KC_Z and event.keysym.lower() != "z":  # Ctrl+Z ตอนแป้นภาษาไทย
                return editor_key(event, "undo")
            return None
        root.bind_all("<Control-KeyPress>", ctrl_key, add="+")

    def editor_key(event, name):
        if active_tab() != "edit" or isinstance(event.widget, (tk.Text, tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox)):
            return None
        editor.key(name)
        return "break"
    root.bind_all(f"<{MOD}-z>", lambda e: editor_key(e, "undo"))
    root.bind_all(f"<{MOD}-Z>", lambda e: editor_key(e, "undo"))
    root.bind_all("<Delete>", lambda e: editor_key(e, "delete"))
    for _k in ("Left", "Right", "Up", "Down"):
        root.bind_all(f"<{_k}>", lambda e, k=_k.lower(): editor_key(e, k))
        root.bind_all(f"<Shift-{_k}>", lambda e, k=_k.lower(): editor_key(e, k + "10"))
    root.bind_all("<BackSpace>", lambda e: editor_key(e, "delete") if IS_MAC else None)

    # ---------------- ลากไฟล์มาวาง
    if HAS_DND:
        def on_drop(event):
            paths = root.tk.splitlist(event.data)
            if active_tab() == "edit":
                editor.open_path(paths[0])
                return
            n = add_paths(paths)
            nb.select(tab_run)
            lbl_status.config(text=f"เพิ่ม {n} ไฟล์" if n else "ไม่มีไฟล์ที่รองรับ (PDF/รูปภาพ)")
        for w in (root, lst, f_in, txt, res_list):
            try:
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", on_drop)
            except Exception:  # noqa: BLE001
                pass

    # ---------------- คิวข้อความจาก thread
    def log(msg):
        msgq.put(("log", msg))

    def poll():
        try:
            while True:
                kind, val = msgq.get_nowait()
                if kind == "log":
                    logbox.configure(state="normal")
                    logbox.insert("end", val + "\n")
                    logbox.see("end")
                    logbox.configure(state="disabled")
                elif kind == "progress":
                    done, total = val
                    pbar.configure(maximum=total, value=done)
                    lbl_status.config(text=f"ประมวลผลแล้ว {done}/{total} หน้า")
                elif kind == "result":
                    src, pages = val
                    add_result(src.name, str(src), pages, select=len(results) == 0)
                elif kind == "clip":
                    page, sec = val
                    state["clip_busy"] = False
                    name = f"ภาพหน้าจอ {time.strftime('%H:%M:%S')}"
                    add_result(name, None, [page])
                    s = (page.get("text") or "").strip()
                    if s:
                        copy_text(s)
                        low = sum(ln["confidence"] < LOW_CONF for ln in page["lines"])
                        extra = f"  ·  ควรตรวจ {low} บรรทัด (แถบเหลือง)" if low else ""
                        lbl_txt_status.config(
                            text=f"✓ อ่านเสร็จใน {sec:.1f} วินาที และคัดลอกให้แล้ว — วางที่อื่นได้เลย{extra}")
                    else:
                        lbl_txt_status.config(text="ไม่พบตัวหนังสือในภาพ")
                elif kind == "clip_err":
                    state["clip_busy"] = False
                    lbl_txt_status.config(text=f"อ่านภาพไม่สำเร็จ: {val}")
                elif kind == "done":
                    finish(val)
        except queue.Empty:
            pass
        root.after(100, poll)

    def set_running(on):
        state["running"] = on
        btn_start.configure(state="disabled" if on else "normal")
        btn_stop.configure(state="normal" if on else "disabled")

    def finish(result):
        set_running(False)
        status, outputs, n_files = result
        dirs = {str(Path(o).parent) for o in outputs}
        state["last_dirs"] = dirs
        btn_open.configure(state="normal" if dirs else "disabled")
        if status == "ok":
            msg = f"เสร็จแล้ว — อ่าน {n_files} ไฟล์"
            msg += f", บันทึก {len(outputs)} ไฟล์" if outputs else " (ดูข้อความได้ที่แท็บ \"ข้อความ\")"
            lbl_status.config(text=msg)
            log("— เสร็จสิ้น —")
            if results:
                nb.select(tab_txt)
        elif status == "cancel":
            lbl_status.config(text="หยุดแล้ว")
            log("— ผู้ใช้สั่งหยุด (ไฟล์ที่เสร็จก่อนหน้านี้บันทึกไว้แล้ว) —")
        else:
            lbl_status.config(text="เกิดข้อผิดพลาด ดูรายละเอียดด้านล่าง")

    def open_out():
        for d in sorted(state["last_dirs"])[:3]:
            if sys.platform == "win32":
                os.startfile(d)  # noqa: S606
            elif IS_MAC:
                subprocess.Popen(["open", d])
            else:
                subprocess.Popen(["xdg-open", d])

    def start():
        if not files:
            messagebox.showwarning(APP, "กรุณาเลือกไฟล์ก่อน")
            return
        if state["clip_busy"]:
            messagebox.showinfo(APP, "กำลังอ่านภาพจากคลิปบอร์ดอยู่ รอสักครู่")
            return
        formats = {k for k, v in (("pdf", v_pdf), ("txt", v_txt), ("docx", v_docx), ("xlsx", v_xlsx)) if v.get()}
        out_dir = None
        if formats and v_mode.get() == "folder":
            if not v_outdir.get().strip():
                messagebox.showwarning(APP, "กรุณาเลือกโฟลเดอร์เก็บผลลัพธ์")
                return
            out_dir = Path(v_outdir.get().strip())
        if not ocr_core.lang_available(cur_lang()):
            messagebox.showerror(APP, f"ไม่พบไฟล์โมเดลสำหรับภาษา \"{v_lang.get()}\"\n{ocr_core.model_dir()}")
            return
        try:
            workers = max(1, int(v_workers.get()))
        except (tk.TclError, ValueError):
            workers = 1
        state["stop"] = False
        set_running(True)
        logbox.configure(state="normal")
        logbox.delete("1.0", "end")
        logbox.configure(state="disabled")
        lbl_status.config(text="กำลังโหลดโมเดล...")
        if not formats:
            log("ไม่ได้เลือกรูปแบบไฟล์ — อ่านอย่างเดียว ดูผลได้ที่แท็บ \"ข้อความ\"")
        batch = list(files)
        args = dict(files=batch, out_mode=v_mode.get(), out_dir=out_dir, formats=formats,
                    dpi=int(v_dpi.get()), use_text_layer=v_textlayer.get(), workers=workers,
                    find_tables=v_tables.get(),
                    combine=v_combine.get(), combine_name=v_cname.get().strip(),
                    lang=cur_lang(), fix_spaces_on=v_fixsp.get())

        def job():
            outputs = []
            try:
                outputs = ocr_core.run_batch(
                    **args, log=log,
                    progress=lambda d, t: msgq.put(("progress", (d, t))),
                    stop_flag=lambda: state["stop"],
                    on_result=lambda src, pages: msgq.put(("result", (src, pages))))
                msgq.put(("done", ("ok", outputs, len(batch))))
            except ocr_core.Cancelled:
                msgq.put(("done", ("cancel", outputs, len(batch))))
            except Exception as e:  # noqa: BLE001
                log(f"✗ ผิดพลาด: {type(e).__name__}: {e}")
                log(traceback.format_exc())
                msgq.put(("done", ("error", outputs, len(batch))))

        threading.Thread(target=job, daemon=True).start()

    def stop():
        state["stop"] = True
        lbl_status.config(text="กำลังหยุด... (รอหน้าที่กำลังทำอยู่ให้เสร็จ)")

    def on_close():
        if state["running"] and not messagebox.askyesno(APP, "กำลังประมวลผลอยู่ ต้องการปิดโปรแกรมหรือไม่?"):
            return
        if editor.dirty and not messagebox.askyesno(APP, "มีการแก้ไข PDF ที่ยังไม่ได้บันทึก ต้องการปิดโปรแกรมหรือไม่?"):
            return
        state["stop"] = True
        root.destroy()
        os._exit(0)  # ปิด worker process ที่ค้างอยู่ทั้งหมด

    btn_start.configure(command=start)
    btn_stop.configure(command=stop)
    btn_open.configure(command=open_out)
    root.protocol("WM_DELETE_WINDOW", on_close)

    # ไฟล์ที่ลากมาวางบนไอคอนโปรแกรม
    if len(sys.argv) > 1:
        add_paths(sys.argv[1:])

    log(f"{APP} v{VERSION} — พัฒนาโดย {AUTHOR}")
    log("โปรแกรมทำงานออฟไลน์ทั้งหมด เอกสารไม่ถูกส่งออกนอกเครื่อง")
    log(f"เคล็ดลับ: แคปหน้าจอแล้วกด {MOD_TXT}+V เพื่ออ่านข้อความทันที"
        + ("  ·  ลากไฟล์มาวางในหน้าต่างได้" if HAS_DND else ""))
    root.after(100, poll)
    theme.apply(root, theme.mode())  # ระบายสี widget ที่สร้างทั้งหมดตามธีม
    root.mainloop()


def selftest(out_path: str) -> int:
    """ใช้ตอน build บน GitHub: สร้างภาพข้อความเยอรมัน/ดัตช์ และภาษาไทย แล้ว OCR ด้วยโมเดลที่ฝังมากับโปรแกรม
    เปิดด้วยตัวแปรแวดล้อม ARUNLAB_OCR_SELFTEST=<ไฟล์ผลลัพธ์>"""
    import ocr_core
    from PIL import Image, ImageDraw, ImageFont

    lines = ["Größe der Straße: 12 Übungen", "Ärzte und Öffnungszeiten", "Bloeddruk normaal, geen klachten"]
    font = None
    for f in ("DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf",
              "C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            font = ImageFont.truetype(f, 40)
            break
        except OSError:
            continue
    img = Image.new("RGB", (1400, 80 + 70 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, t in enumerate(lines):
        d.text((40, 40 + 70 * i), t, fill="black", font=font or ImageFont.load_default())
    report = []
    ok = True
    try:
        r = ocr_core.ocr_image(img, lang="latin")
        text = r["text"]
        report.append(text)
        for w in ("Größe", "Straße", "Übungen", "Ärzte", "Bloeddruk"):
            hit = w in text
            ok &= hit
            report.append(f"{'OK ' if hit else 'MISS'} {w}")
    except Exception as e:  # noqa: BLE001
        ok = False
        report.append(f"ERROR {type(e).__name__}: {e}\n{traceback.format_exc()}")
    # โมเดลภาษาไทย (OpenThai) ที่ฝังมากับโปรแกรม
    try:
        tf = ocr_core.find_font()
        tfont = ImageFont.truetype(tf, 44) if tf else None
        th_lines = ["ทดสอบภาษาไทย 2569", "สำนักงานเขต 8 อุดรธานี"]
        img = Image.new("RGB", (1400, 80 + 80 * len(th_lines)), "white")
        d = ImageDraw.Draw(img)
        for i, t in enumerate(th_lines):
            d.text((40, 40 + 80 * i), t, fill="black", font=tfont or ImageFont.load_default())
        r = ocr_core.ocr_image(img, lang="th")
        report.append(f"--- th (font: {tf}) ---\n{r['text']}")
        for w in ("ทดสอบ", "2569", "อุดรธานี"):
            hit = w in r["text"].replace(" ", "")
            ok &= hit
            report.append(f"{'OK ' if hit else 'MISS'} {w}")
        md = ocr_core.model_dir()
        files = {f: (md / f).exists() for f in ("rec2.onnx", "judge9.onnx", "dewarp/dewarp_mask.onnx",
                                                 "dewarp/inference.onnx")}
        ok &= all(files.values())
        report.append(f"{'OK ' if all(files.values()) else 'MISS'} model files {files}")
        report.append(f"INFO backend={ocr_core.OCR_BACKEND_USED}")
        want_be = os.environ.get("ARUNLAB_OCR_EXPECT_BACKEND", "")
        if want_be and ocr_core.OCR_BACKEND_USED != want_be:  # build ตัดไฟล์ OpenVINO ออก ต้องยังใช้งานได้จริง
            ok = False
            report.append(f"MISS backend {ocr_core.OCR_BACKEND_USED} (ต้องเป็น {want_be})")
        # ตารางในภาพเอียง 1.5 องศา (เหมือนภาพถ่าย) ต้องได้ตารางเดียว 4 แถว
        import thai_tables
        cells = [["รายการ", "จำนวน", "บาท"], ["ตรวจรักษา", "2", "500.00"],
                 ["ทำแผล", "1", "180.00"], ["ฉีดวัคซีน", "3", "960.50"]]
        timg = Image.new("RGB", (1300, 520), "white")
        d = ImageDraw.Draw(timg)
        xs, ys = [100, 500, 800, 1150], [60 + 100 * i for i in range(5)]
        for y in ys:
            d.line([(xs[0], y), (xs[-1], y)], fill="black", width=3)
        for x in xs:
            d.line([(x, ys[0]), (x, ys[-1])], fill="black", width=3)
        for r_i, row in enumerate(cells):
            for c_i, t in enumerate(row):
                d.text((xs[c_i] + 20, ys[r_i] + 22), t, fill="black", font=tfont or ImageFont.load_default())
        timg = timg.rotate(1.5, resample=Image.BICUBIC, expand=True, fillcolor="white")
        tr = ocr_core.ocr_image(timg, lang="th")
        blocks = thai_tables.blocks_from_ocr(timg, tr["lines"])
        trows = [b["rows"] for b in blocks if b["type"] == "table"]
        hit = len(trows) == 1 and len(trows[0]) == 4 and "960.50" in trows[0][3][2].replace(" ", "")
        ok &= hit
        report.append(f"{'OK ' if hit else 'MISS'} skewed table {trows}")
        # แก้ภาพงอ (dewarp) ต้องโหลดและอ่านได้
        ocr_core.set_dewarp(True)
        eng = ocr_core._engine("th")
        r, _ = ocr_core._read(eng, img, allow_dewarp=True)
        hit = eng.dewarper is not None and "ทดสอบ" in r["text"].replace(" ", "")
        ocr_core.set_dewarp(False)
        ok &= hit
        report.append(f"{'OK ' if hit else 'MISS'} dewarp read: {r['text']!r}")
    except Exception as e:  # noqa: BLE001
        ok = False
        report.append(f"ERROR th {type(e).__name__}: {e}\n{traceback.format_exc()}")
    # ตัวตัดคำ (OpenThai2.0-LATTE-WordSeg-Lite) ที่ฝังมากับโปรแกรม
    try:
        import thai_wordseg
        toks = thai_wordseg.tokenize("เจ้าหน้าที่การศึกษาเปิดเผยว่า", unit="long")
        fixed, n = thai_wordseg.fix_ocr_spaces("มารับบริการที่โรงพ ยาบาล สิทธิ บัตรทอง")
        hit = toks == ["เจ้าหน้าที่", "การศึกษา", "เปิดเผย", "ว่า"] and fixed == "มารับบริการที่โรงพยาบาล สิทธิ บัตรทอง"
        ok &= hit
        report.append(f"{'OK ' if hit else 'MISS'} wordseg {toks} / {fixed!r} ({n})")
    except Exception as e:  # noqa: BLE001
        ok = False
        report.append(f"ERROR wordseg {type(e).__name__}: {e}\n{traceback.format_exc()}")
    # PDF ที่ฟอนต์ไทยรหัสเพี้ยน: ข้อความเดิมอ่านไม่ได้ ต้องไม่ใช้ (ให้ OCR แทน)
    try:
        import pymupdf
        garb = "O%/#@UO@1!1/Y2o&NoO2@1a?Oa@%O@1N1?0ONOO&N@QBOYN@0NwAPo&1>O@12@$@1e2B NwAPo&1>O@12@$@1e2B"
        garb = garb.replace("U", "\u00dc").replace("Y", "\u00dd").replace("B", "\u00df").replace("e", "\u00e8")
        d = pymupdf.open()
        d.new_page().insert_text((40, 60), garb, fontsize=9)
        layer = d[0].get_text("text").strip()
        thai = "สำนักงานหลักประกันสุขภาพแห่งชาติ เขต ๘ อุดรธานี ขอแจ้งผลการตรวจสอบเวชระเบียน ประจำปี"
        hit = (not ocr_core.text_layer_ok(layer)) and ocr_core.text_layer_ok(thai) and \
            ocr_core.text_layer_ok("National Health Security Office, audit@nhso.go.th, José, 50% done.") and \
            ocr_core.fix_thai_text_layer("\u0e1c\uf70b\u0e39\u0e1b\uf70a\u0e27\u0e22 \u0e19\uf70b\u0e4d\u0e32") == "ผู้ป่วย น้ำ"
        ok &= hit
        report.append(f"{'OK ' if hit else 'MISS'} garbled-text-layer detection")
    except Exception as e:  # noqa: BLE001
        ok = False
        report.append(f"ERROR garbled {type(e).__name__}: {e}\n{traceback.format_exc()}")
    # เขียนไฟล์ผลลัพธ์ทุกรูปแบบด้วยโปรแกรมที่แพ็กแล้ว (Word / Excel / txt / PDF)
    try:
        import tempfile
        tmp = Path(tempfile.mkdtemp())
        pages = [{"index": 0, "dpi": 200, "source": "ocr", "error": None, "lines": [],
                  "text": "Größe 175 cm\nทดสอบภาษาไทย", "label": "a.jpg", "gpage": 1,
                  "blocks": [{"type": "text", "text": "Größe ทดสอบ"},
                             {"type": "table", "rows": [["A", "B"], ["1,250.50", "0123"]]}]}]
        for name, fn in (("docx", lambda o: ocr_core.write_docx("selftest", pages, o)),
                         ("xlsx", lambda o: ocr_core.write_xlsx("selftest", pages, o)),
                         ("txt", lambda o: ocr_core.write_txt(pages, o))):
            o = tmp / f"selftest.{name}"
            try:
                fn(o)
                hit = o.exists() and o.stat().st_size > 0
                ok &= hit
                report.append(f"{'OK ' if hit else 'MISS'} write {name} ({o.stat().st_size if o.exists() else 0} bytes)")
            except Exception as e:  # noqa: BLE001
                ok = False
                report.append(f"ERROR write {name} {type(e).__name__}: {e}\n{traceback.format_exc()}")
    except Exception as e:  # noqa: BLE001
        ok = False
        report.append(f"ERROR writers {type(e).__name__}: {e}")
    report.append("PASS" if ok else "FAIL")
    Path(out_path).write_text("\n".join(report) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    multiprocessing.freeze_support()  # จำเป็นสำหรับ exe ที่ใช้หลาย process
    if os.environ.get("ARUNLAB_OCR_SELFTEST"):
        sys.exit(selftest(os.environ["ARUNLAB_OCR_SELFTEST"]))
    main()
