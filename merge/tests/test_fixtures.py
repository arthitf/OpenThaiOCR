"""ทดสอบกับไฟล์จำลองรูปแบบเดียวกับที่ระบบส่งออก (tests/fixtures — ข้อมูลสมมติ)"""
import os

import pytest

from openthai_merge import engine as E

F = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fx(name):
    return os.path.join(F, name)


@pytest.mark.parametrize("name", ["eclaim_rep.xlsx", "eclaim_rep.xls"])
def test_eclaim_report_with_title_rows_and_total(name):
    if not os.path.exists(fx(name)):
        pytest.skip("ไม่มีไฟล์ .xls")
    df = E.load_table(fx(name), "REP", 4)
    assert df.columns[:6] == ["ลำดับ", "REP No.", "TRAN_ID", "HN", "PID", "ชื่อ-สกุล"]
    assert df.height == 5                                   # 4 แถว + แถวรวม
    assert df["PID"].to_list()[:4] == ["1100100001011", "1100100002022", "1100100003033", "1100100004044"]
    assert df["HN"].to_list()[0] == "000123"                # 0 นำหน้ายังอยู่
    assert E.guess_kind(df["วันเข้ารักษา"].to_list(), "วันเข้ารักษา")[0] == "date"
    assert E.guess_kind(df["เรียกเก็บ"].drop_nulls().to_list(), "เรียกเก็บ")[0] == "number"


def test_dmis_tis620_quoted_commas():
    df = E.load_table(fx("dmis_paid.csv"))
    assert df["NAME"].to_list()[0] == "ใจดี, สมชาย"
    assert df["PAID"].to_list()[0] == "11,800.00"
    assert df["HMAIN"].to_list()[0] == "04223"


def test_eclaim_vs_dmis_auto_pair_compare_and_total_row():
    a = E.load_table(fx("eclaim_rep.xlsx"), "REP", 4)
    b = E.load_table(fx("dmis_paid.csv"))
    best = E.suggest_by_values(a, b)
    assert best[:2] in (("PID", "PERSON_ID"), ("TRAN_ID", "TRAN_ID"))
    st = E.MergeSettings([E.KeyPair("PID", "PERSON_ID")], "left", ["FUND"],
                         compares={"PAID": "ชดเชยสุทธิ", "DATEADM": "วันเข้ารักษา"})
    r = E.merge(a, b, st)
    assert r.stats["matched_a"] == 3 and r.stats["unmatched_b"] == 1
    assert r.stats["null_key_a"] == 1                       # แถว "รวม" ท้ายตาราง ไม่มี key
    assert r.stats["mismatch_rows"] == 0                    # 11,800.00 = 11800, 2026-10-01 = 01/10/2569
    st.compares = {"PAID": "เรียกเก็บ"}
    r = E.merge(a, b, st)
    assert r.stats["mismatch_rows"] == 2                    # 12500.5≠11800, 4300≠0


def test_16_files_person_service_two_keys_and_sum():
    p = E.load_table(fx("PERSON.txt"))
    s = E.load_table(fx("SERVICE.txt"))
    assert p["PID"].to_list()[0] == "000001" and p["BIRTH"].to_list()[0] == "19800115"
    assert E.guess_kind(p["BIRTH"].to_list(), "BIRTH")[0] == "date"
    st = E.MergeSettings([E.KeyPair("HOSPCODE", "HOSPCODE"), E.KeyPair("PID", "PID")], "left", ["COST"],
                         dup_mode="sum", add_count=True)
    r = E.merge(p, s, st)
    assert r.result["COST"].to_list()[:3] == ["470", None, "900.5"]
    assert r.result[E.COUNT_COL].to_list()[:3] == [2, 0, 1]
    assert r.stats["unmatched_b"] == 1                      # 04223/000003 คนละหน่วยบริการ


def test_eclaim_service_date_in_rights_period():
    a = E.load_table(fx("eclaim_rep.xlsx"), "REP", 4)
    b = E.load_table(fx("oss_rights.txt"))
    assert b.columns == ["เลขประจำตัว", "สิทธิ", "วันเริ่มสิทธิ", "วันสิ้นสุดสิทธิ"]   # BOM ถูกตัด
    st = E.MergeSettings([E.KeyPair("PID", "เลขประจำตัว"),
                          E.KeyPair("วันเข้ารักษา", "วันเริ่มสิทธิ", "date_range", col_b2="วันสิ้นสุดสิทธิ")],
                         "left", ["สิทธิ"])
    r = E.merge(a, b, st)
    assert r.result["สิทธิ"].to_list()[:4] == ["SSS", "OFC", None, None]


def test_multi_file_months(tmp_path):
    df, warns = E.load_tables([fx("eclaim_rep.xlsx"), fx("eclaim_rep.xls")], "REP", 4) \
        if os.path.exists(fx("eclaim_rep.xls")) else E.load_tables([fx("eclaim_rep.xlsx")] * 2, "REP", 4)
    assert df.height == 10 and E.SOURCE_COL in df.columns and not warns
