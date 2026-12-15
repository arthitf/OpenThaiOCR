"""สร้างไฟล์จำลองรูปแบบเดียวกับไฟล์ที่ระบบส่งออก (ข้อมูลสมมติทั้งหมด ไม่ใช่ข้อมูลจริง)
python tests/make_fixtures.py   → tests/fixtures/*
ไฟล์ .xls สร้างด้วย LibreOffice (soffice) ถ้ามีในเครื่อง
"""
import os
import shutil
import subprocess

import xlsxwriter

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
os.makedirs(HERE, exist_ok=True)
PIDS = ["1100100001011", "1100100002022", "1100100003033", "1100100004044", "1100100005055"]


def eclaim_xlsx():
    """แบบรายงาน e-Claim: หัวรายงาน 3 บรรทัด (มี merge), เลขเฉพาะเป็นตัวเลข, ยอดเงินมีทศนิยม, แถวรวมท้ายตาราง"""
    p = os.path.join(HERE, "eclaim_rep.xlsx")
    wb = xlsxwriter.Workbook(p)
    ws = wb.add_worksheet("REP")
    bold = wb.add_format({"bold": True})
    money = wb.add_format({"num_format": "#,##0.00"})
    ws.merge_range(0, 0, 0, 9, "รายงานผลการตรวจสอบการเบิกจ่าย (REP) งวด 2569/10", bold)
    ws.merge_range(1, 0, 1, 9, "หน่วยบริการ 10670 โรงพยาบาลสมมติ", bold)
    head = ["ลำดับ", "REP No.", "TRAN_ID", "HN", "PID", "ชื่อ-สกุล", "วันเข้ารักษา", "วันจำหน่าย", "เรียกเก็บ", "ชดเชยสุทธิ"]
    ws.write_row(3, 0, head, bold)
    rows = [
        (1, "690100001", "T0001", "000123", int(PIDS[0]), "นายสมชาย ใจดี", "01/10/2569", "03/10/2569", 12500.5, 11800.0),
        (2, "690100001", "T0002", "000456", int(PIDS[1]), "นางสาวสมหญิง รักไทย", "05/10/2569", "05/10/2569", 850.0, 850.0),
        (3, "690100002", "T0003", "000789", int(PIDS[2]), "ด.ช.ก้อง ฟ้าใส", "10/10/2569", "12/10/2569", 4300.0, 0.0),
        (4, "690100002", "T0004", "000999", int(PIDS[3]), "นางมาลี ศรีสุข", "20/10/2569", "21/10/2569", 2100.25, 2100.25),
    ]
    for i, r in enumerate(rows, start=4):
        ws.write_number(i, 0, r[0])
        for c in (1, 2, 3, 5, 6, 7):
            ws.write_string(i, c, r[c])
        ws.write_number(i, 4, r[4])
        ws.write_number(i, 8, r[8], money)
        ws.write_number(i, 9, r[9], money)
    ws.write_string(9, 5, "รวม", bold)
    ws.write_formula(9, 8, "=SUM(I5:I8)", money, 19750.75)
    ws.write_formula(9, 9, "=SUM(J5:J8)", money, 14750.25)
    wb.close()
    return p


def dmis_csv():
    """แบบ DMIS: CSV TIS-620, ชื่อมี comma อยู่ในเครื่องหมายคำพูด, วันที่ ค.ศ."""
    p = os.path.join(HERE, "dmis_paid.csv")
    lines = ["TRAN_ID,PERSON_ID,NAME,HMAIN,DATEADM,PAID,FUND",
             'T0001,1-1001-00001-01-1,"ใจดี, สมชาย",04223,2026-10-01,"11,800.00",UCS',
             'T0002,1100100002022,"รักไทย, สมหญิง",10670,2026-10-05,850,UCS',
             'T0003,1100100003033,"ฟ้าใส, ก้อง",04223,2026-10-10,0,UCS',
             'T0009,1100100009099,"ไม่มี, ในรายงาน",10671,2026-10-11,500,OFC']
    with open(p, "wb") as f:
        f.write(("\r\n".join(lines) + "\r\n").encode("cp874"))
    return p


def person_txt():
    """แบบ 16 แฟ้ม PERSON: pipe, UTF-8, วันเกิด YYYYMMDD, คำนำหน้าแยกคอลัมน์"""
    p = os.path.join(HERE, "PERSON.txt")
    rows = ["HOSPCODE|CID|PID|HID|PRENAME|NAME|LNAME|HN|SEX|BIRTH|TYPEAREA|D_UPDATE"]
    for i, cid in enumerate(PIDS):
        rows.append(f"10670|{cid}|{i + 1:06d}|{100 + i}|00{i % 3 + 1}|ชื่อ{i}|สกุล{i}|{i + 1:06d}|{i % 2 + 1}|"
                    f"{1980 + i}0{i + 1}15|1|20261001120000")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(rows) + "\r\n")
    return p


def service_txt():
    """แบบ 16 แฟ้ม SERVICE: pipe, key = HOSPCODE + PID (รหัสคนในหน่วยบริการ), วันที่ YYYYMMDD"""
    p = os.path.join(HERE, "SERVICE.txt")
    rows = ["HOSPCODE|PID|HN|SEQ|DATE_SERV|TIME_SERV|INSTYPE|COST|PRICE",
            "10670|000001|000001|S1|20261001|0830|0100|350.00|350.00",
            "10670|000001|000001|S2|20261015|1000|0100|120.00|120.00",
            "10670|000003|000003|S3|20261010|0900|0100|900.50|900.50",
            "04223|000003|000777|S4|20261010|0900|0100|50.00|50.00"]
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(rows) + "\r\n")
    return p


def oss_tsv():
    """แบบ OSS: tab, UTF-8 มี BOM, ช่วงวันที่สิทธิมีผล (วันสิ้นสุดว่าง = ยังมีผล), วันที่ พ.ศ. แบบชื่อเดือน"""
    p = os.path.join(HERE, "oss_rights.txt")
    rows = ["เลขประจำตัว\tสิทธิ\tวันเริ่มสิทธิ\tวันสิ้นสุดสิทธิ",
            f"{PIDS[0]}\tUCS\t1 ม.ค. 2569\t30 ก.ย. 2569",
            f"{PIDS[0]}\tSSS\t1 ต.ค. 2569\t",
            f"{PIDS[1]}\tOFC\t1 ม.ค. 2568\t31 ธ.ค. 2569",
            f"{PIDS[2]}\tUCS\t1 พ.ย. 2569\t"]
    with open(p, "w", encoding="utf-8-sig", newline="") as f:
        f.write("\r\n".join(rows) + "\r\n")
    return p


def old_xls(src):
    """ไฟล์ Excel รุ่นเก่า (.xls) จาก xlsx เดียวกัน"""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        print("ไม่มี soffice — ข้ามการสร้าง .xls")
        return None
    subprocess.run([soffice, "--headless", "--convert-to", "xls", "--outdir", HERE, src],
                   check=True, capture_output=True, timeout=120)
    return src[:-5] + ".xls"


if __name__ == "__main__":
    x = eclaim_xlsx()
    for p in (x, dmis_csv(), person_txt(), service_txt(), oss_tsv(), old_xls(x)):
        print(p)
