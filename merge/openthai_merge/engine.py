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
}

DUP_MODES = {
    "all": "ใช้ทุกแถว (ทำซ้ำแถว A)",
    "first": "ใช้แถวแรกที่พบ",
    "last": "ใช้แถวสุดท้ายที่พบ",
    "concat": "รวมค่าในช่องเดียว (คั่นด้วย ,)",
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
    kind: str = "digits"   # digits | text | date | exact
    width: int = 0         # digits: 0 = ตัด 0 นำหน้า, >0 = เติม 0 ให้ครบ N หลัก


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

_D_YMD = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$")
_D_DMY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$")
_D_8 = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_D_SERIAL = re.compile(r"^\d{5}(\.\d+)?$")
_D_NAMED = re.compile(r"^(\d{1,2})\s*([^\d\s]+)\s*(\d{2}|\d{4})$")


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


def parse_date(s: str) -> str | None:
    """คืนค่า YYYY-MM-DD (ค.ศ.) หรือ None ถ้าอ่านไม่ออก — วันที่แบบ dd/mm/yyyy ตามแบบไทย"""
    s = _base_clean(s)
    if not s:
        return None
    m = _D_YMD.match(s)
    if m:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    m = _D_DMY.match(s)
    if m:
        return _mk_date(int(m[3]), int(m[2]), int(m[1]))
    m = _D_8.match(s)
    if m and int(m[1]) >= 1900:
        return _mk_date(int(m[1]), int(m[2]), int(m[3]))
    if _D_SERIAL.match(s):
        v = float(s)
        if 20000 < v < 80000:  # เลขวันที่แบบ Excel (ประมาณปี 1954–2119)
            return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).isoformat()
    m = _D_NAMED.match(s)
    if m:
        name = m[2].strip().lower().rstrip(".")
        mon = _TH_MONTHS.get(m[2].strip()) or _TH_MONTHS.get(name) or _EN_MONTHS.get(name[:3])
        if mon:
            return _mk_date(int(m[3]), mon, int(m[1]))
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


def normalize_value(s: str | None, kind: str, width: int = 0) -> tuple[str | None, str | None]:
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
        d = parse_date(s)
        return (d, None) if d else (re.sub(r"\s+", "", s).upper(), "date")
    if kind == "number":
        t = _NUM_CLEAN_RE.sub("", s)
        neg = t.startswith("(") and t.endswith(")")
        t = t.strip("()")
        try:
            d = Decimal(t)
            if not d.is_finite():
                raise InvalidOperation
            if neg:
                d = -d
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
    if hint == "date" and share(lambda v: parse_date(v) is not None) >= 0.8:
        return "date", "ชื่อคอลัมน์และค่าเป็นวันที่"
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
                out[c] = (kind, keys, key_uniqueness(df.get_column(c), kind))
        return out

    pa, pb = profile(a, set(exclude_a)), profile(b, set(exclude_b))
    best = None
    for ca, (ka, sa, qa) in pa.items():
        for cb, (kb, sb, qb) in pb.items():
            if ka != kb:
                continue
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


def _key_expr(df: pl.DataFrame, col: str, pair: KeyPair, out: str, notes: dict) -> pl.Series:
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
        notes[col] = (n_sci, 0, list(zip(sample["o"].to_list(), sample["n"].to_list())))
        return res

    uniq = ser.drop_nulls().unique()
    olds, news = [], []
    for v in uniq.to_list():
        k, note = normalize_value(v, pair.kind, pair.width)
        olds.append(v)
        news.append(k)
        if note in ("date", "num"):
            n_date += 1
    notes[col] = (n_sci, n_date, list(zip(olds, news)))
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


def merge(a: pl.DataFrame, b: pl.DataFrame, st: MergeSettings) -> MergeResult:
    if not st.pairs:
        raise MergeError("ยังไม่ได้เลือกคอลัมน์ที่ใช้จับคู่")
    if st.how not in JOIN_TYPES:
        raise MergeError(f"ไม่รู้จักวิธีรวม: {st.how}")
    for p in st.pairs:
        if p.col_a not in a.columns:
            raise MergeError(f"ไม่พบคอลัมน์ '{p.col_a}' ในไฟล์ A")
        if p.col_b not in b.columns:
            raise MergeError(f"ไม่พบคอลัมน์ '{p.col_b}' ในไฟล์ B")
        if p.kind not in KEY_TYPES:
            raise MergeError(f"ไม่รู้จักชนิด key: {p.kind}")

    if st.dup_mode not in DUP_MODES:
        raise MergeError(f"ไม่รู้จักวิธีจัดการ key ซ้ำ: {st.dup_mode}")

    keys = [f"__k{i}" for i in range(len(st.pairs))]
    notes_a, notes_b = {}, {}
    ka = [_key_expr(a, p.col_a, p, k, notes_a) for p, k in zip(st.pairs, keys)]
    kb = [_key_expr(b, p.col_b, p, k, notes_b) for p, k in zip(st.pairs, keys)]
    kinds = {p.col_a: p.kind for p in st.pairs} | {p.col_b: p.kind for p in st.pairs}

    key_a_cols = {p.col_a for p in st.pairs}
    key_b_cols = {p.col_b for p in st.pairs}
    if st.b_columns is None:
        b_cols = [c for c in b.columns if c not in key_b_cols]
    else:
        missing = [c for c in st.b_columns if c not in b.columns]
        if missing:
            raise MergeError("ไม่พบคอลัมน์ในไฟล์ B: " + ", ".join(missing))
        b_cols = list(dict.fromkeys(st.b_columns))
    targets = {}
    if st.how not in ("anti_a", "anti_b"):
        for cb_, ca_ in (st.targets or {}).items():
            if not ca_ or cb_ not in b_cols:
                continue
            if ca_ not in a.columns:
                raise MergeError(f"ไม่พบคอลัมน์ '{ca_}' ในไฟล์ A (ปลายทางของ '{cb_}')")
            if ca_ in key_a_cols:
                raise MergeError(f"ห้ามเติมข้อมูลลงคอลัมน์ key '{ca_}' — เลือกคอลัมน์อื่น")
            targets[cb_] = ca_

    # ตั้งชื่อคอลัมน์จาก B ที่ซ้ำกับ A
    status_col = _unique_name(STATUS_COL, set(a.columns))
    taken = set(a.columns) | {status_col}
    rename_b = {}
    for c in b_cols:
        new = f"__fill_src_{len(rename_b)}" if c in targets else (
            c if c not in taken else _unique_name(f"{c} (B)", taken))
        taken.add(new)
        rename_b[c] = new

    A = a.with_columns(ka).with_row_index("__ra").with_columns(pl.lit(True).alias("__inA"))
    B_all = b.with_columns(kb).with_row_index("__rb")
    nonnull = pl.all_horizontal([pl.col(k).is_not_null() for k in keys])
    Bsel = B_all.select(["__rb", *keys, *b_cols])
    if st.dup_mode in ("first", "last"):
        Bsel = pl.concat([Bsel.filter(nonnull).unique(subset=keys, keep=st.dup_mode, maintain_order=True),
                          Bsel.filter(~nonnull)]).sort("__rb")
    elif st.dup_mode == "concat":
        aggs = [pl.col("__rb").min()]
        for c in b_cols:
            v = pl.col(c).filter(pl.col(c).is_not_null() & (pl.col(c).str.strip_chars() != ""))
            aggs.append(v.unique(maintain_order=True).str.join(", ").alias(c))
        g = Bsel.filter(nonnull).group_by(keys, maintain_order=True).agg(aggs)
        g = g.with_columns([pl.when(pl.col(c) == "").then(None).otherwise(pl.col(c)).alias(c) for c in b_cols])
        Bsel = pl.concat([g.select(Bsel.columns), Bsel.filter(~nonnull)]).sort("__rb")
    B = Bsel.rename(rename_b).with_columns(pl.lit(True).alias("__inB"))

    j = A.join(B, on=keys, how="full", coalesce=True, nulls_equal=False, maintain_order="left_right")
    j = j.with_columns(
        pl.when(pl.col("__inA").is_not_null() & pl.col("__inB").is_not_null()).then(pl.lit(ST_MATCH))
        .when(pl.col("__inA").is_not_null()).then(pl.lit(ST_NOT_IN_B))
        .otherwise(pl.lit(ST_NOT_IN_A)).alias(status_col)
    ).sort(["__ra", "__rb"], nulls_last=True)

    # ---- สถิติ
    def null_keys(ks: list[pl.Series]) -> int:
        m = ks[0].is_null()
        for x in ks[1:]:
            m = m | x.is_null()
        return int(m.sum())

    def dups(df: pl.DataFrame, ks: list[pl.Series]) -> tuple[int, int, pl.DataFrame]:
        """แถวที่ key ซ้ำ เรียงตาม key ให้แถวที่ซ้ำกันอยู่ติดกัน พร้อมจำนวนครั้งที่ซ้ำ"""
        kdf = pl.DataFrame(ks).with_row_index("__r")
        cnt = kdf.drop_nulls(keys).group_by(keys).len("__n").filter(pl.col("__n") > 1)
        if cnt.height == 0:
            return 0, 0, df.clear()
        rows = (kdf.join(cnt, on=keys, how="inner").sort([*keys, "__r"])
                .select("__r", "__n").with_row_index("__o"))
        name = _unique_name("จำนวนซ้ำ", set(df.columns))
        out = (df.with_row_index("__r").join(rows, on="__r", how="inner").sort("__o")
               .select([pl.col("__n").alias(name), *[pl.col(c) for c in df.columns]]))
        return cnt.height, int(cnt["__n"].sum()), out

    a_matched_rows = int(j.filter(pl.col(status_col) == ST_MATCH).select(pl.col("__ra").n_unique()).item())
    dup_a_keys, dup_a_rows, dups_a = dups(a, ka)
    dup_b_keys, dup_b_rows, dups_b = dups(b, kb)

    only_a = j.filter(pl.col(status_col) == ST_NOT_IN_B).select(a.columns)
    a_keys = A.select(keys).drop_nulls().unique()
    only_b = B_all.join(a_keys, on=keys, how="anti", nulls_equal=False).sort("__rb").select(b.columns)
    b_matched_rows = b.height - only_b.height

    out_a_cols = list(a.columns)
    out_b_cols = [rename_b[c] for c in b_cols if c not in targets]
    key_cols_out = []
    if st.show_keys:
        for p in st.pairs:
            key_cols_out.append(_unique_name(f"KEY_{p.col_a}", taken))
            taken.add(key_cols_out[-1])
    count_col = None
    fill_mask = None
    filled: dict[str, int] = {}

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
        # เติม / เขียนทับคอลัมน์เดิมของ A ด้วยค่าจาก B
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
            cnt = B_all.filter(nonnull).group_by(keys).len("__cnt")
            r = r.join(cnt, on=keys, how="left", nulls_equal=False, maintain_order="left")
            count_col = _unique_name(COUNT_COL, taken)
            taken.add(count_col)
        sel = [pl.col(c) for c in out_a_cols] + [pl.col(c) for c in out_b_cols]
        sel += [pl.col(k).alias(n) for k, n in zip(keys, key_cols_out)]
        if count_col:
            sel.append(pl.col("__cnt").fill_null(0).alias(count_col))
        sel.append(pl.col(status_col))
        result = r.select(sel)
        if mask_cols:
            fm = {}
            for ca_, m in mask_cols:
                fm[ca_] = (fm[ca_] | r.get_column(m)) if ca_ in fm else r.get_column(m)
            fill_mask = pl.DataFrame([v.alias(k) for k, v in fm.items()])

    stats = {
        "rows_a": a.height, "rows_b": b.height,
        "null_key_a": null_keys(ka), "null_key_b": null_keys(kb),
        "matched_a": a_matched_rows, "unmatched_a": only_a.height,
        "matched_b": b_matched_rows, "unmatched_b": only_b.height,
        "dup_a_keys": dup_a_keys, "dup_a_rows": dup_a_rows,
        "dup_b_keys": dup_b_keys, "dup_b_rows": dup_b_rows,
        "result_rows": result.height, "result_cols": result.width,
        "filled": filled,
    }

    warnings = []
    if dup_b_keys and st.how in ("left", "inner", "full"):
        base = f"ไฟล์ B มี key ซ้ำ {dup_b_keys:,} ค่า ({dup_b_rows:,} แถว)"
        if st.dup_mode == "all":
            extra = result.height - a.height if st.how == "left" else 0
            warnings.append(base + " — แถวของ A ที่ตรงกับ key เหล่านี้จะถูกทำซ้ำ"
                            + (f" ผลลัพธ์จึงมี {result.height:,} แถว (มากกว่า A อยู่ {extra:,} แถว)" if extra > 0 else "")
                            + " · เปลี่ยนวิธีจัดการ key ซ้ำได้ที่ ② หรือดูชีต \"key ซ้ำใน B\"")
        else:
            warnings.append(base + f" — {DUP_MODES[st.dup_mode]} (รายการซ้ำทั้งหมดอยู่ในชีต \"key ซ้ำใน B\")")
    elif dup_b_keys:
        warnings.append(f"ไฟล์ B มี key ซ้ำ {dup_b_keys:,} ค่า ({dup_b_rows:,} แถว)")
    if dup_a_keys:
        warnings.append(f"ไฟล์ A มี key ซ้ำ {dup_a_keys:,} ค่า ({dup_a_rows:,} แถว) — ดูชีต \"key ซ้ำใน A\"")
    bad_msg = {"date": "อ่านเป็นวันที่ไม่ได้", "number": "อ่านเป็นตัวเลขไม่ได้"}
    for side, notes in (("A", notes_a), ("B", notes_b)):
        for col, (n_sci, n_bad, _) in notes.items():
            if n_sci:
                warnings.append(f"ไฟล์ {side} คอลัมน์ '{col}' มีตัวเลขแบบ E+ จำนวน {n_sci:,} ค่า — Excel อาจทำให้หลักท้ายหายไปแล้ว ควรตรวจแถวเหล่านี้")
            if n_bad:
                warnings.append(f"ไฟล์ {side} คอลัมน์ '{col}' มี {n_bad:,} ค่าที่{bad_msg.get(kinds.get(col), 'อ่านไม่ได้')} (ใช้ค่าเดิมจับคู่แทน)")
    if stats["null_key_a"]:
        warnings.append(f"ไฟล์ A มี {stats['null_key_a']:,} แถวที่ key ว่าง (จะไม่ถูกจับคู่)")
    if stats["null_key_b"]:
        warnings.append(f"ไฟล์ B มี {stats['null_key_b']:,} แถวที่ key ว่าง (จะไม่ถูกจับคู่)")
    if a.height and b.height and a_matched_rows == 0:
        warnings.append("ไม่มีแถวใดจับคู่ได้เลย — ลองตรวจว่าเลือกคอลัมน์ key และชนิด key ถูกต้อง")

    examples = []
    for side, notes in (("A", notes_a), ("B", notes_b)):
        for col, (_, _, pairs) in notes.items():
            shown = 0
            for old, new in pairs:
                if new is not None and old != new:
                    examples.append((f"{side}: {col}", old, new))
                    shown += 1
                    if shown >= 3:
                        break

    return MergeResult(result=result, only_a=only_a, only_b=only_b, stats=stats, warnings=warnings,
                       examples=examples, status_col=status_col, fill_mask=fill_mask,
                       dups_a=dups_a, dups_b=dups_b)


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


def write_excel(res: MergeResult, path: str, summary_rows: list[tuple[str, str]],
                convert_types: bool = True, progress=None, cancel=None) -> None:
    import xlsxwriter

    sheets = excel_sheets(res)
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
        types = decide_types([df for _, df in sheets], {res.status_col}) if convert_types else {}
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
            main = df is res.result
            st_idx = out.columns.index(res.status_col) if (main and res.status_col in out.columns) else -1
            mask_idx = []
            if main and res.fill_mask is not None:
                mask_idx = [(out.columns.index(c), res.fill_mask.get_column(c).to_list())
                            for c in res.fill_mask.columns if c in out.columns]
            ncol = out.width
            plain = [fmt(None, kinds[ci]) for ci in range(ncol)]
            by_bg = {bgc: [fmt(bgc, kinds[ci]) for ci in range(ncol)] for bgc in (MISS_BG, NEW_BG)}
            green = [fmt(FILL_BG, kinds[ci]) for ci in range(ncol)]
            w_str, w_num, w_dt, w_blank = ws.write_string, ws.write_number, ws.write_datetime, ws.write_blank
            date_cols = {ci for ci in range(ncol) if kinds[ci] == 1}
            for ri, row in enumerate(out.iter_rows(), start=1):
                bg = row_bg.get(row[st_idx]) if st_idx >= 0 else None
                fl = by_bg[bg] if bg else plain
                if mask_idx:
                    filled = [ci for ci, m in mask_idx if m[ri - 1]]
                    if filled:
                        fl = list(fl)
                        for ci in filled:
                            fl[ci] = green[ci]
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


def write_csv(df: pl.DataFrame, path: str) -> None:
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


def summary_rows(res: MergeResult, st: MergeSettings, file_a: str, file_b: str) -> list[tuple[str, str]]:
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
        rows.append((f"key {i}", f"A[{p.col_a}] = B[{p.col_b}] — {KEY_TYPES[p.kind]}{extra}"))
    if st.how in ("left", "inner", "full"):
        rows.append(("เมื่อ key ใน B ซ้ำ", DUP_MODES[st.dup_mode]))
        for cb_, ca_ in (st.targets or {}).items():
            if ca_:
                rows.append((f"เติมข้อมูล {cb_} (B) → {ca_} (A)",
                             ("เขียนทับค่าเดิม" if st.overwrite else "เติมเฉพาะช่องที่ว่าง")
                             + f" — {s.get('filled', {}).get(ca_, 0):,} ช่อง (ระบายสีเขียว)"))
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
