import datetime as dt
import os

import openpyxl
import polars as pl
import pytest

from openthai_merge import engine as E


def S(**cols):
    return pl.DataFrame({k: pl.Series(v, dtype=pl.String) for k, v in cols.items()})


# ---------- ปรับ key

@pytest.mark.parametrize("raw,width,exp", [
    ("1-2345-67890-12-3", 0, "1234567890123"),
    (" 1 2345 67890 12 3 ", 0, "1234567890123"),
    ("๑๒๓๔๕๖๗๘๙๐๑๒๓", 0, "1234567890123"),
    ("1234567890123.0", 0, "1234567890123"),
    ("1.23456789012E+12", 0, "1234567890120"),
    ("04223", 0, "4223"),
    ("4223", 5, "04223"),
    ("04223", 5, "04223"),
    ("000", 0, "0"),
    ("N/A", 0, None),
    ("", 0, None),
    ("​10670﻿", 0, "10670"),
])
def test_digits(raw, width, exp):
    assert E.normalize_value(raw, "digits", width)[0] == exp


@pytest.mark.parametrize("raw,exp", [
    ("2026-01-05 00:00:00", "2026-01-05"),
    ("2026-01-05", "2026-01-05"),
    ("05/01/2569", "2026-01-05"),
    ("5/1/2026", "2026-01-05"),
    ("05-01-69", "2026-01-05"),
    ("20260105", "2026-01-05"),
    ("25690105", "2026-01-05"),
    ("2569-01-05", "2026-01-05"),
    ("46027", "2026-01-05"),
    ("5 ม.ค. 2569", "2026-01-05"),
    ("5 มกราคม 2569", "2026-01-05"),
    ("๕ ม.ค. ๖๙", "2026-01-05"),
    ("5 Jan 2026", "2026-01-05"),
    ("31/02/2569", None),
    ("ไม่ระบุ", None),
])
def test_date(raw, exp):
    assert E.parse_date(raw) == exp


def test_text_and_exact():
    assert E.normalize_value(" นาย  สมชาย ", "text")[0] == "นายสมชาย"
    assert E.normalize_value("hn-001", "text")[0] == "HN001"
    assert E.normalize_value("น้ํา", "text")[0] == "น้ำ"  # สระอำแบบแยก ํ+า
    assert E.normalize_value(" A b ", "exact")[0] == "A b"


# ---------- จับคู่

def base_ab():
    a = S(PID=["1-1111-11111-11-1", "2222222222222", "3333333333333", None, "5555555555555"],
          NAME=["ก", "ข", "ค", "ง", "จ"])
    b = S(CID=["1111111111111", "2222222222222.0", "2222222222222", "9999999999999"],
          HMAIN=["10670", "10671", "10672", "10673"], NAME=["x", "y", "z", "w"])
    return a, b


def test_left_join_with_dup_and_null():
    a, b = base_ab()
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "CID")], "left"))
    df = r.result
    # แถว 2222 ถูกทำซ้ำ 2 แถว -> 6 แถว
    assert df.height == 6
    assert df.columns == ["PID", "NAME", "HMAIN", "NAME (B)", E.STATUS_COL]
    assert df.get_column("PID").to_list()[:3] == ["1-1111-11111-11-1", "2222222222222", "2222222222222"]
    assert df.filter(pl.col(E.STATUS_COL) == E.ST_MATCH).height == 3
    s = r.stats
    assert (s["matched_a"], s["unmatched_a"], s["unmatched_b"]) == (2, 3, 1)
    assert s["null_key_a"] == 1 and s["dup_b_keys"] == 1
    assert any("key ซ้ำ" in w for w in r.warnings)
    # ลำดับแถวของ A คงเดิม
    assert df.get_column("NAME").to_list() == ["ก", "ข", "ข", "ค", "ง", "จ"]


def test_null_keys_never_match():
    a = S(K=[None, "", "1"], V=["a", "b", "c"])
    b = S(K=[None, " ", "1"], W=["x", "y", "z"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K")], "inner"))
    assert r.result.height == 1


def test_all_join_types():
    a, b = base_ab()
    p = [E.KeyPair("PID", "CID")]
    h = {how: E.merge(a, b, E.MergeSettings(p, how)).result.height for how in E.JOIN_TYPES}
    assert h == {"left": 6, "inner": 3, "full": 7, "anti_a": 3, "anti_b": 1}
    ab = E.merge(a, b, E.MergeSettings(p, "anti_b")).result
    assert ab.columns == b.columns and ab["CID"].to_list() == ["9999999999999"]


def test_multi_key_and_date_and_zero_pad():
    a = S(HCODE=["04223", "10670"], DATE=["05/01/2569", "2026-02-01 00:00:00"], AMT=["10", "20"])
    b = S(HC=["4223", "10670"], D=["2026-01-05", "01/02/2569"], PAID=["1", "2"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("HCODE", "HC", "digits", 5),
                                       E.KeyPair("DATE", "D", "date")], "left", show_keys=True))
    assert r.stats["matched_a"] == 2
    assert r.result["PAID"].to_list() == ["1", "2"]
    assert r.result["KEY_HCODE"].to_list() == ["04223", "10670"]


def test_selected_b_columns_and_errors():
    a, b = base_ab()
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "CID")], "left", b_columns=["HMAIN"]))
    assert r.result.columns == ["PID", "NAME", "HMAIN", E.STATUS_COL]
    with pytest.raises(E.MergeError):
        E.merge(a, b, E.MergeSettings([], "left"))
    with pytest.raises(E.MergeError):
        E.merge(a, b, E.MergeSettings([E.KeyPair("XX", "CID")], "left"))
    with pytest.raises(E.MergeError):
        E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "CID")], "left", b_columns=["nope"]))


def test_status_name_collision():
    a = S(K=["1"], **{E.STATUS_COL: ["x"]})
    b = S(K=["1"], V=["v"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K")], "left"))
    assert r.result[E.STATUS_COL].to_list() == ["x"]          # ข้อมูลเดิมไม่หาย
    assert r.result[r.status_col].to_list() == [E.ST_MATCH]
    assert r.status_col != E.STATUS_COL


def test_empty_b():
    a, _ = base_ab()
    b = S(CID=[], V=[])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "CID")], "left"))
    assert r.result.height == 5 and r.stats["matched_a"] == 0


# ---------- โหลดไฟล์

def test_load_excel_header_row_and_empty(tmp_path):
    p = tmp_path / "ข้อมูล ทดสอบ.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["รายงานประจำเดือน"])
    ws.append(["PID", None, "PID", "DATE"])
    ws.append([1234567890123, "04223", 5, dt.datetime(2026, 1, 5)])
    ws.append([None, None, None, None])
    ws.append(["x", 1.5, None, None])
    wb.create_sheet("ชีต 2").append(["a"])
    wb.save(p)
    assert E.list_sheets(str(p)) == ["Sheet", "ชีต 2"]
    df = E.load_table(str(p), "Sheet", 2)
    assert df.columns == ["PID", "คอลัมน์ B", "PID_1", "DATE"]
    assert df.height == 2
    assert df.row(0) == ("1234567890123", "04223", "5", "2026-01-05 00:00:00")


@pytest.mark.parametrize("enc,sep", [("utf-8-sig", ","), ("cp874", "|"), ("utf-8", "\t")])
def test_load_csv(tmp_path, enc, sep):
    p = tmp_path / "f.csv"
    text = f"หัวรายงาน\nPID{sep}ชื่อ\n0012{sep}สมชาย\n0013{sep}\"สม{sep}หญิง\"\n"
    p.write_bytes(text.encode(enc))
    df = E.load_table(str(p), None, 2)
    assert df.columns == ["PID", "ชื่อ"]
    assert df["PID"].to_list() == ["0012", "0013"]
    assert df["ชื่อ"].to_list()[1] == f"สม{sep}หญิง"


def test_load_errors(tmp_path):
    with pytest.raises(E.MergeError):
        E.load_table(str(tmp_path / "none.xlsx"))
    p = tmp_path / "empty.xlsx"
    p.write_bytes(b"")
    with pytest.raises(E.MergeError):
        E.load_table(str(p))
    p = tmp_path / "fake.xlsx"
    p.write_bytes(b"not an excel file at all")
    with pytest.raises(E.MergeError):
        E.load_table(str(p))
    p = tmp_path / "x.pdf"
    p.write_bytes(b"%PDF")
    with pytest.raises(E.MergeError):
        E.load_table(str(p))


# ---------- บันทึก

def test_write_excel_roundtrip(tmp_path):
    a = S(PID=["1111111111111", "2222222222222"], HCODE=["04223", "10670"], AMT=["12.5", "100"],
          D=["2026-01-05 00:00:00", None])
    b = S(PID=["1111111111111", "3333333333333"], X=["ok", "new"])
    st = E.MergeSettings([E.KeyPair("PID", "PID")], "left")
    r = E.merge(a, b, st)
    out = tmp_path / "ผล ลัพธ์.xlsx"
    E.write_excel(r, str(out), E.summary_rows(r, st, "a.xlsx", "b.xlsx"))
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["ผลลัพธ์", "ไม่พบใน B", "ไม่พบใน A", "สรุป"]
    ws = wb["ผลลัพธ์"]
    rows = list(ws.values)
    assert rows[0] == ("PID", "HCODE", "AMT", "D", "X", E.STATUS_COL)
    assert rows[1][0] == "1111111111111"          # 13 หลักยังเป็นข้อความ
    assert rows[1][1] == "04223"                  # 0 นำหน้ายังอยู่
    assert rows[1][2] == 12.5 and rows[2][2] == 100
    assert rows[1][3] == dt.datetime(2026, 1, 5)
    assert ws.cell(3, 1).fill.fgColor.rgb.endswith("FDE2E1")
    assert not os.path.exists(str(out) + ".tmp-openthai")


def test_write_csv_bom(tmp_path):
    out = tmp_path / "x.csv"
    E.write_csv(S(ก=["ข"]), str(out))
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")


def test_vector_path_equals_reference():
    vals = ["1-2345-67890-12-3", " 1 2345 ", "๑๒๓", "1234567890123.0", "1.23456789012E+12", "04223",
            "000", "N/A", "", None, "​10670﻿", "\xa0 12 \xa0", "hn-001", " นาย  สมชาย ", "12.50", "-5"]
    df = S(c=vals)
    for kind in ("digits", "text", "exact"):
        for w in (0, 5):
            notes = {}
            got = E._key_expr(df, "c", E.KeyPair("c", "c", kind, w), "k", notes).to_list()
            exp = [E.normalize_value(v, kind, w)[0] for v in vals]
            assert got == exp, (kind, w, list(zip(vals, got, exp)))


# ---------- ชนิด key ใหม่ / เดาชนิด

@pytest.mark.parametrize("raw,exp", [
    ("นาย สมชาย  ใจดี", "สมชายใจดี"), ("น.ส.สมหญิง ใจดี", "สมหญิงใจดี"), ("นางสาว สมศรี", "สมศรี"),
    ("ด.ช. ก้อง", "ก้อง"), ("Mr. John Smith", "JOHNSMITH"), ("สมชาย ใจดี", "สมชายใจดี"), ("นาย", "นาย"),
    ("นายสมชาย ใจดี", "สมชายใจดี"), ("นางรอง", "นางรอง"), ("นายิกา", "นายิกา"), ("นาง รอง", "รอง"),
    ("Mrinal Sen", "MRINALSEN"), ("MR SMITH", "SMITH"), ("นางสาวสมศรี", "สมศรี"),
])
def test_name(raw, exp):
    assert E.normalize_value(raw, "name")[0] == exp


@pytest.mark.parametrize("raw,exp", [
    ("1,234.50", "1234.5"), ("1234.5", "1234.5"), ("(100.00)", "-100"), ("฿ 2,000", "2000"),
    ("2,000 บาท", "2000"), ("0.00", "0"), ("-0", "0"), ("๑๐๐", "100"), ("1e3", "1000"),
])
def test_number(raw, exp):
    assert E.normalize_value(raw, "number")[0] == exp


def test_number_bad_value_warns():
    a = S(K=["abc", "10.0"])
    b = S(K=["10"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K", "number")], "left"))
    assert r.stats["matched_a"] == 1
    assert any("อ่านเป็นตัวเลขไม่ได้" in w for w in r.warnings)


@pytest.mark.parametrize("vals,col,exp", [
    (["1-1111-11111-11-1", "2222222222222"], "PID", "digits"),
    (["04223", "10670"], "HCODE", "digits"),
    (["05/01/2569", "2026-01-06", "7 ม.ค. 2569"], "x", "date"),
    (["20260105", "20260106"], "VSTDATE", "date"),
    (["1,200.50", "300"], "ยอดเงิน", "number"),
    (["นายก ข", "นางค ง", "น.ส.จ"], "x", "name"),
    (["HN-001", "A12"], "x", "text"),
    ([], "วันที่", "date"),
])
def test_guess_kind(vals, col, exp):
    assert E.guess_kind(vals, col)[0] == exp


def test_suggest_by_values():
    a = S(**{"เลขประจำตัว": ["1111111111111", "2222222222222", "3333333333333"], "x": ["1", "2", "3"]})
    b = S(CARD=["1-1111-11111-11-1", "2222222222222", "9"], y=["a", "b", "c"])
    best = E.suggest_by_values(a, b)
    assert best[:3] == ("เลขประจำตัว", "CARD", "digits")


# ---------- key ซ้ำ / เติมข้อมูล / นับ

def dup_ab():
    a = S(K=["1", "2", "3"], NAME=["ก", None, ""], PHONE=["081", None, "083"])
    b = S(K=["1", "1", "2", "4"], NAME=["ก-B", "ก2-B", "ข-B", "ง-B"], PHONE=["x1", "x1b", "x2", "x4"],
          V=["u1", "u1b", "u2", "u4"])
    return a, b


def test_dup_modes():
    a, b = dup_ab()
    p = [E.KeyPair("K", "K")]
    r_all = E.merge(a, b, E.MergeSettings(p, "left", ["V"], dup_mode="all")).result
    assert r_all.height == 4
    r_first = E.merge(a, b, E.MergeSettings(p, "left", ["V"], dup_mode="first")).result
    assert r_first["V"].to_list() == ["u1", "u2", None]
    r_last = E.merge(a, b, E.MergeSettings(p, "left", ["V"], dup_mode="last")).result
    assert r_last["V"].to_list() == ["u1b", "u2", None]
    r_cat = E.merge(a, b, E.MergeSettings(p, "left", ["V"], dup_mode="concat")).result
    assert r_cat["V"].to_list() == ["u1, u1b", "u2", None]
    full = E.merge(a, b, E.MergeSettings(p, "full", ["V"], dup_mode="first")).result
    assert full.height == 4                       # 1,2,3 + 4 (เฉพาะใน B)
    res = E.merge(a, b, E.MergeSettings(p, "left", ["V"], dup_mode="first"))
    assert res.stats["unmatched_b"] == 1 and res.stats["matched_b"] == 3
    assert res.dups_b.height == 2 and res.dups_b.columns[0] == "จำนวนซ้ำ"
    assert res.dups_b["V"].to_list() == ["u1", "u1b"]


def test_fill_blank_only_and_overwrite():
    a, b = dup_ab()
    p = [E.KeyPair("K", "K")]
    st = E.MergeSettings(p, "left", ["NAME", "PHONE", "V"], dup_mode="first",
                         targets={"NAME": "NAME", "PHONE": "PHONE"})
    r = E.merge(a, b, st)
    assert r.result.columns == ["K", "NAME", "PHONE", "V", E.STATUS_COL]
    assert r.result["NAME"].to_list() == ["ก", "ข-B", ""]       # แถว 3 ไม่พบใน B -> ยังว่าง
    assert r.result["PHONE"].to_list() == ["081", "x2", "083"]  # ค่าเดิมไม่ถูกทับ
    assert r.fill_mask["NAME"].to_list() == [False, True, False]
    assert r.stats["filled"] == {"NAME": 1, "PHONE": 1}
    st.overwrite = True
    r = E.merge(a, b, st)
    assert r.result["PHONE"].to_list() == ["x1", "x2", "083"]
    assert r.fill_mask["PHONE"].to_list() == [True, True, False]


def test_fill_into_key_rejected_and_anti_ignores_targets():
    a, b = dup_ab()
    with pytest.raises(E.MergeError):
        E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K")], "left", ["V"], targets={"V": "K"}))
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K")], "anti_a", ["V"], targets={"V": "NAME"}))
    assert r.result.columns == a.columns and r.fill_mask is None


def test_add_count():
    a, b = dup_ab()
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("K", "K")], "left", ["V"], dup_mode="first", add_count=True))
    assert r.result[E.COUNT_COL].to_list() == [2, 1, 0]


def test_excel_fill_color_and_dup_sheets(tmp_path):
    a, b = dup_ab()
    st = E.MergeSettings([E.KeyPair("K", "K")], "left", ["NAME", "V"], dup_mode="concat",
                         targets={"NAME": "NAME"}, add_count=True)
    r = E.merge(a, b, st)
    out = tmp_path / "o.xlsx"
    E.write_excel(r, str(out), E.summary_rows(r, st, "a", "b"))
    wb = openpyxl.load_workbook(out)
    assert "key ซ้ำใน B" in wb.sheetnames
    ws = wb["ผลลัพธ์"]
    assert ws.cell(3, 2).value == "ข-B"
    assert ws.cell(3, 2).fill.fgColor.rgb.endswith("DCFCE7")   # ช่องที่ถูกเติม = สีเขียว
    assert ws.cell(2, 2).fill.fgColor.rgb in ("00000000", None) or not ws.cell(2, 2).fill.fgColor.rgb.endswith("DCFCE7")


# ---------- บัคที่พบในรอบตรวจ (regression)

def test_csv_keeps_special_chars_and_dup_headers(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes('หัว\nPID,PID,,ชื่อ\n1,2,3,"x\x1cy"\n'.encode("utf-8"))
    df = E.load_table(str(p), None, 2)
    assert df.columns == ["PID", "PID_2", "คอลัมน์ C", "ชื่อ"]
    assert df.row(0) == ("1", "2", "3", "x\x1cy")      # เดิม splitlines ตัดเป็นบรรทัดใหม่


def test_csv_header_only(tmp_path):
    p = tmp_path / "h.csv"
    p.write_text("a,b\n", encoding="utf-8")
    df = E.load_table(str(p))
    assert df.columns == ["a", "b"] and df.height == 0


def test_code_columns_stay_text_in_every_sheet(tmp_path):
    a = S(PID=["1", "2"], AMT=["10.5", "3"])
    b = S(PID=["1", "1", "9"], HMAIN=["04223", "10670", "10671"], QTY=["5", "6", "7"])
    st = E.MergeSettings([E.KeyPair("PID", "PID")], "left", ["HMAIN", "QTY"], dup_mode="first")
    r = E.merge(a, b, st)
    out = tmp_path / "t.xlsx"
    E.write_excel(r, str(out), E.summary_rows(r, st, "a", "b"))
    wb = openpyxl.load_workbook(out)
    assert wb["ผลลัพธ์"]["C2"].value == "04223"
    assert wb["key ซ้ำใน B"]["C3"].value == "10670"          # เดิมกลายเป็นตัวเลขในชีตนี้
    assert wb["ผลลัพธ์"]["B2"].value == 10.5 and wb["ผลลัพธ์"]["D2"].value == 5
    assert wb["ผลลัพธ์"].page_setup.orientation == "landscape"


def test_excel_cancel_leaves_no_file(tmp_path):
    n = 10000
    a = S(K=[str(i) for i in range(n)], V=["x"] * n)
    b = S(K=[str(i) for i in range(0, n, 2)], W=["y"] * (n // 2))
    st = E.MergeSettings([E.KeyPair("K", "K")], "left")
    r = E.merge(a, b, st)
    out = tmp_path / "c.xlsx"
    out.write_bytes(b"old")                      # ไฟล์เดิมต้องไม่ถูกทับ
    calls = []
    with pytest.raises(E.Cancelled):
        E.write_excel(r, str(out), E.summary_rows(r, st, "a", "b"), cancel=lambda: calls.append(1) or True)
    assert out.read_bytes() == b"old"
    assert not os.path.exists(str(out) + ".tmp-openthai")


def test_estimate_and_row_limit():
    a = S(K=[str(i) for i in range(100)])
    r = E.merge(a, a, E.MergeSettings([E.KeyPair("K", "K")], "left"))
    assert 0 < E.estimate_excel_seconds(r) < 1
    assert E.excel_too_big(r) is None


def test_suggest_prefers_identifying_key_over_shared_code():
    # รหัสหน่วยบริการตรงกัน 100% แต่ซ้ำกันทั้งคอลัมน์ — ต้องเลือกเลขเฉพาะที่ระบุตัวได้
    a = S(**{"ID ผู้ป่วย": ["1100100001011", "1100100002022", "1100100003033", "1100100004044"],
             "รหัสหน่วย": ["04223", "10670", "4223", "10670"]})
    b = S(CID=["1100100001011", "1100100002022", "1100100002022", "1100100003033", "1100100009099"],
          HM=["04223", "10670", "10670", "04223", "10670"])
    best = E.suggest_by_values(a, b)
    assert best[:2] == ("ID ผู้ป่วย", "CID")
    assert E.key_uniqueness(a["รหัสหน่วย"], "digits") == 0.5


# ---------- v1.1: วันที่ ±วัน / ช่วงวันที่ / fuzzy / สรุปยอด / เทียบค่า / กันคู่ระเบิด

def test_date_tolerance_with_other_key_picks_nearest():
    a = S(PID=["1", "1", "2"], D=["05/01/2569", "20/01/2569", "05/01/2569"])
    b = S(PID=["1", "1", "2"], D=["2026-01-07", "2026-01-04", "2026-01-15"], X=["far", "near", "no"])
    st = E.MergeSettings([E.KeyPair("PID", "PID"), E.KeyPair("D", "D", "date", tolerance=3)], "left", ["X"],
                         dup_mode="first")
    r = E.merge(a, b, st)
    assert r.result["X"].to_list() == ["near", None, None]   # 4 ม.ค. ห่าง 1 วัน ใกล้กว่า 7 ม.ค.
    assert r.stats["matched_a"] == 1


def test_date_tolerance_only_key_uses_asof():
    a = S(D=["2026-01-01", "2026-01-10"])
    b = S(D=["2026-01-02", "2026-02-01"], X=["x", "y"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("D", "D", "date", tolerance=2)], "left", ["X"]))
    assert r.result["X"].to_list() == ["x", None]


def test_date_range():
    a = S(PID=["1", "1", "2", "3"], D=["2026-01-05", "2026-03-01", "2026-01-05", "2026-01-05"])
    b = S(PID=["1", "1", "2"], START=["01/01/2569", "01/02/2569", "10/01/2569"], END=["31/01/2569", None, "31/01/2569"],
          RIGHT=["UCS", "OFC", "SSS"])
    st = E.MergeSettings([E.KeyPair("PID", "PID"), E.KeyPair("D", "START", "date_range", col_b2="END")], "left", ["RIGHT"])
    r = E.merge(a, b, st)
    assert r.result["RIGHT"].to_list() == ["UCS", "OFC", None, None]   # สิ้นสุดว่าง = ยังมีผล
    with pytest.raises(E.MergeError):
        E.merge(a, b, E.MergeSettings([E.KeyPair("D", "START", "date_range")], "left"))


def test_fuzzy_names_with_and_without_block_key():
    a = S(H=["1", "1"], N=["นายสมชาย ใจดี", "นางสาวสมหญิง รักไทย"])
    b = S(H=["1", "1"], N=["สมชาย ใจดีย์", "สมหญิง รักไท"], X=["a", "b"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("H", "H"), E.KeyPair("N", "N", "fuzzy", threshold=80)], "left", ["X"],
                                      dup_mode="first"))
    assert r.result["X"].to_list() == ["a", "b"]
    assert E.SCORE_COL in r.result.columns and all(80 <= v < 100 for v in r.result[E.SCORE_COL].to_list())
    r2 = E.merge(a.select("N"), b.select("N", "X"),
                 E.MergeSettings([E.KeyPair("N", "N", "fuzzy", threshold=80)], "left", ["X"], dup_mode="first"))
    assert r2.result["X"].to_list() == ["a", "b"]
    r3 = E.merge(a.select("N"), b.select("N", "X"),
                 E.MergeSettings([E.KeyPair("N", "N", "fuzzy", threshold=99)], "left", ["X"]))
    assert r3.stats["matched_a"] == 0


def test_only_one_special_key():
    a = S(D=["2026-01-01"], N=["ก"])
    with pytest.raises(E.MergeError):
        E.merge(a, a, E.MergeSettings([E.KeyPair("D", "D", "date", tolerance=1), E.KeyPair("N", "N", "fuzzy")]))


def test_sum_mode():
    a = S(PID=["1", "2", "3"])
    b = S(PID=["1", "1", "2"], PAID=["1,000.50", "200", "50"], FUND=["UC", "OP", "UC"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "PID")], "left", ["PAID", "FUND"], dup_mode="sum",
                                      add_count=True))
    assert r.result["PAID"].to_list() == ["1200.5", "50", None]
    assert r.result["FUND"].to_list() == ["UC, OP", "UC", None]
    assert r.result[E.COUNT_COL].to_list() == [2, 1, 0]


def test_compare_values_and_mismatch_sheet(tmp_path):
    a = S(PID=["1", "2", "3", "4"], AMT=["1,000.00", "500", "70", "9"], HC=["04223", "10670", "10671", "1"])
    b = S(PID=["1", "2", "3"], PAID=["1000", "450.5", "70"], HM=["4223", "10670", "99999"])
    st = E.MergeSettings([E.KeyPair("PID", "PID")], "left", ["PAID"], compares={"PAID": "AMT", "HM": "HC"})
    r = E.merge(a, b, st)
    c1, c2 = "เทียบ AMT กับ PAID", "เทียบ HC กับ HM"
    assert r.result[c1].to_list()[0] == "ตรงกัน"
    assert r.result[c1].to_list()[1].startswith("ไม่ตรง: A=500 | B=450.5") and "ต่าง 49.5" in r.result[c1][1]
    assert r.result[c1].to_list()[3] is None                 # ไม่พบใน B → ไม่เทียบ
    assert r.result[c2].to_list()[:3] == ["ตรงกัน", "ตรงกัน", "ไม่ตรง: A=10671 | B=99999"]
    assert "HM" not in r.result.columns                     # เทียบอย่างเดียว ไม่ได้เลือกดึงมา
    assert r.mismatch.height == 2 and r.stats["mismatch_rows"] == 2
    out = tmp_path / "c.xlsx"
    E.write_excel(r, str(out), E.summary_rows(r, st, "a", "b"))
    wb = openpyxl.load_workbook(out)
    assert "ค่าไม่ตรงกัน" in wb.sheetnames
    ws = wb["ผลลัพธ์"]
    col = [c.value for c in ws[1]].index(c1) + 1
    assert ws.cell(3, col).fill.fgColor.rgb.endswith("FFE0B2")


def test_compare_before_fill_uses_original_a():
    a = S(PID=["1"], TEL=[None])
    b = S(PID=["1"], TEL=["081"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("PID", "PID")], "left", ["TEL"], targets={"TEL": "TEL"},
                                      compares={"TEL": "TEL"}))
    assert r.result["TEL"].to_list() == ["081"]
    assert r.result["เทียบ TEL กับ TEL"][0].startswith("ไม่ตรง: A=(ว่าง)")


def test_explosion_guard():
    n = 6000
    a = S(H=["1"] * n)
    with pytest.raises(E.MergeError, match="ซ้ำกันมาก"):
        E.merge(a, a, E.MergeSettings([E.KeyPair("H", "H")], "left"))


# ---------- v1.1: หลายไฟล์ / แม่แบบ / เข้ารหัส

def test_load_tables_concat(tmp_path):
    p1, p2 = tmp_path / "ม.ค.csv", tmp_path / "ก.พ.csv"
    p1.write_text("PID,AMT\n1,10\n", encoding="utf-8")
    p2.write_text("PID,AMT,NOTE\n2,20,x\n", encoding="cp874")
    df, warns = E.load_tables([str(p1), str(p2)])
    assert df.height == 2 and df.columns == ["PID", "AMT", E.SOURCE_COL, "NOTE"]
    assert df[E.SOURCE_COL].to_list() == ["ม.ค.csv", "ก.พ.csv"]
    assert any("NOTE" in w for w in warns)


def test_template_roundtrip():
    import json
    st = E.MergeSettings([E.KeyPair("A", "B", "date", tolerance=3)], "inner", ["X"], dup_mode="sum",
                         targets={"X": "Y"}, compares={"Z": "W"}, add_count=True)
    d = json.loads(json.dumps(E.settings_to_dict(st), ensure_ascii=False))
    assert E.settings_from_dict(d) == st
    with pytest.raises(E.MergeError):
        E.settings_from_dict({"pairs": [{"bogus": 1}]})


def test_protect_methods_and_decrypt(tmp_path):
    from openthai_merge.protect import ProtectSpec, mask_value, Pseudonymizer
    assert mask_value("1-1001-00001-01-1") == "1-1001-xxxxx-xx-1"
    assert mask_value("นายสมชาย ใจดี") == "นาxxxxxx ใจxx"
    assert mask_value("0812345678").startswith("08") and "x" in mask_value("0812345678")
    ps = Pseudonymizer("secret-123")
    assert ps("1-1001-00001-01-1") == ps("1100100001011") and ps("1") != ps("2")
    a = S(PID=["1100100001011", "2"], NAME=["สมชาย", None], TEL=["081", "082"])
    st = E.MergeSettings([E.KeyPair("PID", "PID")], "left", [])
    r = E.merge(a, a.select("PID"), st)
    spec = ProtectSpec({"PID": "encrypt", "NAME": "pseudonym", "TEL": "mask"}, password="pass-word-1", secret="s3cret-key")
    out = tmp_path / "enc.xlsx"
    E.write_excel(r, str(out), E.summary_rows(r, st, "a", "b", spec), protect=spec)
    back = E.load_table(str(out), "ผลลัพธ์")
    assert all(v.startswith("ENC1:") for v in back["PID"].to_list())
    assert back["NAME"].to_list()[0].startswith("ID-") and back["NAME"].to_list()[1] is None
    summ = E.load_table(str(out), "สรุป", 1)
    assert "AES-256-GCM" in " ".join(str(v) for v in summ.row(summ.height - 1) + tuple(summ.to_series(1).to_list()))
    dst = tmp_path / "dec.xlsx"
    n = E.decrypt_file(str(out), str(dst), "pass-word-1")
    assert n == 2 and E.load_table(str(dst), "ผลลัพธ์")["PID"].to_list() == ["1100100001011", "2"]
    with pytest.raises(E.MergeError, match="รหัสผ่านไม่ถูกต้อง"):
        E.decrypt_file(str(out), str(tmp_path / "x.xlsx"), "wrong-pass")
    with pytest.raises(E.MergeError, match="อย่างน้อย 8"):
        E.write_excel(r, str(tmp_path / "y.xlsx"), [], protect=ProtectSpec({"PID": "encrypt"}, password="123"))
    csvp = tmp_path / "enc.csv"
    E.write_csv(r.result, str(csvp), protect=spec)
    assert "ENC1:" in csvp.read_text(encoding="utf-8-sig")


# ---------- วันที่หลายรูปแบบ และไฟล์หนึ่งเป็นตัวเลข อีกไฟล์เป็นข้อความ

@pytest.mark.parametrize("raw", [
    "05/10/2569", "5/10/69", "2569-10-05", "05/10/2026", "5 ต.ค. 2569", "5 ตุลาคม 2569", "๕/๑๐/๒๕๖๙",
    "46300", "20261005", "25691005", "20261005103000", "2026-10-05T10:30:00+07:00",
    "05/10/2569 10.30 น.", "วันที่ 5 ต.ค. 2569", "วันจันทร์ที่ 5 ตุลาคม พ.ศ. 2569", "05-Oct-2026",
    "Oct 5, 2026", "Mon, 5 Oct 2026", "05/10/2569 (จันทร์)", "5-ต.ค.-69", "5.10.2569",
])
def test_date_formats(raw):
    assert E.parse_date(raw) == "2026-10-05"


def test_date_unparseable_stays_none():
    for raw in ("31/02/2569", "ไม่ระบุ", "13/13/2569", "-"):
        assert E.parse_date(raw) is None


def test_date_us_order_detected_per_column():
    a = S(D=["05/01/2569", "25/01/2569"])
    b = S(D=["1/5/2026", "1/25/2026", "12/31/2026"], X=["p", "q", "r"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("D", "D", "date")], "left"))
    assert r.result["X"].to_list() == ["p", "q"]
    assert any("เดือน/วัน/ปี" in w for w in r.warnings)


def test_bad_date_warning_shows_examples():
    a = S(D=["05/01/2569", "31/02/2569", "ไม่ระบุ"])
    b = S(D=["2026-01-05"], X=["p"])
    r = E.merge(a, b, E.MergeSettings([E.KeyPair("D", "D", "date")], "left"))
    w = next(w for w in r.warnings if "อ่านเป็นวันที่ไม่ได้" in w)
    assert '"31/02/2569"' in w and '"ไม่ระบุ"' in w


def test_number_float_artifacts_and_signs():
    for raw, exp in [("1200.4999999999998", "1200.5"), ("0.30000000000000004", "0.3"),
                     ("1,200-", "-1200"), ("−50", "-50"), ("1200", "1200")]:
        assert E.normalize_value(raw, "number")[0] == exp


def test_guess_mixed_excel_serial_and_text_dates():
    kind, _ = E.guess_kind(["46300", "46301", "46305"], "x", ["05/10/2569", "06/10/2569", "10/10/2569"], "y")
    assert kind == "date"


def test_suggest_pairs_number_vs_text_columns():
    a = S(SERVICE=["46300", "46301", "46305", "46310"], AMT=["1200.4999999999998", "850", "0", "99.5"])
    b = S(VISIT=["05/10/2569", "6 ต.ค. 69", "2026-10-10", "15/10/2569"], PAY=["1,200.50", "850.00", "0.00", "99.50"])
    ca, cb, kind, overlap = E.suggest_by_values(a, b)
    assert (ca, cb, kind) == ("SERVICE", "VISIT", "date") and overlap == 1.0
    ca, cb, kind, _ = E.suggest_by_values(a, b, exclude_a=["SERVICE"], exclude_b=["VISIT"])
    assert (ca, cb, kind) == ("AMT", "PAY", "number")


def test_excel_cells_vs_text_csv(tmp_path):
    """ไฟล์ A เป็น Excel ที่เก็บเป็นตัวเลข/วันที่จริง ไฟล์ B เป็น CSV ข้อความ"""
    pa = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["PID", "HCODE", "วันรับบริการ", "ยอด"])
    ws.append([1100100001011, 4223, dt.datetime(2026, 10, 5), 1200.5])
    ws.append([1100100002022, 10670, dt.datetime(2026, 10, 6, 14, 30), 850])
    ws.append([1100100003033, 4223, 46305, 0.1 + 0.2])   # วันที่เป็นเลข serial ไม่ได้จัดรูปแบบ
    wb.save(pa)
    pb = tmp_path / "b.csv"
    pb.write_text("CID,HMAIN,DATEADM,PAID,FUND\n"
                  "1-1001-00001-01-1,04223,05/10/2569,\"1,200.50\",UCS\n"
                  "1100100002022,10670,6 ต.ค. 69 14:30,850.00,OFC\n"
                  "1100100003033,04223,2026-10-10,0.30,SSS\n", encoding="utf-8-sig")
    a, b = E.load_table(str(pa), None, 1), E.load_table(str(pb), None, 1)
    st = E.MergeSettings([E.KeyPair("PID", "CID", "digits"), E.KeyPair("HCODE", "HMAIN", "digits"),
                          E.KeyPair("วันรับบริการ", "DATEADM", "date"), E.KeyPair("ยอด", "PAID", "number")],
                         "left", b_columns=["FUND"])
    r = E.merge(a, b, st)
    assert r.result["FUND"].to_list() == ["UCS", "OFC", "SSS"]
    assert not any("ไม่ได้" in w for w in r.warnings)
