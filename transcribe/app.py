# -*- coding: utf-8 -*-
"""Arunlab ถอดเสียง — ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ ทำงานในเครื่อง ไม่ต้องต่อเน็ต
โมเดล OpenThai2.1 ASR Edge โดย iApp Technology (OpenThai Community License 1.0)
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

APP = "Arunlab ถอดเสียง"
VERSION = "1.2.1"
IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"

# สี (โหมดสว่าง, โหมดมืด)
ACCENT = ("#0F766E", "#2DD4BF")
ACCENT_HOVER = ("#115E59", "#14B8A6")
BG = ("#F4F6F8", "#0F1417")
CARD = ("#FFFFFF", "#182024")
CARD2 = ("#EEF2F4", "#1F2A2F")
BORDER = ("#DDE3E7", "#2A363C")
MUTED = ("#5B6B73", "#93A4AC")
TEXT = ("#14212B", "#E6EEF1")
OK = ("#15803D", "#4ADE80")
ERR = ("#B91C1C", "#F87171")
WARN = ("#B45309", "#FBBF24")


def _thai_font_family(root) -> str:
    import tkinter.font as tkfont
    fams = set(tkfont.families(root))
    for f in ("Leelawadee UI", "Leelawadee", "Thonburi", "Sukhumvit Set", "Noto Sans Thai", "Noto Sans Thai UI",
              "IBM Plex Sans Thai", "Sarabun", "Tahoma", "Loma", "Garuda", "Waree"):
        if f in fams:
            return f
    return "TkDefaultFont"


def human_dur(s: float) -> str:
    if s is None or s <= 0:
        return "—"
    s = int(round(s))
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def open_path(p: Path):
    try:
        if IS_WIN:
            os.startfile(str(p))  # noqa: S606
        elif IS_MAC:
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:  # noqa: BLE001
        pass


class Item:
    def __init__(self, path: Path):
        self.path = path
        self.duration = 0.0
        self.status = "รอ"
        self.state = "wait"      # wait / run / done / error / stop
        self.progress = 0.0
        self.result = None
        self.outputs: list[Path] = []
        self.error = ""
        self.row = None


def main():
    if sys.platform == "win32":
        # ตั้ง DPI aware ก่อนสร้างหน้าต่าง: จอ Scale 125%/150% ตัวหนังสือและภาพจะคม ไม่ถูก Windows ขยายจนเบลอ
        # (CustomTkinter ตั้งให้เหมือนกันแต่หลังสร้างหน้าต่าง Tk ไปแล้ว)
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:  # noqa: BLE001
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:  # noqa: BLE001
                pass
    import customtkinter as ctk
    try:
        from tkinterdnd2 import DND_FILES, TkinterDnD
        base = (ctk.CTk, TkinterDnD.DnDWrapper)
    except Exception:  # noqa: BLE001
        TkinterDnD, DND_FILES = None, None
        base = (ctk.CTk,)

    import asr_core as core

    ctk.set_appearance_mode("system")
    ctk.set_default_color_theme("green")

    class App(*base):
        def __init__(self):
            super().__init__()
            if TkinterDnD is not None:
                try:
                    self.TkdndVersion = TkinterDnD._require(self)
                except Exception:  # noqa: BLE001
                    pass
            self.title(f"{APP}")
            self.geometry("1180x760")
            self.minsize(980, 640)
            self.configure(fg_color=BG)
            try:
                ico = core.resource_dir() / "assets" / "app_icon.png"
                if ico.exists():
                    import tkinter as tk
                    self._icon = tk.PhotoImage(file=str(ico))
                    self.iconphoto(True, self._icon)
            except Exception:  # noqa: BLE001
                pass
            fam = _thai_font_family(self)
            self.F = {k: ctk.CTkFont(family=fam, size=s, weight=w) for k, (s, w) in {
                "title": (22, "bold"), "h": (15, "bold"), "b": (14, "normal"), "bb": (14, "bold"),
                "s": (12, "normal"), "big": (17, "bold"), "text": (16, "normal"), "drop": (16, "bold")}.items()}
            self.items: list[Item] = []
            self.sel: Item | None = None
            self.q: queue.Queue = queue.Queue()
            self.running = False
            self.stop_flag = False
            self.tr = None
            self.tr_err = ""
            self.out_dir: Path | None = None
            self._build()
            self.after(120, self._poll)
            threading.Thread(target=self._warm, daemon=True).start()

        # ============================================================ UI
        def _build(self):
            F = self.F
            self.grid_columnconfigure(0, weight=0, minsize=430)
            self.grid_columnconfigure(1, weight=1)
            self.grid_rowconfigure(1, weight=1)

            # ---------- หัว
            head = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=64, border_width=0)
            head.grid(row=0, column=0, columnspan=2, sticky="ew")
            head.grid_columnconfigure(1, weight=1)
            try:
                from PIL import Image
                im = Image.open(core.resource_dir() / "assets" / "app_icon.png")
                logo = ctk.CTkLabel(head, text="", image=ctk.CTkImage(im, im, size=(40, 40)))
            except Exception:  # noqa: BLE001
                logo = ctk.CTkLabel(head, text="◉", text_color=ACCENT, font=ctk.CTkFont(size=30, weight="bold"))
            logo.grid(row=0, column=0, rowspan=2, padx=(20, 10), pady=10)
            ctk.CTkLabel(head, text=APP, font=F["title"], text_color=TEXT).grid(row=0, column=1, sticky="sw", pady=(10, 0))
            ctk.CTkLabel(head, text="ถอดเสียงภาษาไทยจากไฟล์เสียงและวิดีโอ · ทำงานในเครื่อง ไม่ต้องต่อเน็ต",
                         font=F["s"], text_color=MUTED).grid(row=1, column=1, sticky="nw", pady=(0, 10))
            self.mode = ctk.CTkSegmentedButton(head, values=["สว่าง", "มืด", "ตามระบบ"], font=F["s"],
                                               command=self._set_mode, fg_color=CARD2, unselected_color=CARD2,
                                               unselected_hover_color=BORDER, selected_color=("#BFE9E3", "#115E59"),
                                               selected_hover_color=("#A7DFD7", "#134E4A"), text_color=TEXT)
            self.mode.set("ตามระบบ")
            self.mode.grid(row=0, column=2, rowspan=2, padx=20)

            # ---------- ซ้าย
            left = ctk.CTkFrame(self, fg_color="transparent")
            left.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=16)
            left.grid_columnconfigure(0, weight=1)
            left.grid_rowconfigure(1, weight=1)

            self.drop = ctk.CTkFrame(left, fg_color=CARD, corner_radius=16, border_width=2, border_color=BORDER,
                                     height=130)
            self.drop.grid(row=0, column=0, sticky="ew")
            self.drop.grid_propagate(False)
            self.drop.grid_columnconfigure(0, weight=1)
            self.drop_icon = ctk.CTkLabel(self.drop, text="⬆", font=ctk.CTkFont(size=30), text_color=ACCENT)
            self.drop_icon.grid(row=0, column=0, pady=(16, 0))
            self.drop_t = ctk.CTkLabel(self.drop, text="ลากไฟล์เสียงหรือวิดีโอมาวางที่นี่", font=F["drop"],
                                       text_color=TEXT)
            self.drop_t.grid(row=1, column=0)
            ctk.CTkLabel(self.drop, text="หรือคลิกเพื่อเลือกไฟล์ · mp3 wav m4a mp4 mov mkv และอื่น ๆ",
                         font=F["s"], text_color=MUTED).grid(row=2, column=0, pady=(0, 14))
            for w in (self.drop, self.drop_icon, self.drop_t):
                w.bind("<Button-1>", lambda e: self.add_dialog())
                w.configure(cursor="hand2")
            if TkinterDnD is not None:
                try:
                    self.drop_target_register(DND_FILES)
                    self.dnd_bind("<<Drop>>", self._on_drop)
                    self.dnd_bind("<<DropEnter>>", lambda e: self.drop.configure(border_color=ACCENT))
                    self.dnd_bind("<<DropLeave>>", lambda e: self.drop.configure(border_color=BORDER))
                except Exception:  # noqa: BLE001
                    pass

            lst = ctk.CTkFrame(left, fg_color=CARD, corner_radius=16)
            lst.grid(row=1, column=0, sticky="nsew", pady=12)
            lst.grid_columnconfigure(0, weight=1)
            lst.grid_rowconfigure(1, weight=1)
            top = ctk.CTkFrame(lst, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
            top.grid_columnconfigure(0, weight=1)
            self.lbl_count = ctk.CTkLabel(top, text="รายการไฟล์", font=F["h"], text_color=TEXT)
            self.lbl_count.grid(row=0, column=0, sticky="w")
            ctk.CTkButton(top, text="ล้าง", width=56, height=28, font=F["s"], fg_color="transparent",
                          border_width=1, border_color=BORDER, text_color=MUTED, hover_color=CARD2,
                          command=self.clear).grid(row=0, column=1)
            self.list = ctk.CTkScrollableFrame(lst, fg_color="transparent")
            self.list.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 8))
            self.list.grid_columnconfigure(0, weight=1)
            self.empty = ctk.CTkLabel(self.list, text="ยังไม่มีไฟล์", font=F["b"], text_color=MUTED)
            self.empty.grid(row=0, column=0, pady=30)

            opt = ctk.CTkFrame(left, fg_color=CARD, corner_radius=16)
            opt.grid(row=2, column=0, sticky="ew")
            opt.grid_columnconfigure((0, 1, 2, 3), weight=1)
            ctk.CTkLabel(opt, text="บันทึกเป็น", font=F["h"], text_color=TEXT).grid(row=0, column=0, columnspan=4,
                                                                               sticky="w", padx=14, pady=(12, 4))
            self.v_fmt = {}
            for i, (k, lab) in enumerate((("docx", "Word"), ("txt", "ข้อความ"), ("srt", "ซับ .srt"),
                                           ("vtt", "ซับ .vtt"))):
                v = ctk.BooleanVar(value=k in ("docx", "txt", "srt"))
                ctk.CTkCheckBox(opt, text=lab, variable=v, font=F["b"], checkbox_width=20, checkbox_height=20,
                                fg_color=ACCENT, hover_color=ACCENT_HOVER).grid(row=1, column=i, sticky="w",
                                                                              padx=(14 if i == 0 else 4, 4))
                self.v_fmt[k] = v
            self.v_stamp = ctk.BooleanVar(value=True)
            ctk.CTkSwitch(opt, text="ใส่เวลากำกับแต่ละช่วง [00:01:23]", variable=self.v_stamp, font=F["b"],
                          progress_color=ACCENT).grid(row=2, column=0, columnspan=4, sticky="w", padx=14, pady=(10, 2))
            dest = ctk.CTkFrame(opt, fg_color="transparent")
            dest.grid(row=3, column=0, columnspan=4, sticky="ew", padx=14, pady=(8, 12))
            dest.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(dest, text="เก็บที่", font=F["b"], text_color=MUTED).grid(row=0, column=0, padx=(0, 8))
            self.lbl_dest = ctk.CTkLabel(dest, text="โฟลเดอร์ \"ถอดเสียง\" ข้างไฟล์ต้นฉบับ", font=F["s"],
                                         text_color=TEXT, anchor="w")
            self.lbl_dest.grid(row=0, column=1, sticky="ew")
            ctk.CTkButton(dest, text="เปลี่ยน", width=64, height=28, font=F["s"], fg_color=CARD2,
                          text_color=TEXT, hover_color=BORDER, command=self.pick_dest).grid(row=0, column=2)

            self.btn_run = ctk.CTkButton(left, text="▶  เริ่มถอดเสียง", height=52, corner_radius=14,
                                         font=F["big"], fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                         text_color=("#FFFFFF", "#04211E"), command=self.toggle)
            self.btn_run.grid(row=3, column=0, sticky="ew", pady=(12, 0))

            # ---------- ขวา
            right = ctk.CTkFrame(self, fg_color=CARD, corner_radius=16)
            right.grid(row=1, column=1, sticky="nsew", padx=(8, 16), pady=16)
            right.grid_columnconfigure(0, weight=1)
            right.grid_rowconfigure(2, weight=1)
            rh = ctk.CTkFrame(right, fg_color="transparent")
            rh.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 0))
            rh.grid_columnconfigure(0, weight=1)
            self.r_title = ctk.CTkLabel(rh, text="ผลการถอดเสียง", font=F["big"], text_color=TEXT, anchor="w")
            self.r_title.grid(row=0, column=0, sticky="ew")
            self.view = ctk.CTkSegmentedButton(rh, values=["ข้อความ", "ตามเวลา"], font=F["s"], height=30,
                                               selected_color=("#BFE9E3", "#134E4A"), selected_hover_color=("#A7DFD7", "#115E59"),
                                               unselected_color=CARD2, unselected_hover_color=BORDER,
                                               text_color=TEXT, command=lambda v: self._show(self.sel))
            self.view.set("ตามเวลา")
            self.view.grid(row=0, column=1, padx=(4, 6))
            self.btn_open = ctk.CTkButton(rh, text="เปิดโฟลเดอร์", width=100, height=32, font=F["s"],
                                          fg_color=CARD2, text_color=TEXT, hover_color=BORDER,
                                          command=self.open_folder, state="disabled")
            self.btn_open.grid(row=0, column=2)
            self.r_meta = ctk.CTkLabel(right, text="เลือกไฟล์ในรายการเพื่อดูข้อความ", font=F["s"],
                                       text_color=MUTED, anchor="w")
            self.r_meta.grid(row=1, column=0, sticky="ew", padx=18, pady=(2, 8))
            self.txt = ctk.CTkTextbox(right, font=F["text"], wrap="word", fg_color=CARD2, corner_radius=12,
                                      border_width=0, text_color=TEXT, spacing1=4, spacing3=6)
            self.txt.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 8))
            self._ts_color()
            self.txt.configure(state="disabled")
            # แถบปุ่มใต้ข้อความ: คัดลอก / บันทึกเป็น .srt .vtt .txt .docx
            act = ctk.CTkFrame(right, fg_color="transparent")
            act.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 14))
            act.grid_columnconfigure(9, weight=1)
            pill = dict(height=32, corner_radius=16, font=F["s"], fg_color=CARD2, text_color=TEXT,
                        hover_color=BORDER, border_width=1, border_color=BORDER, state="disabled")
            self.btn_copy = ctk.CTkButton(act, text="คัดลอก", width=80, command=self.copy, **pill)
            self.btn_copy.grid(row=0, column=0, padx=(0, 6))
            self.act_btns = [self.btn_copy]
            for k, (ext, lab) in enumerate((("srt", ".srt"), ("vtt", ".vtt"), ("txt", ".txt"), ("docx", "Word"))):
                b = ctk.CTkButton(act, text=lab, width=62, command=lambda e=ext: self.save_as(e), **pill)
                b.grid(row=0, column=k + 1, padx=(0, 6))
                self.act_btns.append(b)
            self.lbl_speed = ctk.CTkLabel(act, text="", font=F["s"], text_color=MUTED, anchor="e")
            self.lbl_speed.grid(row=0, column=9, sticky="e")

            # ---------- ท้าย
            foot = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=46)
            foot.grid(row=2, column=0, columnspan=2, sticky="ew")
            foot.grid_columnconfigure(1, weight=1)
            self.status = ctk.CTkLabel(foot, text="กำลังเตรียมโมเดล…", font=F["s"], text_color=MUTED, anchor="w",
                                       width=360)
            self.status.grid(row=0, column=0, sticky="w", padx=18, pady=10)
            self.pbar = ctk.CTkProgressBar(foot, height=8, progress_color=ACCENT, corner_radius=4)
            self.pbar.set(0)
            self.pbar.grid(row=0, column=1, sticky="ew", padx=10)
            ctk.CTkLabel(foot, text=f"v{VERSION} · โมเดล OpenThai2.1 ASR Edge โดย iApp Technology",
                         font=F["s"], text_color=MUTED).grid(row=0, column=2, padx=18)

        def _set_mode(self, v):
            ctk.set_appearance_mode({"สว่าง": "light", "มืด": "dark"}.get(v, "system"))
            self.after(50, self._ts_color)

        def _ts_color(self):
            dark = ctk.get_appearance_mode() == "Dark"
            self.txt.tag_config("ts", foreground="#5EEAD4" if dark else "#0E7C86")
            try:  # บรรทัดตามเวลา: เวลาอยู่คอลัมน์ซ้าย ข้อความยาวขึ้นบรรทัดใหม่แล้วยังตรงคอลัมน์
                w = self.F["text"].measure("0:00:00") + 18
                self.txt.tag_config("cue", lmargin1=0, lmargin2=w, tabs=(w,))
            except Exception:  # noqa: BLE001
                pass

        # ============================================================ รายการไฟล์
        def add_dialog(self):
            if self.running:
                return
            from tkinter import filedialog
            pats = " ".join(f"*.{e}" for e in core.ALL_EXT)
            if not IS_MAC:
                pats += " " + " ".join(f"*.{e.upper()}" for e in core.ALL_EXT)
            ps = filedialog.askopenfilenames(title="เลือกไฟล์เสียงหรือวิดีโอ",
                                             filetypes=[("เสียงและวิดีโอ", pats), ("ทุกไฟล์", "*.*")])
            self.add_paths([Path(p) for p in ps])

        def _on_drop(self, e):
            self.drop.configure(border_color=BORDER)
            if self.running:
                return
            paths = []
            for p in self.tk.splitlist(e.data):
                p = Path(p)
                if p.is_dir():
                    paths += sorted(q for q in p.rglob("*") if q.suffix.lower().lstrip(".") in core.ALL_EXT)
                else:
                    paths.append(p)
            self.add_paths(paths)

        def add_paths(self, paths):
            have = {i.path for i in self.items}
            for p in paths:
                if p in have or not p.is_file():
                    continue
                it = Item(p)
                self.items.append(it)
                self._make_row(it)
                threading.Thread(target=self._probe, args=(it,), daemon=True).start()
            self._refresh_count()
            if self.items and self.sel is None:
                self.select(self.items[0])

        def _probe(self, it):
            d = core.probe_duration(it.path)
            self.q.put(("dur", it, d))

        def _make_row(self, it: Item):
            self.empty.grid_forget()
            F = self.F
            r = ctk.CTkFrame(self.list, fg_color=CARD2, corner_radius=12, border_width=2, border_color=CARD2)
            r.grid(row=len(self.items), column=0, sticky="ew", pady=4, padx=4)
            r.grid_columnconfigure(1, weight=1)
            kind = "🎬" if it.path.suffix.lower().lstrip(".") in core.VIDEO_EXT else "🎵"
            ic = ctk.CTkLabel(r, text=kind, font=ctk.CTkFont(size=20), width=36)
            ic.grid(row=0, column=0, rowspan=2, padx=(10, 4), pady=8)
            name = ctk.CTkLabel(r, text=it.path.name, font=F["bb"], text_color=TEXT, anchor="w")
            name.grid(row=0, column=1, sticky="ew", pady=(8, 0))
            sub = ctk.CTkLabel(r, text="—", font=F["s"], text_color=MUTED, anchor="w")
            sub.grid(row=1, column=1, sticky="ew")
            badge = ctk.CTkLabel(r, text="รอ", font=F["s"], text_color=MUTED, width=70)
            badge.grid(row=0, column=2, padx=6, pady=(8, 0))
            rm = ctk.CTkButton(r, text="✕", width=28, height=28, font=F["s"], fg_color="transparent",
                               text_color=MUTED, hover_color=BORDER, command=lambda: self.remove(it))
            rm.grid(row=0, column=3, padx=(0, 8), pady=(8, 0))
            pb = ctk.CTkProgressBar(r, height=4, progress_color=ACCENT, corner_radius=2)
            pb.set(0)
            pb.grid(row=2, column=0, columnspan=4, sticky="ew", padx=12, pady=(4, 10))
            it.row = {"frame": r, "name": name, "sub": sub, "badge": badge, "pb": pb, "rm": rm}
            for w in (r, ic, name, sub, badge):
                w.bind("<Button-1>", lambda e, i=it: self.select(i))

        def _update_row(self, it: Item):
            if not it.row:
                return
            col = {"wait": MUTED, "run": ACCENT, "done": OK, "error": ERR, "stop": WARN}[it.state]
            it.row["badge"].configure(text=it.status, text_color=col)
            it.row["sub"].configure(text=f"{human_dur(it.duration)}" + (
                f" · ถอดใช้ {human_dur(it.result.seconds)}" if it.result and it.result.seconds >= 1 else
                (" · ไม่ถึง 1 วินาที" if it.result else "")))
            it.row["pb"].set(it.progress)
            it.row["pb"].configure(progress_color=col)

        def remove(self, it):
            if self.running:
                return
            self.items.remove(it)
            it.row["frame"].destroy()
            if self.sel is it:
                self.sel = None
                self._show(None)
            self._regrid()

        def clear(self):
            if self.running:
                return
            for it in self.items:
                it.row["frame"].destroy()
            self.items.clear()
            self.sel = None
            self._show(None)
            self._regrid()

        def _regrid(self):
            for k, it in enumerate(self.items):
                it.row["frame"].grid(row=k + 1, column=0, sticky="ew", pady=4, padx=4)
            if not self.items:
                self.empty.grid(row=0, column=0, pady=30)
            self._refresh_count()

        def _refresh_count(self):
            n = len(self.items)
            tot = sum(i.duration for i in self.items if i.duration > 0)
            self.lbl_count.configure(text=f"รายการไฟล์ ({n})" + (f" · รวม {human_dur(tot)}" if tot else ""))

        def select(self, it):
            self.sel = it
            for i in self.items:
                if i.row:
                    i.row["frame"].configure(border_color=ACCENT if i is it else CARD2)
            self._show(it)

        def _show(self, it):
            self.txt.configure(state="normal")
            self.txt.delete("1.0", "end")
            if it is None:
                self.r_title.configure(text="ผลการถอดเสียง")
                self.r_meta.configure(text="เลือกไฟล์ในรายการเพื่อดูข้อความ")
            else:
                self.r_title.configure(text=it.path.name)
                if it.result:
                    r = it.result
                    chars = len(r.text.replace("\n", ""))
                    spd = f" · เร็วกว่าเวลาจริง {r.duration / r.seconds:.0f} เท่า" if r.seconds > 0 else ""
                    self.r_meta.configure(text=f"ความยาว {human_dur(r.duration)} · {chars:,} ตัวอักษร{spd}")
                    if self.view.get() == "ตามเวลา":
                        for a, _b, t in core.cues(r):
                            self.txt.insert("end", core.fmt_clock(a), ("ts", "cue"))
                            self.txt.insert("end", "\t" + t + "\n", "cue")
                    else:
                        for p in r.pieces:
                            self.txt.insert("end", p.text + "\n")
                    if not r.pieces:
                        self.txt.insert("end", "(ไม่พบเสียงพูดในไฟล์นี้)")
                    if it.state == "error" and it.error:
                        self.txt.insert("end", "\n⚠ " + it.error)
                elif it.state == "error":
                    self.r_meta.configure(text="ถอดเสียงไม่สำเร็จ")
                    self.txt.insert("end", it.error)
                else:
                    self.r_meta.configure(text=f"ความยาว {human_dur(it.duration)} · {it.status}")
            self.txt.configure(state="disabled")
            ok = bool(it and it.result and it.result.pieces)
            for b in self.act_btns:
                b.configure(state="normal" if ok else "disabled")
            r = it.result if it else None
            self.lbl_speed.configure(text=(f"ถอดเสียงความยาว {core.fmt_clock(r.duration)} เสร็จใน "
                                           f"{r.seconds:.1f} วินาที บนเครื่องนี้") if r and r.seconds > 0 else "")
            self.btn_open.configure(state="normal" if it and it.outputs else "disabled")

        def copy(self):
            if self.sel and self.sel.result:
                r = self.sel.result
                timed = self.view.get() == "ตามเวลา"
                s = core.timed_text(r) if timed else "\n".join(p.text for p in r.pieces)
                self.clipboard_clear()
                self.clipboard_append(s)
                self.status.configure(text="คัดลอกข้อความ" + ("ตามเวลา" if timed else "") + "แล้ว")

        def save_as(self, ext):
            if not (self.sel and self.sel.result):
                return
            from tkinter import filedialog, messagebox
            r = self.sel.result
            names = {"srt": "ซับไตเติล SRT", "vtt": "ซับไตเติล WebVTT", "txt": "ข้อความ", "docx": "Word"}
            init = self.sel.outputs[0].parent if self.sel.outputs else self.sel.path.parent
            p = filedialog.asksaveasfilename(title=f"บันทึกเป็น {names[ext]}", defaultextension=f".{ext}",
                                             initialdir=str(init), initialfile=f"{self.sel.path.stem}.{ext}",
                                             filetypes=[(names[ext], f"*.{ext}")])
            if not p:
                return
            out = Path(p)
            timed = self.view.get() == "ตามเวลา"
            try:
                if ext == "srt":
                    core.write_srt(r, out)
                elif ext == "vtt":
                    core.write_vtt(r, out)
                elif ext == "txt":
                    out.write_text((core.timed_text(r) if timed else r.text) + "\n", encoding="utf-8")
                else:
                    core.write_docx(r, out, stamps=timed)
            except Exception as e:  # noqa: BLE001
                messagebox.showerror("บันทึกไม่ได้", f"{out.name}\n\n{e}\n\nไฟล์อาจเปิดค้างอยู่ หรือไม่มีสิทธิ์เขียนโฟลเดอร์นี้")
                return
            if out not in self.sel.outputs:
                self.sel.outputs.append(out)
            self.btn_open.configure(state="normal")
            self.status.configure(text=f"บันทึกแล้ว: {out.name}")

        def open_folder(self):
            if self.sel and self.sel.outputs:
                open_path(self.sel.outputs[0].parent)

        def pick_dest(self):
            from tkinter import filedialog
            d = filedialog.askdirectory(title="เลือกโฟลเดอร์เก็บผล")
            if d:
                self.out_dir = Path(d)
                self.lbl_dest.configure(text=str(self.out_dir))
            else:
                self.out_dir = None
                self.lbl_dest.configure(text="โฟลเดอร์ \"ถอดเสียง\" ข้างไฟล์ต้นฉบับ")

        # ============================================================ งาน
        def _warm(self):
            try:
                t0 = time.time()
                self.tr = core.Transcriber()
                self.q.put(("ready", f"พร้อมใช้งาน · โหลดโมเดลใน {time.time() - t0:.1f} วินาที · ใช้ CPU "
                                     f"{self.tr.threads} เธรด"))
            except Exception as e:  # noqa: BLE001
                self.tr_err = f"โหลดโมเดลไม่ได้: {type(e).__name__}: {e}"
                self.q.put(("fatal", self.tr_err))

        def toggle(self):
            if self.running:
                self.stop_flag = True
                self.btn_run.configure(text="กำลังหยุด…", state="disabled")
                return
            todo = [i for i in self.items if i.state in ("wait", "error", "stop") and i.duration > -1]
            if not todo:
                if not self.items:
                    self.add_dialog()
                return
            fmts = {k for k, v in self.v_fmt.items() if v.get()}
            self.running, self.stop_flag = True, False
            self.btn_run.configure(text="■  หยุด", fg_color=("#9CA3AF", "#4B5563"), hover_color=("#6B7280", "#374151"))
            threading.Thread(target=self._work, args=(todo, fmts, self.v_stamp.get()), daemon=True).start()

        def _work(self, todo, fmts, stamps):
            while self.tr is None and not self.tr_err and not self.stop_flag:
                time.sleep(0.2)
            if self.tr is None:  # โหลดโมเดลไม่ได้ หรือกดหยุดระหว่างรอ
                for it in todo:
                    if self.tr_err:
                        it.state, it.status, it.error = "error", "ผิดพลาด", self.tr_err
                        self.q.put(("row", it))
                self.q.put(("finished", None))
                return
            # ชื่อไฟล์ผลซ้ำกัน (เช่น ประชุม.mp4 กับ ประชุม.m4a ในโฟลเดอร์เดียวกัน) -> เติมนามสกุลต้นฉบับ
            def dest_of(it):
                return self.out_dir or (it.path.parent / "ถอดเสียง")
            seen = {}
            for it in self.items:
                seen.setdefault((str(dest_of(it)), it.path.stem.lower()), []).append(it)
            total = len(todo)
            for k, it in enumerate(todo):
                if self.stop_flag:
                    break
                it.state, it.status, it.progress = "run", "กำลังถอด", 0.0
                self.q.put(("row", it))

                def prog(f, it=it, k=k):
                    it.progress = f
                    self.q.put(("prog", it, (k + f) / total))

                def stat(s, it=it):
                    self.q.put(("status", f"{it.path.name}: {s}"))
                try:
                    res = core.transcribe_file(self.tr, it.path, progress=prog, stop=lambda: self.stop_flag,
                                               status=stat)
                    it.result = res
                    if res.duration > 0:
                        it.duration = res.duration
                    dest = dest_of(it)
                    dup = len(seen.get((str(dest), it.path.stem.lower()), [])) > 1
                    stem = f"{it.path.stem}_{it.path.suffix.lstrip('.')}" if dup else it.path.stem
                    try:
                        it.outputs = core.save_outputs(res, dest, fmts, stamps, stem=stem) if fmts else []
                        it.state, it.status, it.progress = "done", "เสร็จ", 1.0
                    except Exception as e:  # noqa: BLE001  ถอดได้แล้วแต่บันทึกไม่ได้ (โฟลเดอร์ห้ามเขียน ฯลฯ)
                        it.state, it.status, it.progress = "error", "บันทึกไม่ได้", 1.0
                        it.error = f"บันทึกไฟล์ผลที่ {dest} ไม่ได้: {e}\nกด \"เปลี่ยน\" เพื่อเลือกที่เก็บอื่น " \
                                   f"หรือกดคัดลอกข้อความไปใช้ได้เลย"
                        self.q.put(("status", it.error.splitlines()[0]))
                except InterruptedError:
                    it.state, it.status, it.progress = "stop", "หยุด", 0.0
                except Exception as e:  # noqa: BLE001
                    it.state, it.status = "error", "ผิดพลาด"
                    it.error = f"{type(e).__name__}: {e}\n\n{traceback.format_exc()}"
                self.q.put(("row", it))
            self.q.put(("finished", None))

        def _poll(self):
            try:
                while True:
                    msg = self.q.get_nowait()
                    kind = msg[0]
                    if kind == "dur":
                        _, it, d = msg
                        it.duration = d
                        if d == -1:
                            it.state, it.status = "error", "ไม่มีเสียง"
                            it.error = "ไฟล์นี้ไม่มีแทร็กเสียง"
                        elif d <= -2:
                            it.state, it.status = "error", "เปิดไม่ได้"
                            it.error = "เปิดไฟล์นี้ไม่ได้ อาจไม่ใช่ไฟล์เสียง/วิดีโอ หรือไฟล์เสียหาย"
                        self._update_row(it)
                        self._refresh_count()
                        if it is self.sel:
                            self._show(it)
                    elif kind == "row":
                        it = msg[1]
                        self._update_row(it)
                        if it is self.sel or (it.state == "done" and (self.sel is None or self.sel.result is None)):
                            self.select(it)
                    elif kind == "prog":
                        _, it, overall = msg
                        it.row["pb"].set(it.progress)
                        self.pbar.set(overall)
                    elif kind == "status":
                        self.status.configure(text=msg[1])
                    elif kind == "ready":
                        self.status.configure(text=msg[1])
                    elif kind == "fatal":
                        self.status.configure(text=msg[1], text_color=ERR)
                    elif kind == "finished":
                        self.running = False
                        done = sum(1 for i in self.items if i.state == "done")
                        self.btn_run.configure(text="▶  เริ่มถอดเสียง", state="normal", fg_color=ACCENT,
                                               hover_color=ACCENT_HOVER)
                        self.pbar.set(1 if not self.stop_flag else self.pbar.get())
                        self.status.configure(text=("หยุดแล้ว" if self.stop_flag else "เสร็จทั้งหมด") +
                                              f" · ถอดสำเร็จ {done}/{len(self.items)} ไฟล์")
                        if self.sel:
                            self._show(self.sel)
            except queue.Empty:
                pass
            self.after(120, self._poll)

    app = App()
    app.mainloop()


# ---------------------------------------------------------------- ทดสอบตัวโปรแกรมที่แพ็กแล้ว (CI)
def selftest(out_dir: str) -> int:
    """สร้างไฟล์ทดสอบหลายชนิดด้วย FFmpeg (PyAV) แล้วถอดเสียงจริง เขียน PASS/FAIL ลง selftest.txt"""
    import numpy as np
    import av
    import asr_core as core

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rep, ok = [], True
    try:
        t0 = time.time()
        tr = core.Transcriber()
        rep.append(f"OK  model loaded in {time.time() - t0:.1f}s, threads={tr.threads}")
        # เสียงทดสอบ: ไฟล์เสียงพูดจริงจาก env (CI สร้างด้วย TTS) หรือเสียงสังเคราะห์
        speech = os.environ.get("ARUNLAB_ASR_SPEECH")
        if speech and Path(speech).exists():
            x = core.load_audio(speech)
        else:
            t = np.arange(int(core.SR * 6)) / core.SR
            x = (0.2 * np.sin(2 * np.pi * 220 * t) * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.float32)
        # เขียนเป็นหลายรูปแบบ (เสียงและวิดีโอ) แล้วอ่านกลับ
        made = []
        for ext, vcodec, acodec in (("m4a", None, "aac"), ("mp3", None, "libmp3lame"), ("mp4", "mpeg4", "aac"),
                                    ("mkv", "mpeg4", "libopus"), ("wav", None, "pcm_s16le")):
            p = out / f"test.{ext}"
            try:
                with av.open(str(p), "w") as c:
                    a = c.add_stream(acodec, rate=core.SR if acodec != "libopus" else 48000)
                    a.layout = "mono"
                    v = None
                    if vcodec:
                        v = c.add_stream(vcodec, rate=10)
                        v.width, v.height, v.pix_fmt = 160, 120, "yuv420p"
                    rate = a.rate
                    y = x if rate == core.SR else np.interp(np.arange(int(len(x) * rate / core.SR)) * core.SR / rate,
                                                            np.arange(len(x)), x).astype(np.float32)
                    pcm = (np.clip(y, -1, 1) * 32767).astype(np.int16)
                    fr = av.AudioFrame.from_ndarray(pcm[None, :], format="s16", layout="mono")
                    fr.sample_rate = rate
                    for pkt in a.encode(fr):
                        c.mux(pkt)
                    for pkt in a.encode(None):
                        c.mux(pkt)
                    if v is not None:
                        for i in range(int(len(x) / core.SR * 10)):
                            img = np.full((120, 160, 3), (i * 5) % 255, dtype=np.uint8)
                            for pkt in v.encode(av.VideoFrame.from_ndarray(img, format="rgb24")):
                                c.mux(pkt)
                        for pkt in v.encode(None):
                            c.mux(pkt)
                made.append(p)
            except Exception as e:  # noqa: BLE001
                rep.append(f"INFO cannot encode {ext} on this build: {type(e).__name__}: {e}")
        if len(made) < 3:
            ok = False
            rep.append(f"MISS encoded only {[m.name for m in made]}")
        texts = {}
        for p in made:
            r = core.transcribe_file(tr, p)
            texts[p.suffix] = r.text
            outs = core.save_outputs(r, out / "out", {"docx", "txt", "srt", "vtt"})
            tt = core.timed_text(r)  # มุมมอง "ตามเวลา": ทุกบรรทัดต้องขึ้นต้นด้วยเวลา และเวลาเรียงขึ้น
            secs = [sum(int(v) * 60 ** i for i, v in enumerate(reversed(ln.split("\t")[0].split(":"))))
                    for ln in tt.splitlines()]
            good_tt = (not r.pieces) or (bool(tt) and all("\t" in ln for ln in tt.splitlines())
                                         and secs == sorted(secs))
            good = abs(r.duration - len(x) / core.SR) < 1.0 and len(outs) == 4 and good_tt
            ok &= good
            rep.append(f"{'OK ' if good else 'MISS'} {p.name}: dur={r.duration:.1f}s pieces={len(r.pieces)} "
                       f"text={r.text[:80]!r} outputs={[o.name for o in outs]} in {r.seconds:.2f}s")
        if speech:
            wav_text = texts.get(".wav", "")
            want = os.environ.get("ARUNLAB_ASR_EXPECT", "")
            hit = bool(wav_text.strip()) and (not want or all(w in wav_text.replace(" ", "") for w in want.split(",")))
            ok &= hit
            rep.append(f"{'OK ' if hit else 'MISS'} speech: {wav_text!r} expect {want!r}")
            srt = (out / "out" / "test.srt").read_text(encoding="utf-8")
            rep.append("INFO srt:\n" + srt)
    except Exception as e:  # noqa: BLE001
        ok = False
        rep.append(f"ERROR {type(e).__name__}: {e}\n{traceback.format_exc()}")
    rep.append("PASS" if ok else "FAIL")
    (out / "selftest.txt").write_text("\n".join(rep), encoding="utf-8")
    print("\n".join(rep))
    return 0 if ok else 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    if os.environ.get("ARUNLAB_ASR_SELFTEST"):
        sys.exit(selftest(os.environ["ARUNLAB_ASR_SELFTEST"]))
    main()
