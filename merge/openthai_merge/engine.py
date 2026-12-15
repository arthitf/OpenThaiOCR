"""แกนประมวลผล: โหลดไฟล์ ปรับ key จับคู่ และบันทึกผล (ไม่มีส่วน GUI ทดสอบได้ตรง ๆ)

หลักการ:
- อ่านทุกเซลล์เป็น "ข้อความ" เสมอ เพื่อไม่ให้ 0 นำหน้า / เลข 13 หลักเพี้ยนตอนอ่าน
- ปรับ key ในคอลัมน์ซ่อน __k0, __k1 ... ข้อมูลต้นฉบับไม่ถูกแก้
- key ว่างไม่ถูกนับว่าตรงกัน (null ไม่จับคู่กับ null)
"""
from __future__ import annotations

import csv
import datetime as _dt
import os
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import polars as pl

EXCEL_MAX_ROWS = 1_048_576

# ---------------------------------------------------------------- ข้อผิดพลาด


class MergeError(Exception):
    """ข้อผิดพลาดที่แสดงให้ผู้ใช้อ่านได้ (ภาษาไทย)"""


class Cancelled(MergeError):
    """ผู้ใช้กดยกเลิก"""


EXCEL_CELLS_PER_SEC = 150_000   # ความเร็วเขียน xlsx โดยประมาณ (วัดจริง ~160k–180k ช่อง/วินาที)


def excel_sheets(res: "MergeResult") -> list[tuple[str, "pl.DataFrame"]]:
    sheets = [("ผลลัพธ์", res.result)]
    if res.mismatch is not None and res.mismatch.height:
        sheets.append(("ค่าไม่ตรงกัน", res.mismatch))
    if res.only_a.height and res.result is not res.only_a:
        sheets.append(("ไม่พบใน B", res.only_a))
    if res.only_b.height and res.result is not res.only_b:
        sheets.append(("ไม่พบใน A", res.only_b))
    if res.dups_b is not None and res.dups_b.height:
        sheets.append(("key ซ้ำใน B", res.dups_b))
    if res.dups_a is not None and res.dups_a.height:
        sheets.append(("key ซ้ำใน A", res.dups_a))
    return sheets


def estimate_excel_seconds(res: "MergeResult") -> float:
    cells = sum((df.height + 1) * max(df.width, 1) for _, df in excel_sheets(res))
    return cells / EXCEL_CELLS_PER_SEC


def excel_too_big(res: "MergeResult") -> str | None:
    for name, df in excel_sheets(res):
        if df.height + 1 > EXCEL_MAX_ROWS:
            return name
    return None


# ---------------------------------------------------------------- ชนิด key / join

KEY_TYPES = {
    "digits": "เลขบัตร / รหัส",
    "number": "จำนวนเงิน",
    "date": "วันที่",
    "name": "ชื่อคน",
    "text": "ข้อความ",
    "exact": "ตรงตัวทุกอักขระ",
    "date_range": "วันที่อยู่ในช่วงของ B",
    "fuzzy": "ชื่อใกล้เคียง (fuzzy)",
}
SPECIAL_KINDS = ("date_range", "fuzzy")   # + "date" ที่ตั้ง ±วัน — ใช้ได้ครั้งละ 1 key
MAX_PAIRS = 30_000_000                     # กันหน่วยความจำเต็มเมื่อ key ซ้ำมาก
SCORE_COL = "คะแนนความเหมือน"

DUP_MODES = {
    "all": "ใช้ทุกแถว (ทำซ้ำแถว A)",
    "first": "ใช้แถวแรกที่พบ",
    "last": "ใช้แถวสุดท้ายที่พบ",
    "concat": "รวมค่าในช่องเดียว (คั่นด้วย ,)",
    "sum": "สรุปยอด (ตัวเลขรวมกัน ข้อความรวมในช่องเดียว)",
}
COUNT_COL = "จำนวนที่พบใน B"

JOIN_TYPES = {
    "left": "เก็บทุกแถวของ A แล้วเติมข้อมูลจาก B (เหมือน VLOOKUP)",
    "inner": "เฉพาะแถวที่พบทั้งใน A และ B",
    "full": "ทุกแถวจากทั้ง A และ B",
    "anti_a": "แถวใน A ที่ไม่พบใน B",
    "anti_b": "แถวใน B ที่ไม่พบใน A",
}

STATUS_COL = "สถานะการจับคู่"
ST_MATCH = "ตรงกัน"
ST_NOT_IN_B = "ไม่พบใน B"
ST_NOT_IN_A = "ไม่พบใน A"


@dataclass
class KeyPair:
    col_a: str
    col_b: str
    kind: str = "digits"   # ดู KEY_TYPES
    width: int = 0         # digits: 0 = ตัด 0 นำหน้า, >0 = เติม 0 ให้ครบ N หลัก
    tolerance: int = 0     # date: ยอมให้วันที่ต่างกันได้ ±N วัน
    col_b2: str | None = None   # date_range: คอลัมน์วันสิ้นสุดใน B (col_b = วันเริ่ม)
    threshold: int = 85    # fuzzy: คะแนนความเหมือนขั้นต่ำ 0–100

    def is_special(self) -> bool:
        return self.kind in SPECIAL_KINDS or (self.kind == "date" and self.tolerance > 0)


@dataclass
class MergeSettings:
    pairs: list[KeyPair]
    how: str = "left"
    b_columns: list[str] | None = None   # None = ทุกคอลัมน์ที่ไม่ใช่ key
    show_keys: bool = False               # แสดงคอลัมน์ key ที่ปรับแล้วในผลลัพธ์
    dup_mode: str = "all"                 # all | first | last | concat  (เมื่อ key ใน B ซ้ำ)
    targets: dict[str, str] = field(default_factory=dict)  # คอลัมน์ B -> ใส่ลงคอลัมน์เดิมของ A
    overwrite: bool = False               # False = เติมเฉพาะช่องที่ว่าง
    add_count: bool = False               # เพิ่มคอลัมน์จำนวนแถวที่พบใน B
    compares: dict[str, str] = field(default_factory=dict)  # คอลัมน์ B -> คอลัมน์ A ที่จะเทียบค่า


@dataclass
class MergeResult:
    result: pl.DataFrame
    only_a: pl.DataFrame
    only_b: pl.DataFrame
    stats: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    examples: list[tuple[str, str, str]] = field(default_factory=list)  # (คอลัมน์, เดิม, หลังปรับ)
    status_col: str = STATUS_COL
    fill_mask: pl.DataFrame | None = None   # ช่องที่ถูกเติม/เขียนทับ (True) เรียงตรงกับ result
    dups_a: pl.DataFrame | None = None
    dups_b: pl.DataFrame | None = None
    mismatch: pl.DataFrame | None = None     # แถวที่ค่าไม่ตรงกัน (ชีต "ค่าไม่ตรงกัน")
    mismatch_mask: pl.DataFrame | None = None  # ช่องผลเทียบที่ไม่ตรง (True) เรียงตรงกับ result


# ---------------------------------------------------------------- โหลดไฟล์

EXCEL_EXT = {".xlsx", ".xlsm", ".xlsb", ".xls", ".ods"}
CSV_EXT = {".csv", ".txt", ".tsv"}


def file_kind(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in EXCEL_EXT:
        return "excel"
    if ext in CSV_EXT:
        return "csv"
    raise MergeError(f"ไม่รองรับไฟล์ชนิด {ext or '(ไม่มีนามสกุล)'} — ใช้ได้: xlsx, xls, xlsb, xlsm, ods, csv, txt")


def list_sheets(path: str) -> list[str]:
    if file_kind(path) != "excel":
        return []
    import fastexcel
    try:
        return list(fastexcel.read_excel(path).sheet_names)
    except FileNotFoundError:
        raise MergeError(f"ไม่พบไฟล์: {path}")
    except PermissionError:
        raise MergeError("เปิดไฟล์ไม่ได้ (ไม่มีสิทธิ์ หรือไฟล์ถูกล็อก)")
    except Exception as e:  # ไฟล์เสีย / มีรหัสผ่าน
        raise MergeError(f"อ่านไฟล์ Excel ไม่ได้ — ไฟล์อาจเสีย ตั้งรหัสผ่าน หรือไม่ใช่ Excel จริง\n({type(e).__name__}: {e})")


def _excel_col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _clean_headers(names: list[str]) -> list[str]:
    out, seen = [], {}
    for i, n in enumerate(names):
        n = (n or "").strip()
        if not n or n.startswith("__UNNAMED__"):
            n = f"คอลัมน์ {_excel_col_letter(i)}"
        base, k = n, 2
        while n in seen:
            n = f"{base}_{k}"
            k += 1
        seen[n] = 1
        out.append(n)
    return out


def _decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp874"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _sniff_sep(sample: str, ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    try:
        return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in ",\t;|"}
        return max(counts, key=counts.get) if max(counts.values()) else ","


def load_table(path: str, sheet: str | None = None, header_row: int = 1) -> pl.DataFrame:
    """อ่านตารางเป็นข้อความทั้งหมด header_row นับจาก 1 (แถวบนสุดของ sheet)"""
    if not os.path.isfile(path):
        raise MergeError(f"ไม่พบไฟล์: {path}")
    if os.path.getsize(path) == 0:
        raise MergeError("ไฟล์ว่าง (0 ไบต์)")
    header_row = max(1, int(header_row))
    kind = file_kind(path)
    try:
        if kind == "excel":
            import fastexcel
            reader = fastexcel.read_excel(path)
            target = sheet if sheet is not None else 0
            if isinstance(target, str) and target not in reader.sheet_names:
                raise MergeError(f"ไม่พบชีต '{target}' ในไฟล์")
            df = reader.load_sheet(target, header_row=header_row - 1, dtypes="string").to_polars()
        else:
            with open(path, "rb") as f:
                text = _decode_bytes(f.read())
            ext = os.path.splitext(path)[1].lower()
            # ข้ามบรรทัดก่อนหัวตาราง — แยกด้วย \n เท่านั้น (splitlines จะตัดอักขระพิเศษในข้อมูลด้วย)
            pos = 0
            for _ in range(header_row - 1):
                nxt = text.find("\n", pos)
                if nxt < 0:
                    pos = len(text)
                    break
                pos = nxt + 1
            body = text[pos:]
            del text
            if not body.strip():
                raise MergeError("ไม่พบข้อมูลตั้งแต่แถวหัวตารางที่เลือก")
            sep = _sniff_sep(body[:65536], ext)
            raw = pl.read_csv(body.encode("utf-8"), separator=sep, infer_schema=False,
                              truncate_ragged_lines=True, has_header=False, quote_char='"')
            del body
            if raw.height == 0:
                raise MergeError("ไม่พบข้อมูลตั้งแต่แถวหัวตารางที่เลือก")
            head = [v if v is not None else "" for v in raw.row(0)]
            df = raw.slice(1)
            df.columns = [f"__c{i}" for i in range(df.width)]
            df.columns = _clean_headers(head)
    except MergeError:
        raise
    except PermissionError:
        raise MergeError("เปิดไฟล์ไม่ได้ (ไม่มีสิทธิ์ หรือไฟล์ถูกเปิดค้างในโปรแกรมอื่น)")
    except Exception as e:
        raise MergeError(f"อ่านไฟล์ไม่ได้ — ตรวจสอบว่าไฟล์ไม่เสียและเลือกแถวหัวตารางถูกต้อง\n({type(e).__name__}: {e})")

    if df.width == 0:
        raise MergeError("ไม่พบคอลัมน์ในชีตนี้ (ชีตว่าง หรือแถวหัวตารางเกินจำนวนแถว)")
    df.columns = _clean_headers(df.columns)
    df = df.with_columns(pl.all().cast(pl.String))
    # ตัดแถวที่ว่างทั้งแถว (มักเป็นแถวท้ายตาราง)
    df = df.filter(~pl.all_horizontal(pl.all().is_null() | (pl.all().str.strip_chars() == "")))
    return df


SOURCE_COL = "ไฟล์ต้นทาง"


def load_tables(paths: list[str], sheet: str | None = None, header_row: int = 1,
                add_source: bool = True, progress=None) -> tuple[pl.DataFrame, list[str]]:
    """อ่านหลายไฟล์ (รูปแบบเดียวกัน) แล้วต่อกันเป็นตารางเดียว — คืน (ตาราง, ข้อความเตือน)
    ชีตที่เลือกจะใช้กับทุกไฟล์ ถ้าไฟล์ใดไม่มีชีตชื่อนั้น จะใช้ชีตแรกของไฟล์นั้นแทน"""
    if not paths:
        raise MergeError("ยังไม่ได้เลือกไฟล์")
    frames, warns = [], []
    for i, p in enumerate(paths):
        sh = sheet
        if sheet and file_kind(p) == "excel" and sheet not in list_sheets(p):
            sh = None
            warns.append(f"{os.path.basename(p)}: ไม่มีชีต '{sheet}' ใช้ชีตแรกแทน")
        try:
            df = load_table(p, sh, header_row)
        except MergeError as e:
            raise MergeError(f"{os.path.basename(p)}: {e}")
        if add_source and len(paths) > 1:
            df = df.with_columns(pl.lit(os.path.basename(p)).alias(_unique_name(SOURCE_COL, set(df.columns))))
        frames.append(df)
        if progress:
            progress((i + 1) / len(paths))
    if len(frames) == 1:
        return frames[0], warns
    cols0 = frames[0].columns
    for p, f in zip(paths[1:], frames[1:]):
        extra = [c for c in f.columns if c not in cols0]
        if extra:
            warns.append(f"{os.path.basename(p)}: มีคอลัมน์ที่ไฟล์แรกไม่มี {', '.join(extra[:5])}"
                         + (" …" if len(extra) > 5 else ""))
    return pl.concat(frames, how="diagonal_relaxed"), warns


# ---------------------------------------------------------------- ปรับ key

_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_INVISIBLE = dict.fromkeys(map(ord, "​‌‍﻿"), None)
_SCI_RE = re.compile(r"^[+-]?\d+(\.\d+)?[eE][+-]?\d+$")
_DOT0_RE = re.compile(r"^(\d+)\.0+$")

_TH_MONTHS = {}
for _i, (_full, _abbr) in enumerate([
        ("มกราคม", "ม.ค."), ("กุมภาพันธ์", "ก.พ."), ("มีนาคม", "มี.ค."), ("เมษายน", "เม.ย."),
        ("พฤษภาคม", "พ.ค."), ("มิถุนายน", "มิ.ย."), ("กรกฎาคม", "ก.ค."), ("สิงหาคม", "ส.ค."),
        ("กันยายน", "ก.ย."), ("ตุลาคม", "ต.ค."), ("พฤศจิกายน", "พ.ย."), ("ธันวาคม", "ธ.ค.")], start=1):
    _TH_MONTHS[_full] = _i
    _TH_MONTHS[_abbr] = _i
    _TH_MONTHS[_abbr.replace(".", "")] = _i
_EN_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

_D_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?"
                    r"(?:\s*(?:Z|[+-]\d{2}:?\d{2}))?$")
_D_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})$")
_D_8 = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:\d{4}(?:\d{2})?)?$")   # 20260105 หรือ 20260105103000
_D_SERIAL = re.compile(r"^\d{5}(\.\d+)?$")
_D_NAMED = re.compile(r"^(\d{1,2})[\s\-/.]*([^\d\s\-/,]+)[\s\-/.,]*(\d{2}|\d{4})$")       # 5 ม.ค. 69, 05-Jan-2026
_D_NAMED_MDY = re.compile(r"^([A-Za-z]{3,9})\.?[\s\-]*(\d{1,2})(?:st|nd|rd|th)?,?[\s\-]*(\d{4}|\d{2})$")  # Jan 5, 2026
_D_YEAR_TAG = re.compile(r"(?:พ\.?\s?ศ\.?|ค\.?\s?ศ\.?)\s*(?=\d)")
_D_PREFIX = re.compile(r"^(?:วัน)?(?:จันทร์|อังคาร|พุธ|พฤหัสบดี|พฤหัส|ศุกร์|เสาร์|อาทิตย์)?\s*ที่\s*"
                       r"|^(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+", re.IGNORECASE)
_D_WEEKDAY_PAREN = re.compile(r"\s*\((?:วัน)?[ก-๙A-Za-z.]+\)\s*$")
_D_TIME_TAIL = re.compile(r"\s+(?:เวลา\s*)?\d{1,2}[:.]\d{2}(?:[:.]\d{2}(?:\.\d+)?)?\s*(?:น\.?|[AaPp]\.?[Mm]\.?)?$")


def _base_clean(s: str) -> str:
    s = s.translate(_THAI_DIGITS).translate(_INVISIBLE).replace("\xa0", " ")
    return s.strip()


def _mk_date(y: int, m: int, d: int) -> str | None:
    if y < 100:  # ปี 2 หลัก: >=40 ถือเป็น พ.ศ. 25xx, น้อยกว่านั้นถือเป็น ค.ศ. 20xx
        y = 2500 + y if y >= 40 else 2000 + y
    if y > 2400:
        y -= 543
    try:
        return _dt.date(y, m, d).isoformat()
    except ValueError:
        return None


def _month_of(name: str) -> int | None:
    key = name.strip(".").lower()
    return (_TH_MONTHS.get(name.strip()) or _TH_MONTHS.get(key) or _TH_MONTHS.get(key.replace(".", ""))
            or (_EN_MONTHS.get(key[:3]) if key[:3].isascii() and key.isalpha() else None))


def _date_core(s: str) -> str:
    """ตัดส่วนที่ไม่ใช่วันที่ออก: วันในสัปดาห์ คำว่า "วันที่" พ.ศ./ค.ศ. และเวลาท้ายข้อความ"""
    s = _D_PREFIX.sub("", s)
    s = _D_WEEKDAY_PAREN.sub("", s)
    s = _D_YEAR_TAG.sub("", s)
    s = _D_TIME_TAIL.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def detect_date_order(values) -> str:
    """ดูทั้งคอลัมน์ว่าวันที่แบบตัวเลขเรียง วัน/เดือน/ปี (dmy) หรือ เดือน/วัน/ปี (mdy แบบสหรัฐ)"""
    dmy = mdy = 0
    for v in values:
        if v is None:
            continue
        m = _D_DMY.match(_date_core(_base_clean(str(v))))
        if m:
            a, b = int(m[1]), int(m[2])
            if a > 12 >= b:
                dmy += 1
            elif b > 12 >= a:
                mdy += 1
    return "mdy" if mdy > dmy else "dmy"


def parse_date(s: str, order: str = "dmy") -> str | None:
    """คืนค่า YYYY-MM-DD (ค.ศ.) หรือ None ถ้าอ่านไม่ออก
    รองรับ พ.ศ./ค.ศ., ปี 2 หลัก, เลขไทย, ชื่อเดือนไทย/อังกฤษ, เลขวันที่ของ Excel, มีเวลาต่อท้าย
    order = ลำดับของวันที่แบบตัวเลขทั้งคอลัมน์ ('dmy' ตามแบบไทย หรือ 'mdy')"""
    s = _base_clean(s)
    if not s:
        return None
    m = _D_YMD.match(s)
    if m:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    s = _date_core(s)
    m = _D_YMD.match(s)
    if m:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    m = _D_DMY.match(s)
    if m:
        a, b, y = int(m[1]), int(m[2]), int(m[3])
        d, mo = (b, a) if order == "mdy" else (a, b)
        return _mk_date(y, mo, d) or (_mk_date(y, d, mo) if mo > 12 >= d else None)
    m = _D_8.match(s)
    if m and int(m[1]) >= 1900:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    if _D_SERIAL.match(s):
        v = float(s)
        if 20000 < v < 80000:  # เลขวันที่แบบ Excel (ประมาณปี 1954–2119)
            return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).isoformat()
    m = _D_NAMED.match(s)
    if m:
        mon = _month_of(m[2])
        if mon:
            return _mk_date(int(m[3]), mon, int(m[1]))
    m = _D_NAMED_MDY.match(s)
    if m:
        mon = _month_of(m[1])
        if mon:
            return _mk_date(int(m[3]), mon, int(m[2]))
    return None


_PUNCT_RE = re.compile(r"[\s\-_.,/\\()'\"`:;|]+")
_PUNCT_PL = r"[\s\-_.,/\\()'\"`:;|]+"
_TITLE_RE = re.compile(
    r"^(?:นางสาว|เด็กชาย|เด็กหญิง|นาง|นาย|น\.\s*ส\.?|ด\.\s*ช\.?|ด\.\s*ญ\.?|ทพญ\.|ทพ\.|นพ\.|พญ\.|ภก\.|ภญ\.|ดร\.|"
    r"ผศ\.|รศ\.|ศ\.|(?:mrs|mr|ms|miss|dr)(?:\.\s*|\s+))\s*", re.IGNORECASE)
_SHORT_TITLES = ("นาง", "นาย")   # อาจเป็นส่วนหนึ่งของชื่อจริง เช่น "นางรอง" "นายิกา"
_NUM_CLEAN_RE = re.compile(r"[\s,฿]|บาท")


def _thai_fix(s: str) -> str:
    """รวมรูปสระอำ (ํ + า) และจัดรูปแบบ Unicode ให้เหมือนกัน"""
    return unicodedata.normalize("NFC", s).replace("\u0e4d\u0e32", "\u0e33")


def normalize_value(s: str | None, kind: str, width: int = 0,
                    order: str = "dmy") -> tuple[str | None, str | None]:
    """คืน (key ที่ปรับแล้ว, หมายเหตุปัญหา) หมายเหตุ: 'sci' | 'date' | 'num' | None"""
    if s is None:
        return None, None
    if kind == "exact":
        v = s.strip()
        return (v or None), None
    s = _base_clean(s)
    if not s:
        return None, None
    if kind == "text":
        v = _PUNCT_RE.sub("", _thai_fix(s)).upper()
        return (v or None), None
    if kind == "name":
        v = _thai_fix(re.sub(r"\s+", " ", s))
        m = _TITLE_RE.match(v)
        if m:
            rest = v[m.end():]
            title = m.group(0)
            # "นาง/นาย" ที่ติดกับชื่อ ตัดเฉพาะเมื่อมีนามสกุลตามมา (กันชื่ออย่าง "นางรอง" ถูกตัดผิด)
            ambiguous = title in _SHORT_TITLES and " " not in rest.strip()
            if not ambiguous and len(_PUNCT_RE.sub("", rest)) >= 2:
                v = rest
        v = _PUNCT_RE.sub("", v).upper()
        return (v or None), None
    if kind == "date":
        d = parse_date(s, order)
        return (d, None) if d else (re.sub(r"\s+", "", s).upper(), "date")
    if kind == "number":
        t = _NUM_CLEAN_RE.sub("", s).replace("\u2212", "-")
        neg = t.startswith("(") and t.endswith(")")
        t = t.strip("()")
        if t.endswith("-") and not t.startswith(("-", "+")):   # 1,200- (ติดลบแบบระบบบัญชี)
            t, neg = t[:-1], not neg
        try:
            d = Decimal(t)
            if not d.is_finite():
                raise InvalidOperation
            if neg:
                d = -d
            if d.as_tuple().exponent < -9:   # เศษทศนิยมของ Excel เช่น 1200.4999999999998 → 1200.5
                d = d.quantize(Decimal("1e-9"))
            out = format(d.normalize(), "f")
            if "." in out:
                out = out.rstrip("0").rstrip(".")
            return ("0" if out in ("-0", "") else out), None
        except (InvalidOperation, ValueError):
            return s.upper(), "num"
    # digits
    note = None
    if _SCI_RE.match(s):
        try:
            s = str(int(Decimal(s)))
        except (InvalidOperation, ValueError):
            pass
        note = "sci"
    else:
        m = _DOT0_RE.match(s)
        if m:
            s = m[1]
    d = re.sub(r"\D", "", s)
    if not d:
        return None, None
    if width <= 0:
        d = d.lstrip("0") or "0"
    else:
        d = d.zfill(width)
    return d, note


# ---------------------------------------------------------------- เดาชนิด key อัตโนมัติ

_HINTS = [
    ("date", ("DATE", "วันที่", "วัน", "DATETIME", "DT", "วดป", "ADM", "DSC", "VSTDATE", "BIRTH", "DOB", "เกิด")),
    ("name", ("NAME", "ชื่อ", "FNAME", "LNAME", "สกุล", "ผู้ป่วย")),
    ("number", ("AMOUNT", "AMT", "ยอด", "เงิน", "PRICE", "ราคา", "COST", "บาท", "PAID", "TOTAL", "รวม", "จ่าย")),
    ("digits", ("PID", "CID", "บัตร", "HCODE", "HMAIN", "HOSP", "HN", "AN", "รหัส", "CODE", "ID", "เลข")),
]
_DIGITISH = re.compile(r"^[\d\s\-]+(\.0+)?$|^\d+(\.\d+)?[eE]\+?\d+$")
_NUMERIC = re.compile(r"^\(?[-+]?[\d,]*\.?\d+\)?$")


def _name_hint(col: str) -> str | None:
    u = col.upper()
    for kind, words in _HINTS:
        if any(w.upper() in u for w in words):
            return kind
    return None


def guess_kind(values: list, col_name: str = "", more_values: list | None = None,
               more_name: str = "") -> tuple[str, str]:
    """เดาชนิด key จากค่าตัวอย่าง (ทั้ง A และ B) และชื่อคอลัมน์ — คืน (ชนิด, เหตุผลภาษาไทย)"""
    vals = []
    for v in list(values or [])[:300] + list(more_values or [])[:300]:
        if v is None:
            continue
        t = _base_clean(str(v))
        if t:
            vals.append(t)
    hint = _name_hint(col_name) or _name_hint(more_name)
    if not vals:
        return (hint or "text"), "ยังไม่มีข้อมูลให้ตรวจ"
    n = len(vals)

    def share(pred):
        return sum(1 for v in vals if pred(v)) / n

    pure_num = share(lambda v: bool(re.fullmatch(r"\d+(\.\d+)?", v)))
    date_like = share(lambda v: parse_date(v) is not None and not re.fullmatch(r"\d{5}(\.\d+)?", v))
    if date_like >= 0.8 and (pure_num < 0.5 or hint == "date"):
        ex = next(v for v in vals if parse_date(v))
        return "date", f"ค่าส่วนใหญ่เป็นวันที่ เช่น {ex}"
    date_all = share(lambda v: parse_date(v) is not None)
    if hint == "date" and date_all >= 0.8:
        return "date", "ชื่อคอลัมน์และค่าเป็นวันที่"
    if date_like >= 0.2 and date_all >= 0.8:
        return "date", "มีทั้งวันที่แบบข้อความและเลขวันที่ของ Excel"
    if share(lambda v: bool(_TITLE_RE.match(v))) >= 0.3:
        return "name", "มีคำนำหน้าชื่อ (นาย/นาง/น.ส. ฯลฯ)"
    digitish = share(lambda v: bool(_DIGITISH.match(v)))
    numeric = share(lambda v: bool(_NUMERIC.match(_NUM_CLEAN_RE.sub("", v))))
    has_frac = share(lambda v: bool(re.search(r"\.\d*[1-9]\d*$", v)) or "," in v)
    if digitish >= 0.9 and has_frac < 0.05 and hint != "number":
        lens = sorted(len(re.sub(r"\D", "", v)) for v in vals)
        med = lens[len(lens) // 2]
        why = "เลข 13 หลัก (เลขเฉพาะ)" if med == 13 else f"รหัสตัวเลขประมาณ {med} หลัก"
        return "digits", why
    if numeric >= 0.9:
        return "number", "เป็นตัวเลขที่มีทศนิยม/จุลภาค (จำนวนเงิน)"
    if hint == "name":
        return "name", "ชื่อคอลัมน์บอกว่าเป็นชื่อคน"
    if hint == "digits" and digitish >= 0.6:
        return "digits", "ชื่อคอลัมน์บอกว่าเป็นรหัส"
    return "text", "เป็นข้อความหรือรหัสที่มีตัวอักษร"


def key_uniqueness(ser: pl.Series, kind: str, n: int = 1000) -> float:
    """สัดส่วนค่าไม่ซ้ำหลังปรับ key (1.0 = ทุกแถวไม่ซ้ำ เหมาะเป็น key ระบุตัว)"""
    vals = [normalize_value(v, kind)[0] for v in ser.head(n).drop_nulls().to_list()]
    vals = [v for v in vals if v is not None]
    return len(set(vals)) / len(vals) if vals else 0.0


def suggest_by_values(a: pl.DataFrame, b: pl.DataFrame, exclude_a=(), exclude_b=(),
                      max_cols: int = 40, sample: int = 400) -> tuple[str, str, str, float] | None:
    """หาคู่คอลัมน์ที่ค่าซ้ำกันมากที่สุดระหว่าง A และ B — คืน (คอลัมน์ A, คอลัมน์ B, ชนิด, สัดส่วนที่ซ้ำ)"""
    def profile(df, excl):
        out = {}
        for c in [c for c in df.columns if c not in excl][:max_cols]:
            vals = df.get_column(c).head(5000).drop_nulls().unique(maintain_order=True).head(sample).to_list()
            if len(vals) < 2:
                continue
            kind, _ = guess_kind(vals, c)
            keys = {normalize_value(v, kind)[0] for v in vals} - {None}
            if len(keys) >= 2:
                out[c] = (kind, keys, key_uniqueness(df.get_column(c), kind), vals, df)
        return out

    cache: dict = {}

    def as_kind(prof, side, c, k):
        """key ของคอลัมน์ถ้าอ่านเป็นชนิด k — None ถ้าอ่านเป็นชนิดนั้นไม่ได้เกือบทั้งหมด"""
        if (side, c, k) not in cache:
            kind, keys, q, vals, df = prof[c]
            if kind == k:
                cache[(side, c, k)] = (keys, q)
            else:
                order = detect_date_order(vals) if k == "date" else "dmy"
                res = [normalize_value(v, k, 0, order) for v in vals]
                ok = sum(1 for v, note in res if v is not None and note is None)
                cache[(side, c, k)] = (({v for v, _ in res} - {None}, key_uniqueness(df.get_column(c), k))
                                       if ok >= 0.8 * len(vals) else None)
        return cache[(side, c, k)]

    pa, pb = profile(a, set(exclude_a)), profile(b, set(exclude_b))
    best = None
    for ca, (ka0, sa0, qa0, *_x) in pa.items():
        for cb, (kb, sb, qb, *_y) in pb.items():
            ka, sa, qa = ka0, sa0, qa0
            if ka != kb:
                # ไฟล์หนึ่งเป็นตัวเลข อีกไฟล์เป็นข้อความ เช่น เลขวันที่ของ Excel กับ 05/10/2569 หรือ 1200 กับ 1,200.00
                pair = {ka, kb}
                k = "date" if "date" in pair else ("number" if pair == {"digits", "number"} else None)
                ra = as_kind(pa, "a", ca, k) if k else None
                rb = as_kind(pb, "b", cb, k) if ra else None
                if not rb:
                    continue
                (sa, qa), (sb, qb), ka = ra, rb, k
            overlap = len(sa & sb) / min(len(sa), len(sb))
            if overlap < 0.3:
                continue
            score = overlap * qa * qb   # ค่าที่ตรงกัน × ความเป็นเอกลักษณ์ (เลขเฉพาะ ดีกว่ารหัสที่ซ้ำทั้งคอลัมน์)
            if ka in ("number",):
                score *= 0.5  # จำนวนเงินซ้ำกันโดยบังเอิญได้ง่าย
            if best is None or score > best[4]:
                best = (ca, cb, ka, overlap, score)
    return best[:4] if best else None


_TH_D = list("๐๑๒๓๔๕๖๗๘๙")
_AR_D = list("0123456789")


def _vector_clean(e: pl.Expr) -> pl.Expr:
    e = e.str.replace_many(_TH_D, _AR_D).str.replace_all("[\u200b\u200c\u200d\ufeff]", "")
    return e.str.replace_all("\u00a0", " ").str.strip_chars()


_BASE_KIND = {"date_range": "date", "fuzzy": "name"}


def _key_expr(df: pl.DataFrame, col: str, pair: KeyPair, out: str, notes: dict, kind: str | None = None) -> pl.Series:
    """คอลัมน์ key ที่ปรับแล้ว (ข้อความ) ของคอลัมน์ col"""
    kind = kind or _BASE_KIND.get(pair.kind, pair.kind)
    pair = KeyPair(pair.col_a, pair.col_b, kind, pair.width)
    ser = df.get_column(col)
    n_sci = n_date = 0
    if pair.kind in ("digits", "text", "exact"):
        # เส้นทางแบบ vectorized (เร็วกับข้อมูลหลักล้านแถว) — ผลต้องเท่ากับ normalize_value
        e = pl.col(col)
        if pair.kind == "exact":
            e = e.str.strip_chars()
        elif pair.kind == "text":
            e = (_vector_clean(e).str.normalize("NFC").str.replace_all("\u0e4d\u0e32", "\u0e33")
                 .str.replace_all(_PUNCT_PL, "").str.to_uppercase())
        else:
            c = _vector_clean(e)
            is_sci = c.str.contains(r"^[+-]?\d+(\.\d+)?[eE][+-]?\d+$")
            n_sci = int(df.select(is_sci.fill_null(False).sum()).item())
            c = c.str.replace(r"^(\d+)\.0+$", "${1}")
            if n_sci:
                sci_vals = df.filter(is_sci.fill_null(False)).get_column(col).unique().to_list()
                fixed = [normalize_value(v, "digits", 0)[0] for v in sci_vals]
                c = pl.when(is_sci.fill_null(False)).then(
                    pl.col(col).replace_strict(sci_vals, fixed, default=None, return_dtype=pl.String)).otherwise(c)
            d = c.str.replace_all(r"\D", "")
            d = pl.when(d == "").then(None).otherwise(d)
            if pair.width <= 0:
                e = d.str.strip_chars_start("0")
                e = pl.when(d.is_not_null() & (e == "")).then(pl.lit("0")).otherwise(e)
            else:
                e = d.str.zfill(pair.width)
        res = df.select(pl.when(e == "").then(None).otherwise(e).alias(out)).to_series()
        sample = (pl.DataFrame([ser.alias("o"), res.alias("n")]).filter(pl.col("o") != pl.col("n"))
                  .unique(maintain_order=True).head(5))
        notes[col] = (n_sci, 0, list(zip(sample["o"].to_list(), sample["n"].to_list())), kind, "dmy", [])
        return res

    if pair.kind in ("date", "number"):
        ser = df.select(_vector_clean(pl.col(col))).to_series()
    if pair.kind == "date":
        # ตัดเวลาแบบ hh:mm(:ss) ท้ายค่าออกก่อน ค่าไม่ซ้ำจะเหลือน้อยลงมาก (ข้อมูลหลักล้านแถวที่มีเวลา)
        ser = ser.str.replace(r"(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)\s*(?:Z|[+-]\d{2}:?\d{2})?$", "")
    uniq = ser.drop_nulls().unique(maintain_order=True)
    vals = uniq.to_list()
    order = detect_date_order(vals) if pair.kind == "date" else "dmy"
    olds, news, bad = [], [], []
    for v in vals:
        k, note = normalize_value(v, pair.kind, pair.width, order)
        olds.append(v)
        news.append(k)
        if note in ("date", "num"):
            n_date += 1
            if len(bad) < 3:
                bad.append(v)
    notes[col] = (n_sci, n_date, list(zip(olds, news)), kind, order, bad)
    if not olds:
        return pl.Series(out, [None] * df.height, dtype=pl.String)
    return ser.replace_strict(olds, news, default=None, return_dtype=pl.String).alias(out)


# ---------------------------------------------------------------- จับคู่


def _unique_name(name: str, taken: set[str]) -> str:
    n, k = name, 2
    while n in taken:
        n = f"{name}_{k}"
        k += 1
    return n


def _guard_pairs(left: pl.DataFrame, right: pl.DataFrame, keys: list[str]) -> None:
    """กันกรณี key ซ้ำมากจนจำนวนคู่ระเบิด (เช่น จับคู่ด้วยรหัสหน่วยบริการอย่างเดียว)"""
    if not keys:
        return
    ca = left.group_by(keys).len("__na")
    cb = right.group_by(keys).len("__nb")
    total = ca.join(cb, on=keys, how="inner").select((pl.col("__na") * pl.col("__nb")).sum()).item() or 0
    if total > MAX_PAIRS:
        raise MergeError(
            f"key ที่เลือกซ้ำกันมาก ทำให้เกิดคู่ที่เป็นไปได้ถึง {total:,} คู่ (เกิน {MAX_PAIRS:,})\n"
            "ให้เพิ่ม key ที่ระบุตัวได้ เช่น เลขเฉพาะ ร่วมกับ key เดิม")


def _fuzzy_scores(xs: list[str], ys: list[str]) -> list[float]:
    from rapidfuzz.distance import Indel
    return [100.0 * Indel.normalized_similarity(x, y) for x, y in zip(xs, ys)]


def _make_pairs(A: pl.DataFrame, B: pl.DataFrame, st: MergeSettings, keys: list[str],
                key_end: str | None) -> pl.DataFrame:
    """คืนตารางคู่แถว (__ra, __rb, __dist, __score) — __dist ยิ่งน้อยยิ่งใกล้ (ใช้เลือกแถวเมื่อซ้ำ)"""
    special = [(i, p) for i, p in enumerate(st.pairs) if p.is_special()]
    ek = [k for i, k in enumerate(keys) if not st.pairs[i].is_special()]
    cols_a = ["__ra", *keys]
    cols_b = ["__rb", *keys] + ([key_end] if key_end else [])
    Aj = A.select(cols_a).drop_nulls(ek) if ek else A.select(cols_a)
    Bj = B.select(cols_b).drop_nulls(ek) if ek else B.select(cols_b)

    if not special:
        Aj, Bj = Aj.drop_nulls(keys), Bj.drop_nulls(keys)
        _guard_pairs(Aj, Bj, keys)
        out = Aj.join(Bj.select("__rb", *keys), on=keys, how="inner")
        return out.select("__ra", "__rb", pl.lit(0.0).alias("__dist"), pl.lit(None, pl.Float64).alias("__score"))

    i, p = special[0]
    k = keys[i]
    if p.kind in ("date", "date_range"):
        to_d = lambda c: pl.col(c).str.to_date("%Y-%m-%d", strict=False)  # noqa: E731
        Aj = Aj.with_columns(to_d(k).alias("__da")).filter(pl.col("__da").is_not_null())
        Bj = Bj.with_columns(to_d(k).alias("__db"))
        if p.kind == "date_range":
            Bj = Bj.with_columns(to_d(key_end).alias("__de"))
        Bj = Bj.filter(pl.col("__db").is_not_null())
        if ek:
            _guard_pairs(Aj, Bj, ek)
            j = Aj.select("__ra", *ek, "__da").join(Bj.select("__rb", *ek, "__db", *(["__de"] if p.kind == "date_range" else [])),
                                                    on=ek, how="inner")
        else:
            # ไม่มี key อื่น: ใช้ asof (1 คู่ต่อแถว A) เพื่อไม่ให้จำนวนคู่ระเบิด
            a_s = Aj.select("__ra", "__da").sort("__da")
            if p.kind == "date":
                b_s = Bj.select("__rb", "__db").sort("__db")
                j = a_s.join_asof(b_s, left_on="__da", right_on="__db", strategy="nearest",
                                  tolerance=f"{int(p.tolerance)}d").drop_nulls("__rb")
            else:
                b_s = Bj.select("__rb", "__db", "__de").sort("__db")
                j = a_s.join_asof(b_s, left_on="__da", right_on="__db", strategy="backward").drop_nulls("__rb")
        if p.kind == "date":
            diff = (pl.col("__da") - pl.col("__db")).dt.total_days().abs()
            j = j.filter(diff <= int(p.tolerance)).with_columns(diff.cast(pl.Float64).alias("__dist"))
        else:
            j = j.filter((pl.col("__da") >= pl.col("__db")) & (pl.col("__de").is_null() | (pl.col("__da") <= pl.col("__de"))))
            j = j.with_columns((pl.col("__da") - pl.col("__db")).dt.total_days().cast(pl.Float64).alias("__dist"))
        return j.select("__ra", "__rb", "__dist", pl.lit(None, pl.Float64).alias("__score"))

    # fuzzy: ชื่อใกล้เคียง
    thr = max(0, min(100, int(p.threshold)))
    Aj, Bj = Aj.drop_nulls(k), Bj.drop_nulls(k)
    if ek:
        _guard_pairs(Aj, Bj, ek)
        j = Aj.select("__ra", *ek, pl.col(k).alias("__na")).join(Bj.select("__rb", *ek, pl.col(k).alias("__nb")), on=ek, how="inner")
        sc = _fuzzy_scores(j["__na"].to_list(), j["__nb"].to_list())
        j = j.with_columns(pl.Series("__score", sc, dtype=pl.Float64)).filter(pl.col("__score") >= thr)
        return j.select("__ra", "__rb", (100.0 - pl.col("__score")).alias("__dist"), "__score")
    # ไม่มี key อื่น: ตรงกันพอดีก่อน แล้วค่อยหาชื่อใกล้เคียงในกลุ่มตัวอักษรแรกเดียวกัน
    exact = Aj.select("__ra", k).join(Bj.select("__rb", k), on=k, how="inner")
    _guard_pairs(Aj.select(k), Bj.select(k), [k])
    exact = exact.select("__ra", "__rb", pl.lit(0.0).alias("__dist"), pl.lit(100.0).alias("__score"))
    rest = Aj.filter(~pl.col("__ra").is_in(exact["__ra"].implode()))
    if rest.height == 0 or thr >= 100:
        return exact
    from rapidfuzz import fuzz, process
    bnames = Bj.group_by(k).agg(pl.col("__rb")).with_columns(pl.col(k).str.slice(0, 1).alias("__blk"))
    anames = rest.group_by(k).agg(pl.col("__ra")).with_columns(pl.col(k).str.slice(0, 1).alias("__blk"))
    found_ra, found_rb, found_sc = [], [], []
    bgroups = {blk: g for (blk,), g in bnames.group_by("__blk")}
    for (blk,), ga in anames.group_by("__blk"):
        gb = bgroups.get(blk)
        if gb is None:
            continue
        choices = gb[k].to_list()
        rbs = gb["__rb"].to_list()
        qs = ga[k].to_list()
        ras = ga["__ra"].to_list()
        for qi, q in enumerate(qs):   # extractOne ไม่ต้องใช้ numpy (โปรแกรมที่ build แล้วไม่มี numpy)
            hit = process.extractOne(q, choices, scorer=fuzz.ratio, score_cutoff=thr)
            if not hit or hit[1] <= 0:
                continue
            for ra in ras[qi]:
                for rb in rbs[hit[2]]:
                    found_ra.append(ra)
                    found_rb.append(rb)
                    found_sc.append(float(hit[1]))
    fz = pl.DataFrame({"__ra": pl.Series(found_ra, dtype=pl.UInt32), "__rb": pl.Series(found_rb, dtype=pl.UInt32),
                       "__score": pl.Series(found_sc, dtype=pl.Float64)})
    fz = fz.with_columns((100.0 - pl.col("__score")).alias("__dist")).select("__ra", "__rb", "__dist", "__score")
    return pl.concat([exact.cast(fz.schema), fz]) if fz.height else exact


def _num_expr(c: str) -> pl.Expr:
    return pl.col(c).str.replace_all(r"[,\s฿]|บาท", "").cast(pl.Float64, strict=False)


def _fmt_num(e: pl.Expr) -> pl.Expr:
    return (pl.when(e.is_null()).then(None)
            .when(e == e.round(0)).then(e.round(0).cast(pl.Int64).cast(pl.String))
            .otherwise(e.round(6).cast(pl.String)))


def merge(a: pl.DataFrame, b: pl.DataFrame, st: MergeSettings) -> MergeResult:
    if not st.pairs:
        raise MergeError("ยังไม่ได้เลือกคอลัมน์ที่ใช้จับคู่")
    if st.how not in JOIN_TYPES:
        raise MergeError(f"ไม่รู้จักวิธีรวม: {st.how}")
    if st.dup_mode not in DUP_MODES:
        raise MergeError(f"ไม่รู้จักวิธีจัดการ key ซ้ำ: {st.dup_mode}")
    for p in st.pairs:
        if p.col_a not in a.columns:
            raise MergeError(f"ไม่พบคอลัมน์ '{p.col_a}' ในไฟล์ A")
        if p.col_b not in b.columns:
            raise MergeError(f"ไม่พบคอลัมน์ '{p.col_b}' ในไฟล์ B")
        if p.kind not in KEY_TYPES:
            raise MergeError(f"ไม่รู้จักชนิด key: {p.kind}")
        if p.kind == "date_range" and (not p.col_b2 or p.col_b2 not in b.columns):
            raise MergeError(f"key '{p.col_a}' แบบช่วงวันที่: ยังไม่ได้เลือกคอลัมน์วันสิ้นสุดใน B")
    if sum(p.is_special() for p in st.pairs) > 1:
        raise MergeError("ใช้ key แบบพิเศษ (วันที่ ±วัน / ช่วงวันที่ / ชื่อใกล้เคียง) ได้ครั้งละ 1 key — key อื่นต้องตรงกันพอดี")

    keys = [f"__k{i}" for i in range(len(st.pairs))]
    notes_a, notes_b = {}, {}
    ka = [_key_expr(a, p.col_a, p, k, notes_a) for p, k in zip(st.pairs, keys)]
    kb = [_key_expr(b, p.col_b, p, k, notes_b) for p, k in zip(st.pairs, keys)]
    key_end = None
    for p in st.pairs:
        if p.kind == "date_range":
            key_end = "__kend"
            kb.append(_key_expr(b, p.col_b2, p, key_end, notes_b, kind="date"))

    key_a_cols = {p.col_a for p in st.pairs}
    key_b_cols = {p.col_b for p in st.pairs} | {p.col_b2 for p in st.pairs if p.col_b2}
    if st.b_columns is None:
        b_cols = [c for c in b.columns if c not in key_b_cols]
    else:
        missing = [c for c in st.b_columns if c not in b.columns]
        if missing:
            raise MergeError("ไม่พบคอลัมน์ในไฟล์ B: " + ", ".join(missing))
        b_cols = list(dict.fromkeys(st.b_columns))
    anti = st.how in ("anti_a", "anti_b")
    targets, compares = {}, {}
    if not anti:
        for cb_, ca_ in (st.targets or {}).items():
            if not ca_ or cb_ not in b_cols:
                continue
            if ca_ not in a.columns:
                raise MergeError(f"ไม่พบคอลัมน์ '{ca_}' ในไฟล์ A (ปลายทางของ '{cb_}')")
            if ca_ in key_a_cols:
                raise MergeError(f"ห้ามเติมข้อมูลลงคอลัมน์ key '{ca_}' — เลือกคอลัมน์อื่น")
            targets[cb_] = ca_
        for cb_, ca_ in (st.compares or {}).items():
            if not ca_:
                continue
            if cb_ not in b.columns or ca_ not in a.columns:
                raise MergeError(f"เทียบค่าไม่ได้: ไม่พบคอลัมน์ '{cb_}' (B) หรือ '{ca_}' (A)")
            compares[cb_] = ca_

    # ตั้งชื่อคอลัมน์จาก B (ชื่อซ้ำกับ A → เติม (B)); คอลัมน์ที่ใช้เติม/เทียบอย่างเดียวใช้ชื่อภายใน
    status_col = _unique_name(STATUS_COL, set(a.columns))
    taken = set(a.columns) | {status_col}
    rename_b = {}
    for c in b_cols:
        new = f"__fill_src_{len(rename_b)}" if c in targets else (
            c if c not in taken else _unique_name(f"{c} (B)", taken))
        taken.add(new)
        rename_b[c] = new
    cmp_src = {}
    for i, cb_ in enumerate(compares):
        cmp_src[cb_] = f"__cmp_src_{i}"
    need_b = list(dict.fromkeys([*b_cols, *compares]))

    A = a.with_columns(ka).with_row_index("__ra")
    B = b.with_columns(kb).with_row_index("__rb")
    pairs = _make_pairs(A, B, st, keys, key_end)
    n_pairs_by_a = pairs.group_by("__ra").len("__cnt")
    used_b = pairs.select("__rb").unique()      # แถวของ B ที่มีคู่ (ก่อนเลือกแถวแรก/สุดท้าย)

    # ---- เลือกแถวเมื่อ B มีหลายแถวต่อ 1 แถวของ A
    if st.dup_mode in ("first", "last"):
        pairs = (pairs.sort(["__ra", "__dist", "__rb"], descending=[False, False, st.dup_mode == "last"])
                 .unique(subset="__ra", keep="first", maintain_order=True))
    Bvals = B.select("__rb", *[pl.col(c) for c in need_b])
    if st.dup_mode in ("concat", "sum") and not anti:
        aggs = [pl.col("__rb").min(), pl.col("__dist").min(), pl.col("__score").max()]
        num_cols = set()
        if st.dup_mode == "sum":
            for c in need_b:
                nn = b.get_column(c).drop_nulls()
                nn = nn.filter(nn.str.strip_chars() != "")
                if nn.len() and nn.str.replace_all(r"[,\s฿]|บาท", "").cast(pl.Float64, strict=False).null_count() == 0:
                    num_cols.add(c)
        for c in need_b:
            if c in num_cols:
                aggs.append(_fmt_num(_num_expr(c).sum()).alias(c))
            else:
                v = pl.col(c).filter(pl.col(c).is_not_null() & (pl.col(c).str.strip_chars() != ""))
                aggs.append(v.unique(maintain_order=True).str.join(", ").alias(c))
        matched = pairs.join(Bvals, on="__rb", how="left").group_by("__ra", maintain_order=True).agg(aggs)
        matched = matched.with_columns([pl.when(pl.col(c) == "").then(None).otherwise(pl.col(c)).alias(c) for c in need_b])
    else:
        matched = pairs.join(Bvals, on="__rb", how="left")
    ren = {c: rename_b[c] for c in b_cols}
    extra_cmp = {c: cmp_src[c] for c in compares}
    matched = matched.with_columns([pl.col(c).alias(extra_cmp[c]) for c in compares]).rename(ren)
    matched = matched.with_columns(pl.lit(True).alias("__inB"))

    left = (A.with_columns(pl.lit(True).alias("__inA")).join(matched, on="__ra", how="left", maintain_order="left")
            .sort(["__ra", "__rb"], nulls_last=True))
    only_b_full = B.join(used_b, on="__rb", how="anti").sort("__rb")
    only_b = only_b_full.select(b.columns)
    b_only_rows = only_b_full.select(["__rb", *keys, *need_b]).with_columns(
        [pl.col(c).alias(extra_cmp[c]) for c in compares]).rename(ren).with_columns(pl.lit(True).alias("__inB"))
    j = pl.concat([left, b_only_rows], how="diagonal_relaxed")
    j = j.with_columns(
        pl.when(pl.col("__inA").is_not_null() & pl.col("__inB").is_not_null()).then(pl.lit(ST_MATCH))
        .when(pl.col("__inA").is_not_null()).then(pl.lit(ST_NOT_IN_B))
        .otherwise(pl.lit(ST_NOT_IN_A)).alias(status_col))

    # ---- สถิติ
    def null_keys(ks: list[pl.Series]) -> int:
        m = ks[0].is_null()
        for x in ks[1:]:
            m = m | x.is_null()
        return int(m.sum())

    def dups(df: pl.DataFrame, ks: list[pl.Series]) -> tuple[int, int, pl.DataFrame]:
        """แถวที่ key ซ้ำ เรียงตาม key ให้แถวที่ซ้ำกันอยู่ติดกัน พร้อมจำนวนครั้งที่ซ้ำ"""
        kdf = pl.DataFrame(ks).with_row_index("__r")
        kk = [s.name for s in ks]
        cnt = kdf.drop_nulls(kk).group_by(kk).len("__n").filter(pl.col("__n") > 1)
        if cnt.height == 0:
            return 0, 0, df.clear()
        rows = (kdf.join(cnt, on=kk, how="inner").sort([*kk, "__r"])
                .select("__r", "__n").with_row_index("__o"))
        name = _unique_name("จำนวนซ้ำ", set(df.columns))
        out = (df.with_row_index("__r").join(rows, on="__r", how="inner").sort("__o")
               .select([pl.col("__n").alias(name), *[pl.col(c) for c in df.columns]]))
        return cnt.height, int(cnt["__n"].sum()), out

    a_matched_rows = int(pairs["__ra"].n_unique()) if pairs.height else 0
    dup_a_keys, dup_a_rows, dups_a = dups(a, ka)
    dup_b_keys, dup_b_rows, dups_b = dups(b, kb[:len(keys)])
    only_a = j.filter(pl.col(status_col) == ST_NOT_IN_B).select(a.columns)
    b_matched_rows = b.height - only_b.height

    out_a_cols = list(a.columns)
    out_b_cols = [rename_b[c] for c in b_cols if c not in targets]
    key_cols_out = []
    if st.show_keys:
        for p in st.pairs:
            key_cols_out.append(_unique_name(f"KEY_{p.col_a}", taken))
            taken.add(key_cols_out[-1])
    count_col = score_col = None
    fill_mask = mismatch_mask = mismatch = None
    filled: dict[str, int] = {}
    cmp_stats: dict[str, int] = {}
    has_fuzzy = any(p.kind == "fuzzy" for p in st.pairs)

    if st.how == "anti_a":
        result = only_a
    elif st.how == "anti_b":
        result = only_b
    else:
        if st.how == "left":
            r = j.filter(pl.col("__inA").is_not_null())
        elif st.how == "inner":
            r = j.filter(pl.col(status_col) == ST_MATCH)
        else:
            r = j
        # ---- เทียบค่า (ก่อนเติมข้อมูล เพื่อเทียบกับค่าเดิมของ A)
        cmp_cols = []
        for i, (cb_, ca_) in enumerate(compares.items()):
            src = cmp_src[cb_]
            kind, _ = guess_kind(a.get_column(ca_).drop_nulls().head(300).to_list(), ca_,
                                 b.get_column(cb_).drop_nulls().head(300).to_list(), cb_)
            name = _unique_name(f"เทียบ {ca_} กับ {cb_}", taken)
            taken.add(name)
            ok = r.get_column(status_col) == ST_MATCH
            if kind == "number":
                va, vb = r.select(_num_expr(ca_)).to_series(), r.select(_num_expr(src)).to_series()
                same = (va.is_null() & vb.is_null()) | ((va - vb).abs() <= 0.005)
                diff = r.select(_fmt_num(_num_expr(ca_) - _num_expr(src))).to_series()
                txt = pl.Series([f" (ต่าง {d})" if d is not None else "" for d in diff.to_list()], dtype=pl.String)
            else:
                k = "date" if kind == "date" else ("digits" if kind == "digits" else "text")
                na = _key_expr(r, ca_, KeyPair(ca_, cb_, k), "x", {})
                nb = _key_expr(r, src, KeyPair(ca_, cb_, k), "y", {})
                same = (na.is_null() & nb.is_null()) | (na == nb)
                txt = pl.Series([""] * r.height, dtype=pl.String)
            same = same.fill_null(False)
            mm = ok & ~same
            raw_a = r.get_column(ca_).fill_null("(ว่าง)")
            raw_b = r.get_column(src).fill_null("(ว่าง)")
            val = pl.Series([
                (None if not o else ("ตรงกัน" if not m else f"ไม่ตรง: A={x} | B={y}{t}"))
                for o, m, x, y, t in zip(ok.to_list(), mm.to_list(), raw_a.to_list(), raw_b.to_list(), txt.to_list())
            ], dtype=pl.String)
            r = r.with_columns(val.alias(name), mm.alias(f"__mm{i}"))
            cmp_cols.append((name, f"__mm{i}"))
            cmp_stats[name] = int(mm.sum())
        # ---- เติม / เขียนทับคอลัมน์เดิมของ A ด้วยค่าจาก B
        mask_cols = []
        for i, (cb_, ca_) in enumerate(targets.items()):
            src = rename_b[cb_]
            m = f"__mask{i}"
            a_empty = pl.col(ca_).is_null() | (pl.col(ca_).str.strip_chars() == "")
            b_has = pl.col(src).is_not_null() & (pl.col(src).str.strip_chars() != "")
            cond = (b_has & (a_empty | (pl.col(ca_) != pl.col(src)))) if st.overwrite else (a_empty & b_has)
            r = r.with_columns(cond.fill_null(False).alias(m))
            r = r.with_columns(pl.when(pl.col(m)).then(pl.col(src)).otherwise(pl.col(ca_)).alias(ca_))
            filled[ca_] = filled.get(ca_, 0) + int(r.get_column(m).sum())
            mask_cols.append((ca_, m))
        if st.add_count:
            r = r.join(n_pairs_by_a, on="__ra", how="left", maintain_order="left")
            count_col = _unique_name(COUNT_COL, taken)
            taken.add(count_col)
        if has_fuzzy:
            score_col = _unique_name(SCORE_COL, taken)
            taken.add(score_col)
        sel = [pl.col(c) for c in out_a_cols] + [pl.col(c) for c in out_b_cols]
        sel += [pl.col(k).alias(n) for k, n in zip(keys, key_cols_out)]
        if count_col:
            sel.append(pl.when(pl.col("__inA").is_not_null()).then(pl.col("__cnt").fill_null(0)).alias(count_col))
        if score_col:
            sel.append(pl.col("__score").round(1).alias(score_col))
        sel += [pl.col(n) for n, _ in cmp_cols]
        sel.append(pl.col(status_col))
        result = r.select(sel)
        if mask_cols:
            fm = {}
            for ca_, m in mask_cols:
                fm[ca_] = (fm[ca_] | r.get_column(m)) if ca_ in fm else r.get_column(m)
            fill_mask = pl.DataFrame([v.alias(k) for k, v in fm.items()])
        if cmp_cols:
            mismatch_mask = pl.DataFrame([r.get_column(m).alias(n) for n, m in cmp_cols])
            anym = mismatch_mask.select(pl.any_horizontal(pl.all())).to_series()
            mismatch = result.filter(anym)

    stats = {
        "rows_a": a.height, "rows_b": b.height,
        "null_key_a": null_keys(ka), "null_key_b": null_keys(kb[:len(keys)]),
        "matched_a": a_matched_rows, "unmatched_a": only_a.height,
        "matched_b": b_matched_rows, "unmatched_b": only_b.height,
        "dup_a_keys": dup_a_keys, "dup_a_rows": dup_a_rows,
        "dup_b_keys": dup_b_keys, "dup_b_rows": dup_b_rows,
        "result_rows": result.height, "result_cols": result.width,
        "filled": filled, "compare": cmp_stats,
        "mismatch_rows": mismatch.height if mismatch is not None else 0,
        "fuzzy_rows": int(pairs.filter(pl.col("__score") < 100).select(pl.col("__ra").n_unique()).item()) if has_fuzzy and pairs.height else 0,
    }

    warnings = []
    multi = int((n_pairs_by_a["__cnt"] > 1).sum()) if n_pairs_by_a.height else 0
    if multi and st.how in ("left", "inner", "full"):
        base = f"แถวของ A {multi:,} แถว พบใน B มากกว่า 1 แถว"
        if st.dup_mode == "all":
            extra = result.height - a.height if st.how == "left" else 0
            warnings.append(base + " — แถวของ A เหล่านี้จะถูกทำซ้ำ"
                            + (f" ผลลัพธ์จึงมี {result.height:,} แถว (มากกว่า A อยู่ {extra:,} แถว)" if extra > 0 else "")
                            + " · เปลี่ยนวิธีจัดการได้ที่ ② (ถ้า key ใน B ซ้ำ)")
        else:
            warnings.append(base + f" — {DUP_MODES[st.dup_mode]}")
    if dup_b_keys:
        warnings.append(f"ไฟล์ B มี key ซ้ำ {dup_b_keys:,} ค่า ({dup_b_rows:,} แถว) — ดูชีต \"key ซ้ำใน B\"")
    if dup_a_keys:
        warnings.append(f"ไฟล์ A มี key ซ้ำ {dup_a_keys:,} ค่า ({dup_a_rows:,} แถว) — ดูชีต \"key ซ้ำใน A\"")
    bad_msg = {"date": "อ่านเป็นวันที่ไม่ได้", "number": "อ่านเป็นตัวเลขไม่ได้"}
    for side, notes in (("A", notes_a), ("B", notes_b)):
        for col, (n_sci, n_bad, _, kind, order, bad) in notes.items():
            if order == "mdy":
                warnings.append(f"ไฟล์ {side} คอลัมน์ '{col}' เรียงวันที่แบบ เดือน/วัน/ปี (แบบสหรัฐ) — อ่านตามลำดับนี้ให้แล้ว")
            if n_sci:
                warnings.append(f"ไฟล์ {side} คอลัมน์ '{col}' มีตัวเลขแบบ E+ จำนวน {n_sci:,} ค่า — Excel อาจทำให้หลักท้ายหายไปแล้ว ควรตรวจแถวเหล่านี้")
            if n_bad:
                ex = ", ".join(f'"{v}"' for v in bad)
                warnings.append(f"ไฟล์ {side} คอลัมน์ '{col}' มี {n_bad:,} ค่าที่{bad_msg.get(kind, 'อ่านไม่ได้')}"
                                + (f" เช่น {ex}" if ex else "") + " (ใช้ค่าเดิมจับคู่แทน)")
    if stats["null_key_a"]:
        warnings.append(f"ไฟล์ A มี {stats['null_key_a']:,} แถวที่ key ว่าง (จะไม่ถูกจับคู่)")
    if stats["null_key_b"]:
        warnings.append(f"ไฟล์ B มี {stats['null_key_b']:,} แถวที่ key ว่าง (จะไม่ถูกจับคู่)")
    if stats["fuzzy_rows"]:
        warnings.append(f"มี {stats['fuzzy_rows']:,} แถวที่จับคู่ด้วยชื่อใกล้เคียง (ไม่ตรงพอดี) — ควรตรวจซ้ำในคอลัมน์ \"{SCORE_COL}\"")
    if stats["mismatch_rows"]:
        warnings.append(f"มี {stats['mismatch_rows']:,} แถวที่ค่าไม่ตรงกัน — ดูชีต \"ค่าไม่ตรงกัน\"")
    if a.height and b.height and a_matched_rows == 0:
        warnings.append("ไม่มีแถวใดจับคู่ได้เลย — ลองตรวจว่าเลือกคอลัมน์ key และชนิด key ถูกต้อง")

    examples = []
    for side, notes in (("A", notes_a), ("B", notes_b)):
        for col, (_, _, prs, *_rest) in notes.items():
            shown = 0
            for old, new in prs:
                if new is not None and old != new:
                    examples.append((f"{side}: {col}", old, new))
                    shown += 1
                    if shown >= 3:
                        break

    return MergeResult(result=result, only_a=only_a, only_b=only_b, stats=stats, warnings=warnings,
                       examples=examples, status_col=status_col, fill_mask=fill_mask,
                       dups_a=dups_a, dups_b=dups_b, mismatch=mismatch, mismatch_mask=mismatch_mask)


# ---------------------------------------------------------------- บันทึกผล

_INT_RE = r"^-?(0|[1-9]\d{0,10})$"            # ไม่เกิน 11 หลัก (เลข 13 หลักคงเป็นข้อความ)
_FLOAT_RE = r"^-?(0|[1-9]\d{0,11})\.\d{1,6}$"
_DATE_RE = r"^\d{4}-\d{2}-\d{2}( 00:00:00)?$"
_DT_RE = r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$"


def decide_types(dfs: list[pl.DataFrame], skip: set[str] = frozenset()) -> dict[str, str]:
    """ตัดสินชนิดของแต่ละคอลัมน์จากทุกชีตรวมกัน เพื่อให้คอลัมน์ชื่อเดียวกันเป็นชนิดเดียวกันทุกชีต
    คอลัมน์ที่ชื่อบอกว่าเป็นรหัส (PID, HCODE, HMAIN, รหัส ...) คงเป็นข้อความเสมอ"""
    vals: dict[str, list[pl.Series]] = {}
    for df in dfs:
        for c in df.columns:
            if c in skip or df.schema[c] != pl.String:
                continue
            vals.setdefault(c, []).append(df.get_column(c))
    out = {}
    for c, parts in vals.items():
        if _name_hint(c) == "digits":
            continue
        s = pl.concat(parts).drop_nulls()
        s = s.filter(s.str.strip_chars() != "")
        if s.len() == 0:
            continue
        if s.str.contains(_INT_RE).all():
            out[c] = "int"
        elif s.str.contains(_FLOAT_RE + "|" + _INT_RE).all():
            out[c] = "float"
        elif s.str.contains(_DATE_RE).all():
            out[c] = "date"
        elif s.str.contains(_DT_RE).all():
            out[c] = "datetime"
    return out


def smart_types(df: pl.DataFrame, skip: set[str] = frozenset(), types: dict[str, str] | None = None) -> pl.DataFrame:
    """แปลงคอลัมน์ข้อความที่เป็นตัวเลข/วันที่ล้วนให้เป็นชนิดจริง (เก็บรหัสที่มี 0 นำหน้าเป็นข้อความ)"""
    if types is None:
        types = decide_types([df], skip)
    conv = []
    for c in df.columns:
        t = types.get(c)
        if t is None or df.schema[c] != pl.String:
            continue
        e = pl.col(c).str.strip_chars().replace("", None)
        if t == "int":
            conv.append(e.cast(pl.Int64, strict=False))
        elif t == "float":
            conv.append(e.cast(pl.Float64, strict=False))
        elif t == "date":
            conv.append(e.str.slice(0, 10).str.to_date("%Y-%m-%d", strict=False))
        elif t == "datetime":
            conv.append(e.str.to_datetime("%Y-%m-%d %H:%M:%S", strict=False))
    return df.with_columns(conv) if conv else df


def _check_writable(path: str) -> None:
    d = os.path.dirname(os.path.abspath(path)) or "."
    if not os.path.isdir(d):
        raise MergeError(f"ไม่พบโฟลเดอร์ปลายทาง: {d}")
    if os.path.exists(path):
        try:
            with open(path, "ab"):
                pass
        except PermissionError:
            raise MergeError("บันทึกไม่ได้ — ไฟล์ปลายทางเปิดค้างอยู่ใน Excel หรือไม่มีสิทธิ์เขียน\nปิดไฟล์นั้นก่อน หรือบันทึกเป็นชื่อใหม่")


def _autowidth(df: pl.DataFrame) -> list[float]:
    widths = []
    head = df.head(300)
    for c in df.columns:
        vals = [len(str(v)) for v in head.get_column(c).to_list() if v is not None]
        w = max([len(c)] + vals) if vals else len(c)
        widths.append(min(max(8, w * 1.15 + 2), 60))
    return widths


FILL_BG = "#DCFCE7"   # ช่องที่ถูกเติม/เขียนทับจาก B
MISS_BG = "#FDE2E1"   # แถวที่ไม่พบใน B
NEW_BG = "#FFF2CC"    # แถวที่มีเฉพาะใน B
MISMATCH_BG = "#FFE0B2"  # ผลเทียบที่ค่าไม่ตรงกัน


def _protect_sheets(sheets, protect):
    if protect is None or not protect.active():
        return sheets
    from .protect import ProtectError, protect_frame
    try:
        protect.validate()
        tools: dict = {}
        return [(n, protect_frame(df, protect, tools)) for n, df in sheets]
    except ProtectError as e:
        raise MergeError(str(e))


def write_excel(res: MergeResult, path: str, summary_rows: list[tuple[str, str]],
                convert_types: bool = True, progress=None, cancel=None, protect=None) -> None:
    import xlsxwriter

    orig = excel_sheets(res)
    sheets = _protect_sheets(orig, protect)
    main_df = sheets[0][1]
    protected = set(protect.columns) if protect is not None and protect.active() else set()
    for name, df in sheets:
        if df.height + 1 > EXCEL_MAX_ROWS:
            raise MergeError(f"ชีต '{name}' มี {df.height:,} แถว เกินขีดจำกัดของ Excel (1,048,575 แถว)\nให้บันทึกเป็น CSV แทน")
    _check_writable(path)
    tmp = path + ".tmp-openthai"
    total = sum(df.height for _, df in sheets) or 1
    done = 0
    try:
        wb = xlsxwriter.Workbook(tmp, {"constant_memory": True, "strings_to_numbers": False,
                                       "strings_to_formulas": False, "strings_to_urls": False})
        f_head = wb.add_format({"bold": True, "bg_color": "#0F766E", "font_color": "#FFFFFF", "border": 1,
                                "border_color": "#0B5D57", "text_wrap": True, "valign": "vcenter"})
        numfmt = {0: None, 1: "dd/mm/yyyy", 2: "dd/mm/yyyy hh:mm:ss"}
        cache: dict = {}

        def fmt(bg, kind):
            k = (bg, kind)
            if k not in cache:
                props = {}
                if bg:
                    props["bg_color"] = bg
                if numfmt[kind]:
                    props["num_format"] = numfmt[kind]
                cache[k] = wb.add_format(props) if props else None
            return cache[k]

        row_bg = {ST_NOT_IN_B: MISS_BG, ST_NOT_IN_A: NEW_BG}
        types = decide_types([df for _, df in sheets], {res.status_col} | protected) if convert_types else {}
        for name, df in sheets:
            out = smart_types(df, types=types) if convert_types else df
            ws = wb.add_worksheet(name)
            ws.set_paper(9)           # A4
            ws.set_landscape()
            ws.fit_to_pages(1, 0)     # พิมพ์พอดีความกว้างหน้า
            ws.repeat_rows(0)
            ws.freeze_panes(1, 0)
            ws.set_row(0, 30)
            for ci, w in enumerate(_autowidth(df)):
                ws.set_column(ci, ci, w)
            for ci, c in enumerate(out.columns):
                ws.write_string(0, ci, c, f_head)
            kinds = [1 if out.schema[c] == pl.Date else 2 if out.schema[c] == pl.Datetime else 0 for c in out.columns]
            main = df is main_df
            st_idx = out.columns.index(res.status_col) if (main and res.status_col in out.columns) else -1
            mask_idx = []
            if main and res.fill_mask is not None:
                mask_idx = [(out.columns.index(c), res.fill_mask.get_column(c).to_list(), FILL_BG)
                            for c in res.fill_mask.columns if c in out.columns]
            if main and res.mismatch_mask is not None:
                mask_idx += [(out.columns.index(c), res.mismatch_mask.get_column(c).to_list(), MISMATCH_BG)
                             for c in res.mismatch_mask.columns if c in out.columns]
            ncol = out.width
            plain = [fmt(None, kinds[ci]) for ci in range(ncol)]
            by_bg = {bgc: [fmt(bgc, kinds[ci]) for ci in range(ncol)] for bgc in (MISS_BG, NEW_BG)}
            hl = {bgc: [fmt(bgc, kinds[ci]) for ci in range(ncol)] for bgc in (FILL_BG, MISMATCH_BG)}
            w_str, w_num, w_dt, w_blank = ws.write_string, ws.write_number, ws.write_datetime, ws.write_blank
            date_cols = {ci for ci in range(ncol) if kinds[ci] == 1}
            for ri, row in enumerate(out.iter_rows(), start=1):
                bg = row_bg.get(row[st_idx]) if st_idx >= 0 else None
                fl = by_bg[bg] if bg else plain
                if mask_idx:
                    marked = [(ci, c) for ci, m, c in mask_idx if m[ri - 1]]
                    if marked:
                        fl = list(fl)
                        for ci, c in marked:
                            fl[ci] = hl[c][ci]
                        bg = bg or FILL_BG
                for ci, v in enumerate(row):
                    f = fl[ci]
                    if v is None:
                        if bg and f is not None and (fl is not plain):
                            w_blank(ri, ci, None, f)
                        continue
                    if isinstance(v, str):
                        w_str(ri, ci, v, f)
                    elif ci in date_cols:
                        w_dt(ri, ci, _dt.datetime(v.year, v.month, v.day), f)
                    elif isinstance(v, (int, float)):
                        w_num(ri, ci, v, f)
                    else:
                        w_dt(ri, ci, v, f)
                if ri % 2000 == 0:
                    if cancel is not None and cancel():
                        raise Cancelled("ยกเลิกการบันทึกแล้ว (ไม่มีไฟล์ใดถูกเขียนทับ)")
                    if progress:
                        progress((done + ri) / total)
            done += df.height
            ws.autofilter(0, 0, max(df.height, 1), max(out.width - 1, 0))

        ws = wb.add_worksheet("สรุป")
        f_b = wb.add_format({"bold": True, "font_color": "#0F766E"})
        ws.set_column(0, 0, 38)
        ws.set_column(1, 1, 90)
        for ri, (k, v) in enumerate(summary_rows):
            ws.write_string(ri, 0, k, f_b if v == "" else None)
            ws.write_string(ri, 1, v)
        wb.close()
        os.replace(tmp, path)
    except MergeError:
        raise
    except PermissionError:
        raise MergeError("บันทึกไม่ได้ — ไฟล์ปลายทางเปิดค้างอยู่ใน Excel หรือไม่มีสิทธิ์เขียน")
    except OSError as e:
        raise MergeError(f"บันทึกไม่ได้: {e}")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    if progress:
        progress(1.0)


def write_csv(df: pl.DataFrame, path: str, protect=None) -> None:
    df = _protect_sheets([("x", df)], protect)[0][1]
    _check_writable(path)
    tmp = path + ".tmp-openthai"
    try:
        df.write_csv(tmp, include_bom=True)  # BOM ให้ Excel เปิดภาษาไทยได้ถูก
        os.replace(tmp, path)
    except PermissionError:
        raise MergeError("บันทึกไม่ได้ — ไฟล์ปลายทางเปิดค้างอยู่ หรือไม่มีสิทธิ์เขียน")
    except OSError as e:
        raise MergeError(f"บันทึกไม่ได้: {e}")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def summary_rows(res: MergeResult, st: MergeSettings, file_a: str, file_b: str,
                 protect=None) -> list[tuple[str, str]]:
    from . import APP_NAME, __version__, CREDIT
    s = res.stats
    rows = [
        (f"{APP_NAME} {__version__}", ""),
        ("วันเวลาที่สร้าง", _dt.datetime.now().strftime("%d/%m/%Y %H:%M")),
        ("ไฟล์ A", file_a), ("ไฟล์ B", file_b),
        ("วิธีรวม", JOIN_TYPES[st.how]),
    ]
    for i, p in enumerate(st.pairs, 1):
        extra = ""
        if p.kind == "digits":
            extra = " (ตัด 0 นำหน้า)" if p.width <= 0 else f" (เติม 0 ให้ครบ {p.width} หลัก)"
        elif p.kind == "date" and p.tolerance > 0:
            extra = f" (ยอมให้ต่างกัน ±{p.tolerance} วัน)"
        elif p.kind == "date_range":
            extra = f" (A อยู่ระหว่าง B[{p.col_b}] ถึง B[{p.col_b2}])"
        elif p.kind == "fuzzy":
            extra = f" (คะแนนความเหมือนอย่างน้อย {p.threshold})"
        rows.append((f"key {i}", f"A[{p.col_a}] = B[{p.col_b}] — {KEY_TYPES[p.kind]}{extra}"))
    if st.how in ("left", "inner", "full"):
        rows.append(("เมื่อ key ใน B ซ้ำ", DUP_MODES[st.dup_mode]))
        for cb_, ca_ in (st.targets or {}).items():
            if ca_:
                rows.append((f"เติมข้อมูล {cb_} (B) → {ca_} (A)",
                             ("เขียนทับค่าเดิม" if st.overwrite else "เติมเฉพาะช่องที่ว่าง")
                             + f" — {s.get('filled', {}).get(ca_, 0):,} ช่อง (ระบายสีเขียว)"))
        for name, n in s.get("compare", {}).items():
            rows.append((name, f"ค่าไม่ตรงกัน {n:,} แถว (ระบายสีส้ม, ดูชีต ค่าไม่ตรงกัน)"))
    if protect is not None and protect.active():
        from .protect import METHODS
        rows.append(("การปกป้องข้อมูลส่วนบุคคล", ""))
        for col, m in protect.columns.items():
            if m in METHODS:
                rows.append((f"คอลัมน์ {col}", METHODS[m]))
        rows.append(("หมายเหตุ", "ไม่มีการบันทึกรหัสผ่านหรือรหัสลับไว้ในไฟล์นี้หรือในโปรแกรม"))
    rows += [
        ("ผลการจับคู่", ""),
        ("แถวในไฟล์ A", f"{s['rows_a']:,}"),
        ("แถวในไฟล์ B", f"{s['rows_b']:,}"),
        ("แถวของ A ที่พบใน B", f"{s['matched_a']:,}"),
        ("แถวของ A ที่ไม่พบใน B", f"{s['unmatched_a']:,}"),
        ("แถวของ B ที่ไม่พบใน A", f"{s['unmatched_b']:,}"),
        ("แถวในผลลัพธ์", f"{s['result_rows']:,}"),
    ]
    if res.warnings:
        rows.append(("ข้อควรระวัง", ""))
        rows += [(f"{i}.", w) for i, w in enumerate(res.warnings, 1)]
    rows += [("", ""), ("ผู้พัฒนา", CREDIT)]
    return rows


# ---------------------------------------------------------------- แม่แบบการตั้งค่า

TEMPLATE_VERSION = 1


def settings_to_dict(st: MergeSettings) -> dict:
    from dataclasses import asdict
    d = asdict(st)
    d["template_version"] = TEMPLATE_VERSION
    return d


def settings_from_dict(d: dict) -> MergeSettings:
    try:
        pairs = [KeyPair(**{k: v for k, v in p.items() if k in KeyPair.__dataclass_fields__}) for p in d.get("pairs", [])]
        kw = {k: v for k, v in d.items() if k in MergeSettings.__dataclass_fields__ and k != "pairs"}
        return MergeSettings(pairs=pairs, **kw)
    except (TypeError, AttributeError) as e:
        raise MergeError(f"ไฟล์แม่แบบไม่ถูกต้อง ({e})")


def decrypt_file(src: str, dst: str, password: str, progress=None) -> int:
    """ถอดรหัสทุกช่องที่เป็น ENC1:… ในทุกชีตของไฟล์ แล้วบันทึกเป็นไฟล์ใหม่ — คืนจำนวนช่องที่ถอด"""
    from .protect import Decryptor, ProtectError, decrypt_frame
    if os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst)):
        raise MergeError("ห้ามบันทึกทับไฟล์ต้นฉบับ — ตั้งชื่อไฟล์ใหม่")
    dec = Decryptor(password)
    names = list_sheets(src) if file_kind(src) == "excel" else [None]
    out, total = [], 0
    try:
        for i, n in enumerate(names):
            df = load_table(src, n, 1)
            df, k = decrypt_frame(df, dec)
            total += k
            out.append((n or "ข้อมูล", df))
            if progress:
                progress((i + 1) / len(names) * 0.5)
    except ProtectError as e:
        raise MergeError(str(e))
    if total == 0:
        raise MergeError("ไม่พบข้อมูลที่เข้ารหัส (ENC1:…) ในไฟล์นี้")
    if dst.lower().endswith(".csv"):
        write_csv(out[0][1], dst)
    else:
        _check_writable(dst)
        import xlsxwriter
        tmp = dst + ".tmp-openthai"
        try:
            wb = xlsxwriter.Workbook(tmp, {"constant_memory": True, "strings_to_numbers": False,
                                           "strings_to_formulas": False, "strings_to_urls": False})
            head = wb.add_format({"bold": True, "bg_color": "#0F766E", "font_color": "#FFFFFF"})
            for name, df in out:
                ws = wb.add_worksheet(name[:31])
                ws.freeze_panes(1, 0)
                for ci, c in enumerate(df.columns):
                    ws.write_string(0, ci, c, head)
                for ri, row in enumerate(df.iter_rows(), start=1):
                    for ci, v in enumerate(row):
                        if v is not None:
                            ws.write_string(ri, ci, str(v))
            wb.close()
            os.replace(tmp, dst)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
    if progress:
        progress(1.0)
    return total
