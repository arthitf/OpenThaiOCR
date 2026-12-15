"""ทดสอบตัวเองในโปรแกรมที่ build แล้ว:  OpenThaiMerge --selftest
ทดสอบทั้ง engine และหน้าจอ (offscreen) ตั้งแต่เปิดไฟล์ → ตรวจสอบ → บันทึก → อ่านผลกลับ
"""
from __future__ import annotations

import os
import sys
import tempfile
import time


def _make_inputs(d: str) -> tuple[str, str]:
    import xlsxwriter
    a = os.path.join(d, "ไฟล์ A ทดสอบ.xlsx")
    wb = xlsxwriter.Workbook(a)
    ws = wb.add_worksheet("ข้อมูล")
    ws.write_row(0, 0, ["รายงานทดสอบ"])
    ws.write_row(1, 0, ["PID", "HCODE", "วันที่", "ยอดเงิน"])
    rows = [("1-1111-11111-11-1", "04223", "05/01/2569", 100),
            ("2222222222222", "10670", "2026-01-06", 200.5),
            ("3333333333333", "10671", "7 ม.ค. 2569", 300)]
    for i, r in enumerate(rows, start=2):
        ws.write_string(i, 0, r[0])
        ws.write_string(i, 1, r[1])
        ws.write_string(i, 2, r[2])
        ws.write_number(i, 3, r[3])
    wb.close()
    b = os.path.join(d, "ไฟล์ B ทดสอบ.csv")
    with open(b, "w", encoding="cp874", newline="") as f:
        f.write("CID,HMAIN,สิทธิ\r\n1111111111111,4223,UCS\r\n2222222222222.0,10670,OFC\r\n9999999999999,1,SSS\r\n")
    return a, b


def run() -> int:
    t0 = time.time()
    ok = True
    lines: list[str] = []

    def out(msg):
        lines.append(msg)
        if sys.stdout is not None:  # exe แบบ windowed บน Windows ไม่มี stdout
            try:
                print(msg, flush=True)
            except Exception:  # noqa: BLE001
                pass

    def check(cond, label):
        nonlocal ok
        out(("  OK   " if cond else "  FAIL ") + label)
        ok = ok and bool(cond)

    try:
        _body(check, out)
    except Exception:  # noqa: BLE001
        import traceback
        out(traceback.format_exc())
        ok = False
    out(f"{'PASS' if ok else 'FAIL'} in {time.time() - t0:.1f}s")
    dest = os.environ.get("OPENTHAI_MERGE_SELFTEST")
    if dest:
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "selftest.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(reversed(lines[-1:])) + "\n" + "\n".join(lines[:-1]) + "\n")
    return 0 if ok else 1


def _body(check, out):
    from . import __version__
    from . import engine as E
    out(f"OpenThai Merge {__version__} self-test")

    with tempfile.TemporaryDirectory() as d:
        a, b = _make_inputs(d)
        # ---- engine
        check(E.list_sheets(a) == ["ข้อมูล"], "อ่านรายชื่อชีต (ชื่อไฟล์ภาษาไทย/มีเว้นวรรค)")
        da = E.load_table(a, "ข้อมูล", 2)
        db = E.load_table(b, None, 1)
        check(da.height == 3 and db.height == 3, "อ่าน xlsx และ csv (cp874)")
        st = E.MergeSettings([E.KeyPair("PID", "CID", "digits", 0)], "left", ["HMAIN", "สิทธิ"])
        r = E.merge(da, db, st)
        check(r.stats["matched_a"] == 2 and r.stats["unmatched_b"] == 1, "จับคู่ด้วยเลขบัตร (ขีด / .0)")
        st2 = E.MergeSettings([E.KeyPair("HCODE", "HMAIN", "digits", 5)], "inner")
        check(E.merge(da, db, st2).result.height == 2, "จับคู่รหัสที่มี 0 นำหน้า (เติม 0)")
        check(E.parse_date("7 ม.ค. 2569") == "2026-01-07", "อ่านวันที่ภาษาไทย พ.ศ.")
        out = os.path.join(d, "ผลลัพธ์ ทดสอบ.xlsx")
        E.write_excel(r, out, E.summary_rows(r, st, a, b))
        back = E.load_table(out, "ผลลัพธ์", 1)
        check(back.height == 3 and back["HMAIN"].to_list()[:2] == ["4223", "10670"], "บันทึก Excel แล้วอ่านกลับถูกต้อง")
        check(back["PID"].to_list()[1] == "2222222222222", "เลข 13 หลักยังเป็นข้อความ")
        check(E.list_sheets(out) == ["ผลลัพธ์", "ไม่พบใน B", "ไม่พบใน A", "สรุป"], "มีชีตสรุป/ไม่พบครบ")
        import polars as pl
        fa = pl.DataFrame({"K": ["1", "2"], "TEL": ["081", None]})
        fb = pl.DataFrame({"K": ["1", "2", "2"], "TEL": ["089", "082", "083"]})
        fr = E.merge(fa, fb, E.MergeSettings([E.KeyPair("K", "K")], "left", ["TEL"], dup_mode="first",
                                             targets={"TEL": "TEL"}))
        check(fr.result["TEL"].to_list() == ["081", "082"] and fr.dups_b.height == 2,
              "เติมช่องว่างจาก B + key ซ้ำใช้แถวแรก")
        check(E.guess_kind(["05/01/2569", "6 ม.ค. 2569"], "x")[0] == "date"
              and E.guess_kind(["1,200.50"], "ยอดเงิน")[0] == "number"
              and E.guess_kind(["นายสมชาย", "น.ส.สมศรี"], "x")[0] == "name", "เดาชนิด key อัตโนมัติ")
        cmpr = E.merge(pl.DataFrame({"K": ["1", "2"], "AMT": ["100", "50"]}), pl.DataFrame({"K": ["1", "2"], "PAID": ["100", "40"]}),
                       E.MergeSettings([E.KeyPair("K", "K")], "left", [], compares={"PAID": "AMT"}))
        check(cmpr.stats["mismatch_rows"] == 1, "เทียบค่าหลังจับคู่ (ค่าไม่ตรงกัน 1 แถว)")
        tol = E.merge(pl.DataFrame({"K": ["1"], "D": ["05/01/2569"]}), pl.DataFrame({"K": ["1"], "D": ["2026-01-07"]}),
                      E.MergeSettings([E.KeyPair("K", "K"), E.KeyPair("D", "D", "date", tolerance=3)], "inner"))
        check(tol.result.height == 1, "จับคู่วันที่ ±3 วัน")
        fz = E.merge(pl.DataFrame({"N": ["นายสมชาย ใจดี"]}), pl.DataFrame({"N": ["สมชาย ใจดีย์"]}),
                     E.MergeSettings([E.KeyPair("N", "N", "fuzzy", threshold=80)], "inner"))
        check(fz.result.height == 1, "จับคู่ชื่อใกล้เคียง (fuzzy)")
        from .protect import ProtectSpec
        encp = os.path.join(d, "เข้ารหัส.xlsx")
        spec = ProtectSpec({"PID": "encrypt", "สิทธิ": "mask"}, password="selftest-pw")
        E.write_excel(r, encp, E.summary_rows(r, st, a, b, spec), protect=spec)
        check(E.load_table(encp, "ผลลัพธ์")["PID"].to_list()[0].startswith("ENC1:"), "เข้ารหัสคอลัมน์ (AES-256)")
        decp = os.path.join(d, "ถอดรหัส.xlsx")
        check(E.decrypt_file(encp, decp, "selftest-pw") >= 3
              and E.load_table(decp, "ผลลัพธ์")["PID"].to_list()[0] == "1-1111-11111-11-1", "ถอดรหัสไฟล์ด้วยรหัสผ่าน")
        outc = os.path.join(d, "ผล.csv")
        E.write_csv(r.result, outc)
        check(open(outc, "rb").read(3) == b"\xef\xbb\xbf", "CSV มี BOM (Excel เปิดภาษาไทยได้)")

        # ---- GUI (offscreen)
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        os.environ["OPENTHAI_MERGE_NO_DIALOG"] = "1"
        from PySide6.QtCore import QSettings
        QSettings.setDefaultFormat(QSettings.IniFormat)
        QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, d)
        from .gui import MainWindow, create_app
        app = create_app(sys.argv[:1])
        w = MainWindow()
        w.show()

        def wait(cond, timeout=30):
            end = time.time() + timeout
            while time.time() < end:
                app.processEvents()
                if cond():
                    return True
                time.sleep(0.02)
            return False

        w.pa.open_path(a)
        w.pb.open_path(b)
        check(wait(lambda: w.pa.df is not None and w.pb.df is not None and not w._is_busy()), "หน้าจอ: เปิดไฟล์ A/B")
        w.pa.header.setValue(2)
        check(wait(lambda: w.pa.df is not None and "PID" in w.pa.df.columns and not w._is_busy()), "หน้าจอ: เปลี่ยนแถวหัวตาราง")
        check(wait(lambda: w.keys.rowCount() == 1), "หน้าจอ: แนะนำ key PID↔CID อัตโนมัติ")
        pairs = w.current_pairs()
        check(pairs and pairs[0].col_a == "PID" and pairs[0].col_b == "CID" and pairs[0].kind == "digits",
              f"หน้าจอ: key ที่แนะนำ = {pairs[0] if pairs else None}")
        w.dup.setCurrentIndex(w.dup.findData("first"))
        w.chk_count.setChecked(True)
        w.check()
        check(wait(lambda: w._result is not None and not w._is_busy()), "หน้าจอ: ตรวจสอบการจับคู่")
        check(E.COUNT_COL in w._result.result.columns, "หน้าจอ: คอลัมน์จำนวนที่พบใน B")
        check("จับคู่ได้ 2 จาก 3" in w.summary.toPlainText(), "หน้าจอ: สรุปผลถูกต้อง")
        gout = os.path.join(d, "จากหน้าจอ.xlsx")
        w.save_to(gout, "xlsx")
        check(wait(lambda: os.path.exists(gout) and not w._is_busy()), "หน้าจอ: บันทึก Excel")
        w.save_to(a, "xlsx")  # ต้องไม่ยอมบันทึกทับต้นฉบับ (ข้อความเตือนถูกปิดใน self-test)
        check(E.load_table(a, "ข้อมูล", 2).height == 3, "หน้าจอ: กันบันทึกทับไฟล์ต้นฉบับ")
        tpl = os.path.join(d, "แม่แบบ.otm.json")
        w.save_template_to(tpl)
        w.set_how("inner")
        w.dup.setCurrentIndex(w.dup.findData("all"))
        w.open_template(tpl)
        check(wait(lambda: w._pending_template is None and not w._is_busy())
              and w.current_how() == "left" and w.dup.currentData() == "first", "หน้าจอ: บันทึกและเปิดแม่แบบ")
        w.pa.header.setValue(1)   # แม่แบบมีแถวหัวตาราง = 2 → ต้องอ่านไฟล์ใหม่แล้วค่อยใช้แม่แบบ
        check(wait(lambda: w.pa.df is not None and "PID" not in w.pa.df.columns and not w._is_busy()), "หน้าจอ: เปลี่ยนแถวหัวตารางกลับ")
        w.set_how("inner")
        w.open_template(tpl)
        check(wait(lambda: w._pending_template is None and not w._is_busy())
              and w.pa.header.value() == 2 and w.current_how() == "left"
              and w.current_pairs()[0].col_a == "PID", "หน้าจอ: แม่แบบที่ต้องอ่านไฟล์ใหม่ก่อน")
        w.pb.open_paths([b, b])
        check(wait(lambda: w.pb.df is not None and w.pb.df.height == 6 and not w._is_busy()), "หน้าจอ: เปิดหลายไฟล์ต่อกัน")
        for how in ("inner", "full", "anti_a", "anti_b", "left"):
            w.set_how(how)
            app.processEvents()
        check(w.current_how() == "left" and w._result is None, "หน้าจอ: เปลี่ยนวิธีรวมแล้วต้องตรวจใหม่")
        for m in ("dark", "light"):
            w.set_theme(m)
        app.processEvents()
        check(True, "หน้าจอ: สลับธีม มืด/สว่าง")
        from .widgets import HelpDialog
        hd = HelpDialog(w)
        from PySide6.QtWidgets import QTextBrowser
        check("วิธีรวม 5 แบบ" in hd.findChild(QTextBrowser).toPlainText(),
              "หน้าจอ: คู่มือพร้อมภาพเปิดได้")
        hd.close()
        w.close()
