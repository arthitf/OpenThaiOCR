# -*- coding: utf-8 -*-
"""แกนของโปรแกรมถอดเสียง: อ่านไฟล์เสียง/วิดีโอทุกชนิด (FFmpeg ผ่าน PyAV) -> 16 kHz mono
-> ตัดตามช่วงเงียบ -> OpenThai2.1 ASR Edge (ONNX Runtime) -> ข้อความพร้อมเวลา -> Word / txt / srt / vtt

โมเดล: OpenThai2.1 ASR Edge โดย iApp Technology (OpenThai Community License 1.0) ดู model/LICENSE
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SR = 16000
FRAME_S = 0.08          # โมเดลให้ 1 เฟรมทุก 80 ms
PIECE_MAX_S = 28.0      # ชิ้นเสียงยาวสุดต่อการถอด 1 ครั้ง (ตามที่ iApp ใช้วัดผล)

AUDIO_EXT = ["mp3", "wav", "m4a", "aac", "flac", "ogg", "oga", "opus", "wma", "amr", "aiff", "aif", "caf",
             "ac3", "mka", "3ga", "weba", "mp2"]
VIDEO_EXT = ["mp4", "mov", "mkv", "avi", "webm", "wmv", "flv", "m4v", "mpg", "mpeg", "ts", "mts", "m2ts",
             "3gp", "3g2", "vob", "ogv", "f4v", "asf", "rm", "rmvb", "dv"]
ALL_EXT = AUDIO_EXT + VIDEO_EXT


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def model_dir() -> Path:
    for d in (resource_dir() / "model", Path(__file__).resolve().parent / "model"):
        if (d / "encoder.onnx").exists():
            return d
    return resource_dir() / "model"


# ---------------------------------------------------------------- อ่านไฟล์
def probe_duration(path: str | Path) -> float:
    """ความยาวเสียง (วินาที) อ่านจาก container โดยไม่ถอดรหัสทั้งไฟล์ (0 ถ้าไม่รู้)"""
    import av
    try:
        with av.open(str(path)) as c:
            a = next((s for s in c.streams if s.type == "audio"), None)
            if a is None:
                return -1.0
            if a.duration and a.time_base:
                return float(a.duration * a.time_base)
            if c.duration:
                return c.duration / 1_000_000
    except Exception:  # noqa: BLE001
        return -2.0
    return 0.0


def load_audio(path: str | Path, progress=None, stop=lambda: False) -> np.ndarray:
    """ถอดรหัสเสียงแทร็กแรกของไฟล์ใดก็ได้ที่ FFmpeg เปิดได้ -> float32 mono 16 kHz
    - ไฟล์เสีย/บันทึกค้างกลางคัน: ข้ามแพ็กเก็ตที่เสีย อ่านส่วนที่เหลือต่อ
    - เขียนลงอาร์เรย์ที่จองไว้ (ไม่ต่อ list แล้ว concatenate) หน่วยความจำไม่พองเป็น 2 เท่ากับไฟล์ยาว"""
    import av
    total = probe_duration(path)
    buf = np.empty(int(max(total, 60) * SR * 1.05) + SR, dtype=np.float32)
    got, bad, ok_frames = 0, 0, 0

    def put(a):
        nonlocal buf, got
        if got + len(a) > len(buf):
            nb = np.empty(max(len(buf) * 3 // 2, got + len(a) + SR * 60), dtype=np.float32)
            nb[:got] = buf[:got]
            buf = nb
        buf[got:got + len(a)] = a
        got += len(a)

    with av.open(str(path)) as c:
        streams = [s for s in c.streams if s.type == "audio"]
        if not streams:
            raise ValueError("ไฟล์นี้ไม่มีเสียง")
        st = streams[0]
        st.thread_type = "AUTO"
        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
        n = 0
        try:
            for packet in c.demux(st):
                try:
                    frames = packet.decode()
                except (av.error.FFmpegError, ValueError):
                    bad += 1
                    continue
                for frame in frames:
                    try:
                        out = rs.resample(frame)
                    except ValueError:  # รูปแบบเสียงเปลี่ยนกลางไฟล์ -> สร้างตัวแปลงใหม่
                        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
                        out = rs.resample(frame)
                    for f in out:
                        put(f.to_ndarray().reshape(-1))
                    ok_frames += 1
                n += 1
                if n % 400 == 0:
                    if stop():
                        raise InterruptedError
                    if progress and total > 0:
                        progress(min(1.0, got / SR / total))
        except (av.error.FFmpegError, EOFError) as e:  # ไฟล์ขาดท้าย: เก็บเท่าที่อ่านได้
            bad += 1
            if not ok_frames:
                raise ValueError(f"อ่านเสียงจากไฟล์ไม่ได้: {e}") from e
        try:
            for f in rs.resample(None):
                put(f.to_ndarray().reshape(-1))
        except Exception:  # noqa: BLE001
            pass
    if got == 0:
        raise ValueError("อ่านเสียงจากไฟล์ไม่ได้ (ไม่มีข้อมูลเสียง)")
    x = buf[:got]
    peak = float(np.abs(x).max())
    if peak > 1.0:
        x /= peak
    load_audio.bad_packets = bad
    return x


# ---------------------------------------------------------------- ตัดเสียงตามช่วงเงียบ
def split_pieces(x: np.ndarray, max_s: float = PIECE_MAX_S) -> list[tuple[int, int]]:
    """แบ่งเสียงเป็นชิ้นยาวไม่เกิน max_s วินาที ตัดกลางช่วงเงียบที่ยาวที่สุด และตัดช่วงเงียบล้วนทิ้ง
    คืน [(เริ่ม, จบ)] เป็นตำแหน่ง sample"""
    n_samples = len(x)
    if n_samples == 0:
        return []
    hop = int(0.01 * SR)
    win = hop
    n = max(n_samples // hop, 1)
    # พลังงานทีละบล็อก 10 ms (คำนวณเป็นท่อน ๆ ใช้หน่วยความจำคงที่) แล้วเฉลี่ยเลื่อน 3 บล็อก (~30 ms)
    e2 = np.empty(n, dtype=np.float64)
    step = 200_000
    for k in range(0, n, step):
        blk = x[k * hop:min(n, k + step) * hop]
        if len(blk) < hop:
            e2[k:] = float(np.mean(blk.astype(np.float64) ** 2)) if len(blk) else 0.0
            break
        m = len(blk) // hop
        e2[k:k + m] = np.mean(np.square(blk[:m * hop].reshape(m, hop), dtype=np.float64), axis=1)
    if n >= 3:
        e2 = np.convolve(e2, np.ones(3) / 3, mode="same")
    db = 10 * np.log10(e2 + 1e-12)
    thr = max(np.percentile(db, 10) + 8.0, np.percentile(db, 95) - 35.0)
    quiet = db < thr
    min_s = max_s * 0.5
    cuts, t0 = [0], 0
    while (n - t0) * 0.01 > max_s:
        lo, hi = t0 + int(min_s * 100), min(n, t0 + int(max_s * 100))
        best, best_len = None, 0
        seg = quiet[lo:hi].astype(np.int8)
        if seg.any():
            d = np.diff(np.concatenate(([0], seg, [0])))
            starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
            k = int(np.argmax(ends - starts))
            best_len = int(ends[k] - starts[k])
            best = lo + int(starts[k]) + best_len // 2
        if best is None or best_len < 15:
            sm = np.convolve(db[lo:hi], np.ones(20) / 20, mode="valid")
            best = lo + int(sm.argmin()) + 10 if len(sm) else hi
        cuts.append(best)
        t0 = best
    cuts.append(n)
    out = []
    for a, b in zip(cuts, cuts[1:]):
        # ตัดเงียบหัว/ท้ายชิ้น เหลือขอบไว้ 0.2 วินาที; ชิ้นที่เงียบทั้งชิ้นข้ามไป
        loud = np.nonzero(~quiet[a:b])[0]
        if len(loud) < 15:  # เสียงดังรวมกันไม่ถึง 0.15 วินาที
            continue
        s = max(a, a + int(loud[0]) - 20)
        t = min(b, a + int(loud[-1]) + 20)
        out.append((s * hop, min(n_samples, t * hop + win)))
    return out


# ---------------------------------------------------------------- โมเดล
@dataclass
class Piece:
    start: float            # วินาที
    end: float
    text: str
    words: list[tuple[float, str, bool]] = field(default_factory=list)  # (เวลาเริ่ม, ข้อความ, มีช่องว่างนำหน้า)


class Transcriber:
    """ห่อ EdgeASR ของ iApp (onnx/edge_onnx.py) และเพิ่มเวลาให้ทุกคำ (จากตำแหน่งเฟรมของตัวถอดรหัส TDT)"""

    _lock = threading.Lock()

    def __init__(self, mdir: str | Path | None = None, threads: int | None = None):
        mdir = str(mdir or model_dir())
        if mdir not in sys.path:
            sys.path.insert(0, mdir)
        from edge_onnx import EdgeASR
        threads = threads or max(1, min(8, (os.cpu_count() or 2)))
        self.m = EdgeASR(mdir, head="tdt", threads=threads)
        self.threads = threads

    def _decode(self, audio: np.ndarray) -> tuple[list[int], list[int]]:
        """ถอดรหัสแบบ greedy เหมือน EdgeASR.transcribe ทุกขั้นตอน แต่จดเฟรมของแต่ละโทเคนไว้ด้วย"""
        m = self.m
        feats = m.fe(audio)
        length = np.array([feats.shape[2]], dtype=np.int64)
        enc, enc_len = m.enc.run(None, {"audio_signal": feats, "length": length})
        T = int(enc_len[0])
        H = m.meta["pred_hidden"]
        nd = len(m.durations)
        h = np.zeros((m.meta["pred_layers"], 1, H), dtype=np.float32)
        c = np.zeros_like(h)
        tok = np.array([[m.blank]], dtype=np.int32)
        one = np.array([1], dtype=np.int32)
        out, frames, t = [], [], 0
        while t < T:
            f = enc[:, :, t:t + 1]
            added = 0
            while added < m.max_symbols:
                logits, _, h2, c2 = m.dec.run(None, {"encoder_outputs": f, "targets": tok, "target_length": one,
                                                     "input_states_1": h, "input_states_2": c})
                v = logits[0, 0, 0]
                k = int(v[:-nd].argmax())
                skip = m.durations[int(v[-nd:].argmax())]
                if k != m.blank:
                    out.append(k)
                    frames.append(t)
                    h, c = h2, c2
                    tok = np.array([[k]], dtype=np.int32)
                elif skip == 0:
                    added = m.max_symbols
                    break
                added += 1
                t += skip
                if skip != 0:
                    break
            if added == m.max_symbols:
                t += 1
        return out, frames

    def piece(self, audio: np.ndarray, offset_s: float) -> Piece:
        with self._lock:
            ids, frames = self._decode(audio)
        return build_piece(self.m.sp, ids, frames, offset_s, offset_s + len(audio) / SR)


PAUSE_S = 0.4        # ช่วงห่างระหว่างโทเคนที่ถือว่าเป็นการเว้นจังหวะพูด -> ใส่ช่องว่าง
CHUNK_MAX_S = 3.5    # วลียาวกว่านี้ถูกแบ่งย่อย (ใช้ทำซับไตเติล)
CHUNK_MAX_CH = 30


def build_piece(sp, ids, frames, start: float, end: float) -> Piece:
    """โมเดลไม่ใส่ช่องว่าง/วรรคตอน: แบ่งวลีจากจังหวะหยุดพูด (เวลาของโทเคน) แล้วเว้นวรรคระหว่างวลี
    words = วลีย่อยไม่เกิน ~3.5 วินาที พร้อมเวลาเริ่ม (ใช้แบ่งบรรทัดซับไตเติล)"""
    if not ids:
        return Piece(start, end, "", [])
    times = [start + f * FRAME_S for f in frames]
    phrases, cur = [], [0]
    for k in range(1, len(ids)):
        if times[k] - times[k - 1] >= PAUSE_S:
            phrases.append(cur)
            cur = []
        cur.append(k)
    phrases.append(cur)
    words: list[tuple[float, str, bool]] = []
    texts = []
    for ph in phrases:
        texts.append(sp.decode([ids[k] for k in ph]).strip())
        sub, first = [ph[0]], True
        for k in ph[1:]:
            seg = sp.decode([ids[j] for j in sub])
            if times[k] - times[sub[0]] >= CHUNK_MAX_S or len(seg) >= CHUNK_MAX_CH:
                words.append((times[sub[0]], seg.strip(), first))
                sub, first = [], False
            sub.append(k)
        words.append((times[sub[0]], sp.decode([ids[j] for j in sub]).strip(), first))
    text = " ".join(t for t in texts if t)
    return Piece(start, end, text, [w for w in words if w[1]])


@dataclass
class Result:
    path: Path
    duration: float
    pieces: list[Piece]
    seconds: float = 0.0   # เวลาที่ใช้ถอด

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.pieces if p.text)


def transcribe_file(tr: Transcriber, path: Path, progress=None, stop=lambda: False, status=None) -> Result:
    """progress(fraction 0-1) ; status(ข้อความ)"""
    import time
    t0 = time.perf_counter()
    if status:
        status("กำลังอ่านไฟล์…")
    x = load_audio(path, progress=(lambda f: progress(0.1 * f)) if progress else None, stop=stop)
    dur = len(x) / SR
    spans = split_pieces(x)
    pieces: list[Piece] = []
    if status:
        status("กำลังถอดเสียง…")
    for i, (a, b) in enumerate(spans):
        if stop():
            raise InterruptedError
        p = tr.piece(x[a:b], a / SR)
        if p.text:
            pieces.append(p)
        if progress:
            progress(0.1 + 0.9 * (i + 1) / max(1, len(spans)))
    return Result(Path(path), dur, pieces, time.perf_counter() - t0)


# ---------------------------------------------------------------- เขียนผล
def fmt_ts(s: float, srt: bool = False, short: bool = False) -> str:
    s = max(0.0, s)
    h, rem = divmod(int(s), 3600)
    m, sec = divmod(rem, 60)
    ms = int(round((s - int(s)) * 1000))
    if ms == 1000:
        ms = 999
    if srt:
        return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"
    if short and h == 0:
        return f"{m:02d}:{sec:02d}"
    return f"{h:02d}:{m:02d}:{sec:02d}"


def fmt_clock(s: float) -> str:
    """เวลาแบบสั้นสำหรับแสดงบนจอ: 0:02, 12:45, 1:02:03"""
    s = max(0, int(s))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def timed_text(res: Result) -> str:
    """ข้อความตามเวลา (บรรทัดละช่วงสั้น ๆ แบบซับไตเติล) สำหรับคัดลอก/บันทึก"""
    return "\n".join(f"{fmt_clock(a)}\t{t}" for a, _b, t in cues(res))


def cues(res: Result, max_s: float = 6.0, max_chars: int = 42) -> list[tuple[float, float, str]]:
    """แบ่งเป็นบรรทัดซับไตเติล: ไม่เกิน max_s วินาที / max_chars ตัวอักษร ตัดที่รอยต่อวลี"""
    out = []
    for p in res.pieces:
        words = p.words or [(p.start, p.text, False)]
        ends = [words[k + 1][0] for k in range(len(words) - 1)] + [p.end]
        cur, t0 = [], None
        for w, e in zip(words, ends):
            if cur and (e - t0 > max_s or len(_join_words(cur + [w])) > max_chars):
                out.append([t0, w[0], _join_words(cur)])
                cur, t0 = [], None
            if t0 is None:
                t0 = w[0]
            cur.append(w)
        if cur:
            out.append([t0, p.end, _join_words(cur)])
    fixed = []
    for i, (a, b, s) in enumerate(out):
        b = max(b, a + 0.5)
        if i + 1 < len(out):
            b = min(b, out[i + 1][0])  # ไม่ให้ซ้อนบรรทัดถัดไป
        fixed.append((a, max(b, a + 0.05), s))
    return fixed


def _join_words(parts) -> str:
    """ต่อวลีย่อยเป็นบรรทัด เว้นวรรคเฉพาะตรงที่เป็นจังหวะหยุดพูด"""
    out = ""
    for k, w in enumerate(parts):
        t, sep = (w[1], w[2] if len(w) > 2 else True) if isinstance(w, tuple) else (w, True)
        out += (" " if (k and sep) else "") + t
    return out


def write_txt(res: Result, out: Path, stamps: bool = True):
    lines = []
    for p in res.pieces:
        lines.append(f"[{fmt_ts(p.start)}] {p.text}" if stamps else p.text)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")


def write_srt(res: Result, out: Path):
    parts = []
    for i, (a, b, s) in enumerate(cues(res), 1):
        parts.append(f"{i}\n{fmt_ts(a, srt=True)} --> {fmt_ts(b, srt=True)}\n{s}\n")
    out.write_text("\n".join(parts), encoding="utf-8")


def write_vtt(res: Result, out: Path):
    parts = ["WEBVTT\n"]
    for a, b, s in cues(res):
        parts.append(f"{fmt_ts(a, srt=True).replace(',', '.')} --> {fmt_ts(b, srt=True).replace(',', '.')}\n{s}\n")
    out.write_text("\n".join(parts), encoding="utf-8")


_XML_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def write_docx(res: Result, out: Path, stamps: bool = True):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin, sec.right_margin = Cm(3), Cm(2)
    sec.top_margin, sec.bottom_margin = Cm(2.5), Cm(2)

    def font(run, size=16, bold=False, color=None):
        run.font.name = "TH Sarabun New"
        run.font.size = Pt(size)
        run.bold = bold
        rpr = run._element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = rpr.makeelement(qn("w:rFonts"), {})
            rpr.insert(0, rf)
        for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(k), "TH Sarabun New")
        for tag in ("w:szCs",):
            e = rpr.find(qn(tag))
            if e is None:
                e = rpr.makeelement(qn(tag), {})
                rpr.append(e)
            e.set(qn("w:val"), str(int(size * 2)))
        if bold:
            b = rpr.find(qn("w:bCs"))
            if b is None:
                rpr.append(rpr.makeelement(qn("w:bCs"), {}))
        lang = rpr.find(qn("w:lang"))
        if lang is None:
            lang = rpr.makeelement(qn("w:lang"), {})
            rpr.append(lang)
        lang.set(qn("w:bidi"), "th-TH")
        if color:
            run.font.color.rgb = RGBColor.from_string(color)

    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font(t.add_run("บันทึกถอดเสียง"), 20, True)
    info = doc.add_paragraph()
    font(info.add_run(f"ไฟล์: {_XML_BAD.sub('', res.path.name)}\n"), 14, color="555555")
    font(info.add_run(f"ความยาว: {fmt_ts(res.duration)}   ถอดเมื่อ: "
                      f"{_dt.datetime.now().strftime('%d/%m/')}{_dt.datetime.now().year + 543} "
                      f"{_dt.datetime.now().strftime('%H:%M')} น."), 14, color="555555")
    for p in res.pieces:
        para = doc.add_paragraph()
        para.paragraph_format.space_after = Pt(4)
        if stamps:
            font(para.add_run(f"[{fmt_ts(p.start)}]  "), 14, color="1F6FB2")
        font(para.add_run(_XML_BAD.sub("", p.text)), 16)
    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(12)
    font(note.add_run("ถอดเสียงอัตโนมัติด้วย OpenThai2.1 ASR Edge (iApp Technology) — ควรตรวจทานก่อนนำไปใช้"),
         12, color="888888")
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0, tzinfo=None)
    cp = doc.core_properties
    cp.created = now
    cp.modified = now
    cp.author = cp.last_modified_by = "OpenThai Transcribe"
    cp.title = _XML_BAD.sub("", res.path.stem)[:250]
    cp.revision = 1
    doc.save(out)


WRITERS = {"docx": ("Word", ".docx"), "txt": ("ข้อความ", ".txt"), "srt": ("ซับไตเติล", ".srt"),
           "vtt": ("WebVTT", ".vtt")}


def save_outputs(res: Result, dest: Path, formats: set[str], stamps: bool = True,
                 stem: str | None = None) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    stem = stem or res.path.stem
    made = []
    for f in ("docx", "txt", "srt", "vtt"):
        if f not in formats:
            continue
        out = dest / f"{stem}{WRITERS[f][1]}"
        for k in range(2, 50):
            try:
                if f == "docx":
                    write_docx(res, out, stamps)
                elif f == "txt":
                    write_txt(res, out, stamps)
                elif f == "srt":
                    write_srt(res, out)
                else:
                    write_vtt(res, out)
                made.append(out)
                break
            except PermissionError:  # ไฟล์เปิดค้างอยู่ใน Word ฯลฯ
                out = dest / f"{stem} ({k}){WRITERS[f][1]}"
    return made
