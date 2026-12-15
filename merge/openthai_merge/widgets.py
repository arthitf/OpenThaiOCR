"""ภาพอธิบาย: แผนภาพวงกลม (Venn) ของวิธีรวม, ตารางตัวอย่าง, ปุ่มเลือกวิธีรวม และหน้าต่างคู่มือ"""
from __future__ import annotations

import html

from PySide6.QtCore import QRectF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QTextDocument
from PySide6.QtWidgets import (QAbstractButton, QDialog, QHBoxLayout, QPushButton, QSizePolicy,
                               QTextBrowser, QVBoxLayout, QWidget)

from . import engine as E
from . import theme as T

JOIN_SHORT = {
    "left": "เติมข้อมูลให้ A",
    "inner": "เฉพาะที่ตรงกัน",
    "full": "รวมทั้งหมด",
    "anti_a": "A ที่ไม่มีใน B",
    "anti_b": "B ที่ไม่มีใน A",
}
JOIN_EXPLAIN = {
    "left": "ทุกแถวของ A อยู่ครบ แล้วเติมคอลัมน์จาก B ให้แถวที่หาเจอ แถวที่หาไม่เจอจะว่างและระบายสีแดง "
            "— ใช้แทน VLOOKUP",
    "inner": "เก็บเฉพาะแถวที่ key ตรงกันทั้งสองไฟล์ แถวที่ไม่มีคู่จะถูกตัดออก (ดูได้ในชีต \"ไม่พบใน B\" / \"ไม่พบใน A\")",
    "full": "เอาทุกแถวจากทั้งสองไฟล์มารวมกัน แถวที่มีคู่จะอยู่บรรทัดเดียวกัน แถวที่มีแค่ใน B ต่อท้ายและระบายสีเหลือง",
    "anti_a": "หาแถวใน A ที่ไม่มีใน B เช่น รายการเคลมที่ไม่พบในทะเบียน — ผลลัพธ์มีเฉพาะคอลัมน์ของ A",
    "anti_b": "หาแถวใน B ที่ไม่มีใน A เช่น รายชื่อในทะเบียนที่ไม่มีการเคลม — ผลลัพธ์มีเฉพาะคอลัมน์ของ B",
}
KEY_EXPLAIN = {
    "digits": "เก็บไว้เฉพาะตัวเลข: ตัดขีด ช่องว่าง แปลงเลขไทย แก้ .0 และ E+ ที่ Excel ใส่มา",
    "number": "เทียบเป็นค่าตัวเลข: ตัด , ฿ บาท และ 0 ท้ายทศนิยม (1,234.50 = 1234.5) วงเล็บ = ติดลบ",
    "name": "ตัดคำนำหน้า (นาย นาง น.ส. ด.ช. ด.ญ. นพ. พญ. ดร. Mr. ฯลฯ) ช่องว่าง และเครื่องหมาย",
    "text": "ตัดช่องว่างและเครื่องหมาย (- . , / ฯลฯ) ไม่สนตัวพิมพ์เล็ก/ใหญ่ และแก้สระอำที่พิมพ์แยก",
    "date": "อ่านวันที่ได้หลายแบบ ทั้ง พ.ศ./ค.ศ. ชื่อเดือนไทย/อังกฤษ เลขวันที่ของ Excel และมีเวลาต่อท้าย แล้วแปลงเป็นวันเดียวกัน (อ่านแบบ วัน/เดือน/ปี ถ้าทั้งคอลัมน์เป็นแบบ เดือน/วัน/ปี จะอ่านตามนั้นให้เอง)",
    "exact": "ไม่แปลงอะไรเลย ต้องพิมพ์ตรงกันทุกตัวอักษร (ตัดเฉพาะช่องว่างหัว-ท้าย)",
    "date_range": "วันที่ของ A ต้องอยู่ระหว่างวันเริ่มถึงวันสิ้นสุดใน B (สิ้นสุดว่าง = ยังมีผล) เช่น วันรับบริการอยู่ในช่วงสิทธิมีผล",
    "fuzzy": "ชื่อที่สะกดต่างกันเล็กน้อยก็จับคู่ได้ ตามคะแนนความเหมือนขั้นต่ำ มีคอลัมน์คะแนนให้ตรวจซ้ำ",
}
KEY_SAMPLES = {
    "digits": ["1-2345-67890-12-3", "๑๒๓๔๕๖๗๘๙๐๑๒๓", "1234567890123.0", "04223"],
    "number": ["1,234.50", "1234.5", "฿ 2,000", "(100.00)"],
    "name": ["นาย สมชาย ใจดี", "น.ส.สมหญิง  ใจดี", "Mr. John Smith"],
    "text": ["นาย  สมชาย", "hn-001", " AbC "],
    "date": ["05/01/2569", "5 ม.ค. 69", "2026-01-05 10:30:00", "46027"],
    "exact": [" A-01 ", "a-01"],
    "date_range": ["05/01/2569"],
    "fuzzy": ["นาย สมชาย ใจดี", "สมชาย ใจดีย์"],
}
_BASE = {"date_range": "date", "fuzzy": "name"}

# ตัวอย่างข้อมูลสำหรับภาพอธิบาย
_EX_A = [("1", "สมชาย"), ("2", "สมหญิง"), ("3", "สมศรี")]
_EX_B = [("2", "UCS"), ("3", "OFC"), ("4", "SSS")]


def _example_rows(how: str):
    """คืน (หัวตาราง, แถว [(ค่า..., สถานะ)], แถว A ที่ใช้, แถว B ที่ใช้)"""
    bmap = dict(_EX_B)
    amap = dict(_EX_A)
    if how == "anti_a":
        return ["key", "ชื่อ"], [(k, n, E.ST_NOT_IN_B) for k, n in _EX_A if k not in bmap], {"1"}, set()
    if how == "anti_b":
        return ["key", "สิทธิ"], [(k, v, E.ST_NOT_IN_A) for k, v in _EX_B if k not in amap], set(), {"4"}
    rows = []
    for k, n in _EX_A:
        if k in bmap:
            rows.append((k, n, bmap[k], E.ST_MATCH))
        elif how in ("left", "full"):
            rows.append((k, n, "", E.ST_NOT_IN_B))
    if how == "full":
        rows += [(k, "", v, E.ST_NOT_IN_A) for k, v in _EX_B if k not in amap]
    used_a = {r[0] for r in rows if r[1]}
    used_b = {r[0] for r in rows if r[2]}
    return ["key", "ชื่อ", "สิทธิ"], rows, used_a, used_b


def draw_venn(p: QPainter, r: QRectF, how: str, small: bool = False):
    c = T.P
    d = min(r.height(), r.width() / 1.6)
    cy = r.center().y()
    off = d * 0.30
    ra = QRectF(r.center().x() - off - d / 2, cy - d / 2, d, d)
    rb = QRectF(r.center().x() + off - d / 2, cy - d / 2, d, d)
    pa, pb = QPainterPath(), QPainterPath()
    pa.addEllipse(ra)
    pb.addEllipse(rb)
    region = {"left": pa, "inner": pa.intersected(pb), "full": pa.united(pb),
              "anti_a": pa.subtracted(pb), "anti_b": pb.subtracted(pa)}[how]
    p.setRenderHint(QPainter.Antialiasing)
    fill = QColor(c["ACCENT"])
    fill.setAlpha(200)
    p.fillPath(region, fill)
    pen = QPen(QColor(c["MUTED"]), 1.4)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPath(pa)
    p.drawPath(pb)
    f = QFont(p.font())
    f.setBold(True)
    f.setPointSizeF(8 if small else 10)
    p.setFont(f)
    for rr, lab, dx in ((ra, "A", -d * 0.18), (rb, "B", d * 0.18)):
        inside = {"left": lab == "A", "full": True, "anti_a": lab == "A", "anti_b": lab == "B"}.get(how, False)
        p.setPen(QColor(c["ON_ACCENT"] if inside else c["TEXT"]))
        p.drawText(QRectF(rr.x() + dx, rr.y(), rr.width(), rr.height()), Qt.AlignCenter, lab)


def draw_example(p: QPainter, r: QRectF, how: str):
    """ภาพตาราง A + B → ผลลัพธ์ ของวิธีรวมที่เลือก"""
    c = T.P
    p.setRenderHint(QPainter.Antialiasing)
    f = QFont(p.font())
    f.setPointSizeF(8.5)
    p.setFont(f)
    rh = min(20.0, (r.height() - 4) / 6)
    head_cols, rows, used_a, used_b = _example_rows(how)
    gap = 26
    wa = r.width() * 0.25
    wb = r.width() * 0.21
    wr = r.width() - wa - wb - gap * 2
    x0 = r.x()
    y0 = r.y() + rh * 0.2

    def table(x, w, title, tcolor, cols, data, used=None, status=None):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(tcolor))
        p.drawRoundedRect(QRectF(x, y0, w, rh), 4, 4)
        p.setPen(QColor(c["ON_ACCENT"]))
        fb = QFont(f)
        fb.setBold(True)
        p.setFont(fb)
        p.drawText(QRectF(x, y0, w, rh), Qt.AlignCenter, title)
        cw = w / len(cols)
        y = y0 + rh
        p.setPen(QColor(c["MUTED"]))
        for i, h in enumerate(cols):
            p.drawText(QRectF(x + i * cw, y, cw, rh), Qt.AlignCenter, h)
        p.setFont(f)
        for ri, row in enumerate(data):
            y = y0 + rh * (ri + 2)
            st = row[-1] if status else None
            vals = row[:-1] if status else row
            bg = {E.ST_NOT_IN_B: c["MISS"], E.ST_NOT_IN_A: c["NEW"]}.get(st, c["CARD2"])
            faded = used is not None and vals[0] not in used
            p.setOpacity(0.35 if faded else 1.0)
            p.setPen(QPen(QColor(c["BORDER"]), 1))
            p.setBrush(QColor(bg))
            p.drawRect(QRectF(x, y, w, rh))
            p.setPen(QColor(c["TEXT"]))
            for i, v in enumerate(vals):
                p.drawText(QRectF(x + i * cw + 2, y, cw - 4, rh), Qt.AlignCenter, v if v else "—")
            p.setOpacity(1.0)
        if not data:
            p.setPen(QColor(c["MUTED"]))
            p.drawText(QRectF(x, y0 + rh * 2, w, rh), Qt.AlignCenter, "(ไม่มีแถว)")

    table(x0, wa, "A", c["A"], ["key", "ชื่อ"], _EX_A, used_a)
    p.setPen(QColor(c["MUTED"]))
    fb = QFont(f)
    fb.setPointSizeF(13)
    fb.setBold(True)
    p.setFont(fb)
    mid_y = y0 + rh * 3
    p.drawText(QRectF(x0 + wa, mid_y - rh, gap, rh * 2), Qt.AlignCenter, "+")
    p.setFont(f)
    table(x0 + wa + gap, wb, "B", c["B"], ["key", "สิทธิ"], _EX_B, used_b)
    p.setFont(fb)
    p.setPen(QColor(c["ACCENT"]))
    p.drawText(QRectF(x0 + wa + gap + wb, mid_y - rh, gap, rh * 2), Qt.AlignCenter, "→")
    p.setFont(f)
    table(x0 + wa + wb + gap * 2, wr, "ผลลัพธ์", c["ACCENT"], head_cols, rows, None, status=True)


def render_image(fn, how: str, w: int, h: int, scale: float = 2.0) -> QImage:
    img = QImage(int(w * scale), int(h * scale), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(scale)
    img.fill(Qt.transparent)
    p = QPainter(img)
    fn(p, QRectF(4, 4, w - 8, h - 8), how)
    p.end()
    return img


# ---------------------------------------------------------------- ปุ่มเลือกวิธีรวม


class JoinTile(QAbstractButton):
    def __init__(self, how: str, parent=None):
        super().__init__(parent)
        self.how = how
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"<b>{JOIN_SHORT[how]}</b><br>{html.escape(JOIN_EXPLAIN[how])}")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(86)

    def sizeHint(self):
        return QSize(110, 84)

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        c = T.P
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on = self.isChecked()
        hover = self.underMouse() and self.isEnabled()
        p.setPen(QPen(QColor(c["ACCENT"] if on else c["MUTED"] if hover else c["BORDER"]), 2 if on else 1))
        p.setBrush(QColor(c["SEL"] if on else c["CARD2"]))
        p.drawRoundedRect(r, 9, 9)
        if not self.isEnabled():
            p.setOpacity(0.45)
        draw_venn(p, QRectF(r.x() + 6, r.y() + 6, r.width() - 12, r.height() * 0.58), self.how, small=True)
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(on)
        p.setFont(f)
        p.setPen(QColor(c["TEXT"] if on else c["MUTED"]))
        p.drawText(QRectF(r.x() + 2, r.y() + r.height() * 0.64, r.width() - 4, r.height() * 0.34),
                   Qt.AlignCenter | Qt.TextWordWrap, JOIN_SHORT[self.how])
        p.end()


class ExampleCanvas(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.how = "left"
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(122)

    def set_how(self, how):
        self.how = how
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        draw_example(p, QRectF(self.rect()).adjusted(2, 2, -2, -2), self.how)
        p.end()


# ---------------------------------------------------------------- คู่มือ


def key_examples_html(kind: str, width: int = 0, samples=None) -> str:
    rows = []
    for v in samples or KEY_SAMPLES[kind]:
        out, _ = E.normalize_value(v, _BASE.get(kind, kind), width)
        rows.append(f"<tr><td><span>{html.escape(repr(v)[1:-1])}</span></td><td>→</td>"
                    f"<td><span><b>{html.escape(out or '(ว่าง)')}</b></span></td></tr>")
    return "<table cellpadding='2' cellspacing='0'>" + "".join(rows) + "</table>"


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("คู่มือการใช้งาน — OpenThai จับคู่ข้อมูล")
        self.resize(820, 640)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(False)
        doc = tb.document()
        c = T.P
        parts = [f"<h2 style='color:{c['ACCENT']}'>ขั้นตอนการใช้งาน</h2>",
                 "<ol><li><b>เลือกไฟล์ A</b> (ไฟล์หลัก) และ <b>ไฟล์ B</b> (ไฟล์ที่จะดึงข้อมูลมาเติม) — ลากไฟล์มาวางได้ "
                 "ถ้าบรรทัดแรกเป็นชื่อรายงาน ให้ตั้ง <i>หัวตารางอยู่แถวที่</i> เป็นแถวของหัวคอลัมน์จริง</li>"
                 "<li><b>เลือกคอลัมน์ที่ใช้จับคู่</b> และชนิดของ key (ใช้หลายคอลัมน์ร่วมกันได้ เช่น เลขบัตร + วันที่)</li>"
                 "<li><b>เลือกวิธีรวม</b> และคอลัมน์ที่จะดึงจาก B</li>"
                 "<li>กด <b>ตรวจสอบการจับคู่</b> ดูจำนวนที่จับคู่ได้ key ซ้ำ และตัวอย่างการปรับ key</li>"
                 "<li>กด <b>บันทึกเป็น Excel</b></li></ol>",
                 f"<h2 style='color:{c['ACCENT']}'>วิธีรวม 5 แบบ</h2>",
                 "<p>ตัวอย่าง: A มี key 1, 2, 3 และ B มี key 2, 3, 4</p><table cellpadding='6'>"]
        for how in E.JOIN_TYPES:
            doc.addResource(QTextDocument.ImageResource, QUrl(f"img://venn/{how}"),
                            render_image(lambda p, r, h: draw_venn(p, r, h), how, 96, 64))
            doc.addResource(QTextDocument.ImageResource, QUrl(f"img://ex/{how}"),
                            render_image(draw_example, how, 470, 124))
            parts.append(f"<tr><td valign='top'><img src='img://venn/{how}' width='96' height='64'></td>"
                         f"<td valign='top'><b>{JOIN_SHORT[how]}</b><br>{html.escape(JOIN_EXPLAIN[how])}<br>"
                         f"<img src='img://ex/{how}' width='470' height='124'></td></tr>")
        parts.append("</table>")
        parts.append(f"<h2 style='color:{c['ACCENT']}'>ชนิดของ key (ปรับค่าก่อนจับคู่ ข้อมูลต้นฉบับไม่ถูกแก้)</h2><table cellpadding='6'>")
        for k, name in E.KEY_TYPES.items():
            parts.append(f"<tr><td valign='top' width='170'><b>{name}</b></td><td valign='top'>"
                         f"{html.escape(KEY_EXPLAIN[k])}{key_examples_html(k)}</td></tr>")
        parts.append("</table>")
        parts.append(f"<h3>เลข 0 นำหน้า (เฉพาะชนิดตัวเลข)</h3><table cellpadding='6'>"
                     f"<tr><td width='170'><b>ตัดทิ้ง</b> (ค่าเริ่มต้น)</td><td>04223 กับ 4223 ถือว่าตรงกัน "
                     f"{key_examples_html('digits', 0, ['04223', '4223', '000123'])}</td></tr>"
                     f"<tr><td><b>เติมให้ครบ 5 หลัก</b></td><td>ใช้เมื่ออยากให้ key ที่แสดงยาวเท่ากัน "
                     f"{key_examples_html('digits', 5, ['04223', '4223', '123'])}</td></tr></table>")
        def mini(head, rows, hl=None):
            th = "".join(f"<th style='background:{c['CARD']}; padding:2px 8px'>{h}</th>" for h in head)
            trs = []
            for i, r in enumerate(rows):
                tds = []
                for j, v in enumerate(r):
                    bg = c["SEL"] if hl and (i, j) in hl else c["CARD2"]
                    tds.append(f"<td style='background:{bg}; padding:2px 8px'>{v}</td>")
                trs.append("<tr>" + "".join(tds) + "</tr>")
            return f"<table cellspacing='1' style='background:{c['BORDER']}'><tr>{th}</tr>{''.join(trs)}</table>"

        parts.append(f"<h2 style='color:{c['ACCENT']}'>เมื่อ key ใน B ซ้ำ (เช่น คนเดียวมีหลายแถว)</h2>"
                     "<p>ตัวอย่าง: A มีเลขบัตร 111 หนึ่งแถว แต่ B มี 111 สองแถว (สิทธิ UCS และ OFC)</p><table cellpadding='6'>")
        dup_ex = {
            "all": [["111", "สมชาย", "UCS"], ["111", "สมชาย", "OFC"]],
            "first": [["111", "สมชาย", "UCS"]],
            "last": [["111", "สมชาย", "OFC"]],
            "concat": [["111", "สมชาย", "UCS, OFC"]],
            "sum": [["111", "สมชาย", "UCS, OFC (ยอดเงินรวมกัน เช่น 700 + 300 = 1000)"]],
        }
        for k, v in E.DUP_MODES.items():
            parts.append(f"<tr><td valign='top' width='230'><b>{html.escape(v)}</b></td>"
                         f"<td>{mini(['key', 'ชื่อ', 'สิทธิ'], dup_ex[k])}</td></tr>")
        parts.append("</table><p>รายการที่ซ้ำทั้งหมดจะแยกไว้ในชีต <b>key ซ้ำใน B</b> / <b>key ซ้ำใน A</b> "
                     "เรียงให้แถวที่ซ้ำกันอยู่ติดกัน พร้อมคอลัมน์ <i>จำนวนซ้ำ</i> — ติ๊ก <i>เพิ่มคอลัมน์จำนวนที่พบใน B</i> "
                     "เพื่อดูว่าแต่ละแถวพบใน B กี่แถว</p>")
        parts.append(f"<h2 style='color:{c['ACCENT']}'>เติมข้อมูลที่ขาด (ช่อง ③ → ใส่ลงใน)</h2>"
                     "<p>เลือก <b>เติมใน A: ชื่อคอลัมน์</b> เพื่อเอาค่าจาก B ไปใส่ในคอลัมน์เดิมของ A "
                     "แทนการเพิ่มคอลัมน์ใหม่ ช่องที่ถูกเติมจะ<span style='background:#DCFCE7; color:#14212B'>&nbsp;ระบายสีเขียว&nbsp;</span>ใน Excel</p>"
                     "<table cellpadding='6'><tr><td valign='top'><b>A เดิม</b><br>"
                     + mini(["key", "เบอร์โทร"], [["1", "081-111"], ["2", "(ว่าง)"], ["3", "083-333"]])
                     + "</td><td valign='top'><b>B</b><br>"
                     + mini(["key", "เบอร์โทร"], [["1", "089-999"], ["2", "082-222"], ["3", "087-777"]])
                     + "</td><td valign='top'><b>เติมเฉพาะช่องว่าง</b> (ค่าเริ่มต้น)<br>"
                     + mini(["key", "เบอร์โทร"], [["1", "081-111"], ["2", "082-222"], ["3", "083-333"]], {(1, 1)})
                     + "</td><td valign='top'><b>เขียนทับค่าเดิม</b><br>"
                     + mini(["key", "เบอร์โทร"], [["1", "089-999"], ["2", "082-222"], ["3", "087-777"]],
                            {(0, 1), (1, 1), (2, 1)})
                     + "</td></tr></table>")
        parts.append(f"<h2 style='color:{c['ACCENT']}'>ตัวเลือกขั้นสูง</h2><ul>"
                     "<li><b>วันที่ ± วัน</b> — ชนิด key วันที่ ตั้งช่องตัวเลือกเป็น ±3 วัน แล้ววันรับบริการ 05/01 จะจับคู่กับ 02/01–08/01 ได้ "
                     "(มีหลายแถวในช่วง → เลือกวันที่ใกล้ที่สุดก่อน)</li>"
                     "<li><b>วันที่อยู่ในช่วงของ B</b> — เลือกคอลัมน์วันเริ่มใน B และวันสิ้นสุดในช่องตัวเลือก เช่น ตรวจว่าวันรับบริการอยู่ในช่วงที่สิทธิมีผล</li>"
                     "<li><b>ชื่อใกล้เคียง (fuzzy)</b> — ตั้งคะแนนความเหมือนขั้นต่ำ เช่น 85% ผลลัพธ์มีคอลัมน์คะแนนให้ตรวจซ้ำ "
                     "ใช้คู่กับ key อื่น (เช่น รหัสหน่วยบริการ) จะแม่นและเร็วกว่า</li>"
                     "<li>ใช้ key แบบพิเศษ 3 แบบนี้ได้ครั้งละ 1 key — key อื่นต้องตรงกันพอดี</li>"
                     "<li><b>สรุปยอดจาก B</b> — ที่ ถ้า key ใน B ซ้ำ เลือก สรุปยอด: คอลัมน์ตัวเลขรวมกัน คอลัมน์ข้อความรวมในช่องเดียว</li>"
                     "<li><b>เทียบค่ากับ A</b> — ติ๊ก เทียบค่ากับ A (ขั้นสูง) ที่ช่อง ③ แล้วเลือกคอลัมน์ A ที่จะเทียบ "
                     "ค่าไม่ตรงจะระบายสีส้มและแยกชีต ค่าไม่ตรงกัน (ตัวเลขต่างได้ไม่เกิน 0.005)</li>"
                     "<li><b>หลายไฟล์</b> — เลือกหลายไฟล์พร้อมกัน หรือ ▾ › เพิ่มไฟล์ต่อท้าย ไฟล์จะต่อกันเป็นตารางเดียว พร้อมคอลัมน์ ไฟล์ต้นทาง</li>"
                     "<li><b>แม่แบบ</b> — เมนู แม่แบบ › บันทึก/เปิด เก็บการตั้งค่าทั้งหมด (ไม่เก็บรหัสผ่าน) ไว้ใช้ซ้ำทุกเดือน</li>"
                     "<li><b>ปกป้องข้อมูล</b> — ปุ่ม ปกป้องข้อมูล… เลือกเข้ารหัส (ถอดกลับได้ด้วยรหัสผ่าน) "
                     "แปลงเป็นรหัสแทน (ถอดกลับไม่ได้ แต่คนเดียวกันได้รหัสเดียวกันทุกไฟล์) หรือปิดบังบางส่วน "
                     "ถอดรหัสได้ที่เมนู เครื่องมือ › ถอดรหัสไฟล์</li></ul>")
        parts.append(f"<h2 style='color:{c['ACCENT']}'>โปรแกรมช่วยเลือกให้อัตโนมัติ</h2><ul>"
                     "<li><b>คู่คอลัมน์</b>: ดูชื่อที่ตรงกันก่อน (เช่น PID↔CID, HCODE↔HMAIN) ถ้าไม่เจอ จะลองเทียบค่าข้างใน "
                     "แล้วเลือกคู่ที่ค่าซ้ำกันมากที่สุด</li>"
                     "<li><b>ชนิด key</b>: ดูค่าจริงจากทั้ง A และ B + ชื่อคอลัมน์ แล้วเลือกว่าเป็นเลขบัตร/รหัส จำนวนเงิน "
                     "วันที่ ชื่อคน หรือข้อความ — เหตุผลแสดงในแท็บ <i>ภาพอธิบาย</i> (✦) เปลี่ยนเองได้ทุกเมื่อ</li></ul>")
        parts.append(f"<h2 style='color:{c['ACCENT']}'>ไฟล์ผลลัพธ์</h2><ul>"
                     f"<li>ชีต <b>ผลลัพธ์</b> — ตามวิธีรวมที่เลือก มีคอลัมน์ <i>{E.STATUS_COL}</i> บอกทุกแถว</li>"
                     f"<li><span style='background:{c['MISS']}'>&nbsp;แถวสีแดง&nbsp;</span> = ไม่พบใน B &nbsp; "
                     f"<span style='background:{c['NEW']}'>&nbsp;แถวสีเหลือง&nbsp;</span> = มีเฉพาะใน B</li>"
                     "<li>ชีต <b>ไม่พบใน B</b> / <b>ไม่พบใน A</b> — รายการที่ไม่มีคู่ แยกไว้ตรวจต่อ</li>"
                     "<li>ชีต <b>key ซ้ำใน B</b> / <b>key ซ้ำใน A</b> — แถวที่ key ซ้ำ (ถ้ามี)</li>"
                     "<li><span style='background:#DCFCE7; color:#14212B'>&nbsp;ช่องสีเขียว&nbsp;</span> = ข้อมูลที่เติม/เขียนทับจาก B</li>"
                     "<li>ชีต <b>สรุป</b> — ไฟล์ที่ใช้ key วิธีรวม จำนวนแถว และข้อควรระวัง (แนบเป็นหลักฐานได้)</li>"
                     "<li>เลข 13 หลักและรหัสที่มี 0 นำหน้ายังเป็นข้อความ ตัวเลขอื่นและวันที่แปลงให้ Excel คำนวณได้</li>"
                     "<li>ไฟล์เกิน 1,048,575 แถว (ขีดจำกัดของ Excel) ให้บันทึกเป็น CSV</li></ul>"
                     f"<h2 style='color:{c['ACCENT']}'>ข้อควรระวัง</h2><ul>"
                     "<li><b>key ซ้ำในไฟล์ B</b> ทำให้แถวของ A ถูกทำซ้ำ (VLOOKUP จะเอาแค่ตัวแรกโดยไม่บอก) "
                     "โปรแกรมจะเตือนพร้อมจำนวนแถวที่เพิ่ม</li>"
                     "<li><b>ตัวเลขแบบ E+</b> (เช่น 1.23457E+12) แปลว่า Excel ตัดหลักท้ายไปแล้ว ควรขอไฟล์ต้นทางใหม่</li>"
                     "<li>key ที่ว่าง จะไม่ถูกจับคู่กับ key ว่างอีกฝั่ง</li>"
                     "<li>ข้อมูลทั้งหมดประมวลผลในเครื่องนี้ ไม่มีการส่งออกอินเทอร์เน็ต</li></ul>")
        tb.setHtml("".join(parts))
        close = QPushButton("ปิด")
        close.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(tb, 1)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(close)
        lay.addLayout(h)


# ---------------------------------------------------------------- ปกป้องข้อมูลส่วนบุคคล


class ProtectDialog(QDialog):
    """เลือกคอลัมน์ที่จะเข้ารหัส / แปลงเป็นรหัสแทน / ปิดบัง ก่อนบันทึก (ไม่บันทึกรหัสผ่านไว้ที่ใด)"""

    def __init__(self, parent, columns: list[str], spec, personal: list[str] | None = None):
        from PySide6.QtWidgets import (QComboBox, QFormLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                                       QTableWidget, QTableWidgetItem)
        from .protect import METHODS
        super().__init__(parent)
        self._QMessageBox = QMessageBox
        self.setWindowTitle("ปกป้องข้อมูลส่วนบุคคลในไฟล์ผลลัพธ์")
        self.resize(640, 560)
        lay = QVBoxLayout(self)
        info = QLabel("เลือกวิธีให้แต่ละคอลัมน์ที่มีข้อมูลส่วนบุคคล ชีตสรุปในไฟล์ผลลัพธ์จะบอกว่าคอลัมน์ใดใช้วิธีใด "
                      "รหัสผ่านไม่ถูกบันทึกไว้ที่ใดเลย")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.table = QTableWidget(len(columns), 2)
        self.table.setHorizontalHeaderLabels(["คอลัมน์", "วิธีปกป้อง"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.combos = {}
        for r, c in enumerate(columns):
            it = QTableWidgetItem(c)
            it.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(r, 0, it)
            cb = QComboBox()
            cb.addItem("ไม่ปกป้อง", None)
            for k, v in METHODS.items():
                cb.addItem(v, k)
            cb.setCurrentIndex(max(0, cb.findData(spec.columns.get(c))))
            cb.currentIndexChanged.connect(self._sync)
            self.table.setCellWidget(r, 1, cb)
            self.combos[c] = cb
        lay.addWidget(self.table, 1)
        self.personal = [c for c in (personal or []) if c in self.combos]
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color: {T.P['WARN']};")
        lay.addWidget(self.hint)
        form = QFormLayout()
        self.pw1, self.pw2, self.secret = QLineEdit(spec.password), QLineEdit(spec.password), QLineEdit(spec.secret)
        for w in (self.pw1, self.pw2, self.secret):
            w.setEchoMode(QLineEdit.Password)
        self.pw1.setPlaceholderText("อย่างน้อย 8 ตัวอักษร")
        self.secret.setPlaceholderText("อย่างน้อย 8 ตัวอักษร — ใช้ค่าเดิมทุกครั้ง เพื่อให้ได้รหัสแทนเดียวกัน")
        self.l1, self.l2, self.l3 = QLabel("รหัสผ่านสำหรับเข้ารหัส"), QLabel("ยืนยันรหัสผ่าน"), QLabel("รหัสลับสำหรับรหัสแทน")
        form.addRow(self.l1, self.pw1)
        form.addRow(self.l2, self.pw2)
        form.addRow(self.l3, self.secret)
        lay.addLayout(form)
        self.warn = QLabel("<b>สำคัญ:</b> ถ้าลืมรหัสผ่าน จะถอดรหัสข้อมูลกลับไม่ได้อีกเลย ควรเก็บรหัสผ่านแยกจากไฟล์ "
                           "ถอดรหัสได้ที่เมนู เครื่องมือ › ถอดรหัสไฟล์")
        self.warn.setWordWrap(True)
        lay.addWidget(self.warn)
        h = QHBoxLayout()
        clear = QPushButton("ไม่ปกป้องทั้งหมด")
        clear.clicked.connect(lambda: [cb.setCurrentIndex(0) for cb in self.combos.values()])
        ok, cancel = QPushButton("ตกลง"), QPushButton("ยกเลิก")
        ok.setObjectName("Accent")
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        h.addWidget(clear)
        h.addStretch(1)
        h.addWidget(cancel)
        h.addWidget(ok)
        lay.addLayout(h)
        self._sync()

    def _methods(self) -> dict:
        return {c: cb.currentData() for c, cb in self.combos.items() if cb.currentData()}

    def _sync(self):
        chosen = self._methods()
        left = [c for c in self.personal if c not in chosen]
        self.hint.setText(("⚠ คอลัมน์ที่น่าจะเป็นข้อมูลส่วนบุคคลแต่ยังไม่ได้ปกป้อง: " + ", ".join(left)
                           + " — ข้อมูลเดียวกันอาจอยู่ในหลายคอลัมน์ (เช่น key ของ A และ B)") if chosen and left else "")
        self.hint.setVisible(bool(chosen and left))
        ms = set(chosen.values())
        for w in (self.pw1, self.pw2, self.l1, self.l2, self.warn):
            w.setVisible("encrypt" in ms)
        for w in (self.secret, self.l3):
            w.setVisible("pseudonym" in ms)

    def _accept(self):
        ms = set(self._methods().values())
        if "encrypt" in ms:
            if len(self.pw1.text()) < 8:
                self._QMessageBox.warning(self, "รหัสผ่าน", "รหัสผ่านต้องยาวอย่างน้อย 8 ตัวอักษร")
                return
            if self.pw1.text() != self.pw2.text():
                self._QMessageBox.warning(self, "รหัสผ่าน", "รหัสผ่านทั้งสองช่องไม่ตรงกัน")
                return
        if "pseudonym" in ms and len(self.secret.text()) < 8:
            self._QMessageBox.warning(self, "รหัสลับ", "รหัสลับต้องยาวอย่างน้อย 8 ตัวอักษร")
            return
        self.accept()

    def result_spec(self):
        from .protect import ProtectSpec
        return ProtectSpec(self._methods(), self.pw1.text(), self.secret.text())
