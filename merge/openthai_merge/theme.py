"""ธีมหน้าตา (สว่าง / มืด / ตามระบบ) — สีชุดเดียวกับ OpenThai OCR และ OpenThai ถอดเสียง"""
from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPainterPath,
                           QPalette, QPen)

PALETTES = {
    "light": dict(BG="#F4F6F8", CARD="#FFFFFF", CARD2="#EEF2F4", BORDER="#DDE3E7", TEXT="#14212B",
                  MUTED="#5B6B73", ACCENT="#0F766E", ACCENT_HOVER="#115E59", ON_ACCENT="#FFFFFF",
                  SEL="#CCEFEA", LOW="#FFF3B0", LOW_FG="#14212B", OK="#15803D", ERR="#B91C1C",
                  WARN="#B45309", A="#2563EB", B="#D97706", MISS="#FDE2E1", NEW="#FFF2CC"),
    "dark": dict(BG="#0F1417", CARD="#182024", CARD2="#1F2A2F", BORDER="#2A363C", TEXT="#E6EEF1",
                 MUTED="#93A4AC", ACCENT="#2DD4BF", ACCENT_HOVER="#14B8A6", ON_ACCENT="#04211E",
                 SEL="#134E4A", LOW="#5C4A12", LOW_FG="#FFF3C4", OK="#4ADE80", ERR="#F87171",
                 WARN="#FBBF24", A="#60A5FA", B="#FBBF24", MISS="#5B2323", NEW="#5C4A12"),
}
_FONT_CANDIDATES = ("Leelawadee UI", "Leelawadee", "Thonburi", "Sukhumvit Set", "Noto Sans Thai UI",
                    "Noto Sans Thai", "IBM Plex Sans Thai", "Sarabun", "Tahoma", "Loma", "Garuda", "Waree")

P: dict = dict(PALETTES["light"])
FAMILY = ""
_mode = "system"


def system_is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # noqa: BLE001
        return False


def is_dark() -> bool:
    return P is not None and P.get("BG") == PALETTES["dark"]["BG"]


def mode() -> str:
    return _mode


def pick_family() -> str:
    fams = set(QFontDatabase.families())
    return next((f for f in _FONT_CANDIDATES if f in fams), "")


def apply(app, m: str = "system"):
    global _mode, FAMILY
    _mode = m
    dark = system_is_dark() if m == "system" else m == "dark"
    P.clear()
    P.update(PALETTES["dark" if dark else "light"])
    if not FAMILY:
        FAMILY = pick_family()
    f = QFont(FAMILY) if FAMILY else QFont(app.font())
    f.setPointSize(10)
    app.setFont(f)
    pal = QPalette()
    c = {k: QColor(v) for k, v in P.items()}
    pal.setColor(QPalette.Window, c["BG"])
    pal.setColor(QPalette.WindowText, c["TEXT"])
    pal.setColor(QPalette.Base, c["CARD2"])
    pal.setColor(QPalette.AlternateBase, c["CARD"])
    pal.setColor(QPalette.Text, c["TEXT"])
    pal.setColor(QPalette.Button, c["CARD2"])
    pal.setColor(QPalette.ButtonText, c["TEXT"])
    pal.setColor(QPalette.Highlight, c["ACCENT"])
    pal.setColor(QPalette.HighlightedText, c["ON_ACCENT"])
    pal.setColor(QPalette.ToolTipBase, c["CARD"])
    pal.setColor(QPalette.ToolTipText, c["TEXT"])
    pal.setColor(QPalette.PlaceholderText, c["MUTED"])
    pal.setColor(QPalette.Link, c["ACCENT"])
    pal.setColor(QPalette.Mid, c["BORDER"])
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, c["MUTED"])
    app.setPalette(pal)
    app.setStyleSheet(qss())


_ICONS: dict = {}


def _make_icons() -> dict:
    """วาดไอคอนเล็ก ๆ (เครื่องหมายถูก / ลูกศร) ตามสีธีม เก็บไว้ในโฟลเดอร์ชั่วคราว"""
    key = "dark" if is_dark() else "light"
    d = os.path.join(tempfile.gettempdir(), f"openthai_merge_ui_{key}")
    os.makedirs(d, exist_ok=True)
    out = {}

    def draw(name, fn, w=32, h=32):
        path = os.path.join(d, name + ".png")
        img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        fn(p)
        p.end()
        img.save(path)
        out[name] = path.replace("\\", "/")

    def check(p):
        p.setPen(QPen(QColor(P["ON_ACCENT"]), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath(QPointF(7, 17))
        path.lineTo(13.5, 23)
        path.lineTo(25, 9)
        p.drawPath(path)

    def tri(down):
        def f(p):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(P["MUTED"]))
            path = QPainterPath()
            if down:
                path.moveTo(6, 11); path.lineTo(26, 11); path.lineTo(16, 23)
            else:
                path.moveTo(6, 21); path.lineTo(26, 21); path.lineTo(16, 9)
            path.closeSubpath()
            p.drawPath(path)
        return f

    draw("check", check)
    draw("down", tri(True))
    draw("up", tri(False))
    return out


def qss() -> str:
    c = P
    try:
        ic = _make_icons()
    except Exception:  # noqa: BLE001  ถ้าเขียนไฟล์ชั่วคราวไม่ได้ ก็ใช้หน้าตาพื้นฐานของ Qt
        ic = {}
    extra = ""
    if ic:
        extra = f"""
QCheckBox::indicator, QListView::indicator, QTableView::indicator {{ width: 15px; height: 15px; border: 1px solid {c['MUTED']};
        border-radius: 4px; background: {c['CARD']}; }}
QCheckBox::indicator:checked, QListView::indicator:checked, QTableView::indicator:checked {{ background: {c['ACCENT']}; border-color: {c['ACCENT']};
        image: url({ic['check']}); }}
QCheckBox::indicator:disabled {{ border-color: {c['BORDER']}; }}
QComboBox::down-arrow {{ image: url({ic['down']}); width: 10px; height: 10px; }}
QSpinBox {{ padding-right: 18px; }}
QSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 18px; border: none;
        background: transparent; }}
QSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 18px; border: none;
        background: transparent; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {c['BORDER']}; }}
QSpinBox::up-arrow {{ image: url({ic['up']}); width: 9px; height: 9px; }}
QSpinBox::down-arrow {{ image: url({ic['down']}); width: 9px; height: 9px; }}
"""
    return extra + f"""
QWidget {{ color: {c['TEXT']}; }}
QMainWindow, QDialog, #App {{ background: {c['BG']}; }}
QToolTip {{ background: {c['CARD']}; color: {c['TEXT']}; border: 1px solid {c['BORDER']}; padding: 6px; }}

#Head {{ background: {c['CARD']}; border-bottom: 1px solid {c['BORDER']}; }}
#HeadTitle {{ font-size: 16pt; font-weight: bold; background: transparent; }}
#HeadSub, #Muted {{ color: {c['MUTED']}; background: transparent; }}
#HeadSub {{ font-size: 9pt; }}
#Foot {{ color: {c['MUTED']}; font-size: 9pt; }}

QFrame#Card {{ background: {c['CARD']}; border: 1px solid {c['BORDER']}; border-radius: 10px; }}
QFrame#Card QLabel {{ background: transparent; }}
QLabel#CardTitle {{ color: {c['ACCENT']}; font-weight: bold; font-size: 10.5pt; }}
QLabel#Badge {{ background: {c['CARD2']}; color: {c['MUTED']}; border-radius: 8px; padding: 1px 8px; font-size: 9pt; }}
QLabel#Drop {{ color: {c['MUTED']}; border: 2px dashed {c['BORDER']}; border-radius: 10px; background: {c['CARD2']}; }}
QLabel#Drop[hover="true"] {{ border-color: {c['ACCENT']}; color: {c['ACCENT']}; background: {c['SEL']}; }}

QPushButton {{ background: {c['CARD2']}; border: 1px solid {c['BORDER']}; border-radius: 7px; padding: 6px 14px; }}
QPushButton:hover {{ background: {c['BORDER']}; }}
QPushButton:pressed {{ background: {c['BORDER']}; }}
QPushButton:disabled {{ color: {c['MUTED']}; background: {c['CARD2']}; border-color: {c['CARD2']}; }}
QPushButton#Accent {{ background: {c['ACCENT']}; color: {c['ON_ACCENT']}; border: 1px solid {c['ACCENT']};
                      font-weight: bold; padding: 7px 18px; }}
QPushButton#Accent:hover {{ background: {c['ACCENT_HOVER']}; border-color: {c['ACCENT_HOVER']}; }}
QPushButton#Accent:disabled {{ background: {c['BORDER']}; border-color: {c['BORDER']}; color: {c['MUTED']}; }}
QPushButton#Link {{ background: transparent; border: none; color: {c['ACCENT']}; padding: 2px 4px; }}
QPushButton#Link:hover {{ text-decoration: underline; }}

QPushButton#Seg {{ background: {c['CARD2']}; color: {c['MUTED']}; border: none; border-radius: 0; padding: 5px 12px;
                   font-size: 9pt; }}
QPushButton#Seg:checked {{ background: {c['SEL']}; color: {c['TEXT']}; font-weight: bold; }}
QPushButton#Seg:hover:!checked {{ background: {c['BORDER']}; }}
QPushButton#SegFirst {{ border-top-left-radius: 7px; border-bottom-left-radius: 7px; }}

QComboBox, QSpinBox, QLineEdit {{ background: {c['CARD2']}; border: 1px solid {c['BORDER']}; border-radius: 6px;
                                 padding: 3px 6px; min-height: 20px; }}
QComboBox:focus, QSpinBox:focus {{ border-color: {c['ACCENT']}; }}
QComboBox:disabled, QSpinBox:disabled {{ color: {c['MUTED']}; background: {c['CARD']}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {c['CARD']}; border: 1px solid {c['BORDER']};
                               selection-background-color: {c['ACCENT']}; selection-color: {c['ON_ACCENT']}; }}

QTableView, QTableWidget, QListWidget, QTextBrowser {{ background: {c['CARD2']}; border: 1px solid {c['BORDER']};
        border-radius: 6px; gridline-color: {c['BORDER']}; alternate-background-color: {c['CARD']};
        selection-background-color: {c['ACCENT']}; selection-color: {c['ON_ACCENT']}; }}
QHeaderView::section {{ background: {c['CARD']}; color: {c['MUTED']}; border: none;
        border-right: 1px solid {c['BORDER']}; border-bottom: 1px solid {c['BORDER']}; padding: 4px 6px; font-weight: bold; }}
QTableCornerButton::section {{ background: {c['CARD']}; border: none; }}
QListWidget::item {{ padding: 3px; }}
QCheckBox {{ background: transparent; spacing: 6px; }}

QProgressBar {{ background: {c['CARD2']}; border: none; border-radius: 4px; max-height: 8px; }}
QProgressBar::chunk {{ background: {c['ACCENT']}; border-radius: 4px; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {c['CARD']}; border: none; width: 10px; height: 10px; }}
QScrollBar::handle {{ background: {c['BORDER']}; border-radius: 5px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {c['MUTED']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QSplitter::handle {{ background: transparent; }}
QToolButton#More {{ background: {c['CARD2']}; border: 1px solid {c['BORDER']}; border-radius: 7px; padding: 5px 8px; }}
QToolButton#More:hover {{ background: {c['BORDER']}; }}
QToolButton#More::menu-indicator {{ image: none; width: 0; }}
QToolButton#Del {{ background: transparent; border: none; color: {c['MUTED']}; font-size: 11pt; padding: 0 6px; }}
QToolButton#Del:hover {{ color: {c['ERR']}; }}
QToolButton#Help {{ background: {c['CARD2']}; border: 1px solid {c['BORDER']}; border-radius: 9px; color: {c['ACCENT']};
                    font-weight: bold; min-width: 18px; max-width: 18px; min-height: 18px; max-height: 18px; padding: 0; }}
QToolButton#Help:hover {{ background: {c['SEL']}; }}
"""
