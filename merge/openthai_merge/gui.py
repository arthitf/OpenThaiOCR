"""หน้าจอโปรแกรม (PySide6) — หน้าตาชุดเดียวกับ OpenThai OCR / OpenThai ถอดเสียง"""
from __future__ import annotations

import html
import os
import re
import sys
import traceback

import polars as pl
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableView, QTableWidget, QTableWidgetItem,
                               QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME, APP_NAME_TH, CREDIT, __version__
from . import engine as E
from . import theme as T
from .widgets import JOIN_EXPLAIN, JOIN_SHORT, KEY_EXPLAIN, ExampleCanvas, HelpDialog, JoinTile

PREVIEW_ROWS = 200
FILE_FILTER = "ไฟล์ตาราง (*.xlsx *.xlsm *.xlsb *.xls *.ods *.csv *.txt *.tsv);;ทุกไฟล์ (*)"


def no_dialog() -> bool:
    return bool(os.environ.get("OPENTHAI_MERGE_NO_DIALOG"))


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


def _log(*a):
    if sys.stderr is not None:  # โปรแกรมแบบ windowed บน Windows ไม่มี stderr
        try:
            print(*a, file=sys.stderr)
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- งานเบื้องหลัง


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str, str)
    progress = Signal(float)

    cancelled = Signal(str)

    def __init__(self, fn, *args, with_progress=False, parent=None, **kwargs):
        super().__init__(parent)
        self._fn, self._args, self._wp, self._kw = fn, args, with_progress, kwargs

    def run(self):
        try:
            kw = dict(self._kw)
            if self._wp:
                kw["progress"] = self.progress.emit
            out = self._fn(*self._args, **kw)
            self.done.emit(out)
        except E.Cancelled as e:
            self.cancelled.emit(str(e))
        except E.MergeError as e:
            self.failed.emit(str(e), "")
        except MemoryError:
            self.failed.emit("หน่วยความจำไม่พอสำหรับข้อมูลชุดนี้ — ลองเลือกคอลัมน์จาก B ให้น้อยลง หรือบันทึกเป็น CSV", "")
        except Exception as e:  # noqa: BLE001  ไม่กลืน error เงียบ
            self.failed.emit(f"เกิดข้อผิดพลาดที่ไม่คาดคิด: {type(e).__name__}: {e}", traceback.format_exc())


# ---------------------------------------------------------------- ส่วนประกอบ


def card(title: str, on_help=None) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 8, 12, 10)
    lay.setSpacing(6)
    head = QHBoxLayout()
    head.setSpacing(6)
    t = QLabel(title)
    t.setObjectName("CardTitle")
    head.addWidget(t)
    if on_help:
        b = QToolButton()
        b.setObjectName("Help")
        b.setText("?")
        b.setToolTip("ดูคำอธิบายพร้อมภาพ")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(on_help)
        head.addWidget(b)
    head.addStretch(1)
    lay.addLayout(head)
    return f, lay, head


class FrameModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self._cols, self._rows = [], []

    def set_frame(self, df):
        self.beginResetModel()
        self._cols = list(df.columns) if df is not None else []
        self._rows = df.head(PREVIEW_ROWS).rows() if df is not None else []
        self.endResetModel()

    def rowCount(self, p=QModelIndex()):
        return 0 if p.isValid() else len(self._rows)

    def columnCount(self, p=QModelIndex()):
        return 0 if p.isValid() else len(self._cols)

    def data(self, idx, role=Qt.DisplayRole):
        if role in (Qt.DisplayRole, Qt.ToolTipRole) and idx.isValid():
            v = self._rows[idx.row()][idx.column()]
            return "" if v is None else str(v)
        return None

    def headerData(self, s, o, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        return self._cols[s] if o == Qt.Horizontal else str(s + 1)


class FilePanel(QFrame):
    loaded = Signal()
    busy = Signal(bool)
    error = Signal(str, str)

    def __init__(self, side: str, title: str, settings: QSettings):
        super().__init__()
        self.setObjectName("Card")
        self.side, self.settings = side, settings
        self.path: str | None = None
        self.df: pl.DataFrame | None = None
        self._worker = None
        self._pending = False
        self._suppress = False
        self.setAcceptDrops(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(6)
        head = QHBoxLayout()
        self.dot = QLabel("●")
        self.title = QLabel(title)
        self.title.setObjectName("CardTitle")
        self.badge = QLabel("")
        self.badge.setObjectName("Badge")
        self.badge.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        self.badge.hide()
        head.addWidget(self.dot)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.badge)
        lay.addLayout(head)

        self.btn = QPushButton("เลือกไฟล์…")
        self.btn.clicked.connect(self.choose)
        self.name = QLabel("ยังไม่ได้เลือกไฟล์")
        self.name.setObjectName("Muted")
        self.name.setMinimumWidth(40)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = QHBoxLayout()
        row.addWidget(self.btn)
        row.addWidget(self.name, 1)
        lay.addLayout(row)

        self.sheet = QComboBox()
        self.sheet.setMinimumContentsLength(10)
        self.sheet.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.header = QSpinBox()
        self.header.setRange(1, 10000)
        self.header.setToolTip("ถ้าบรรทัดบนสุดเป็นชื่อรายงาน ให้เลือกแถวที่เป็นหัวคอลัมน์จริง\nดูจากตารางตัวอย่างด้านล่างได้เลย")
        opt = QHBoxLayout()
        lab = QLabel("ชีต")
        lab.setObjectName("Muted")
        opt.addWidget(lab)
        opt.addWidget(self.sheet, 1)
        lab2 = QLabel("หัวตารางอยู่แถวที่")
        lab2.setObjectName("Muted")
        opt.addWidget(lab2)
        opt.addWidget(self.header)
        lay.addLayout(opt)
        self.sheet.currentIndexChanged.connect(self._reload)
        self.header.valueChanged.connect(self._reload)

        self.model = FrameModel()
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setAlternatingRowColors(True)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.horizontalHeader().setDefaultSectionSize(110)
        self.view.verticalHeader().setDefaultSectionSize(22)
        self.view.setMinimumHeight(60)
        self.hint = QLabel("⇩\nลากไฟล์ Excel / CSV มาวางที่นี่\nหรือกดปุ่ม \"เลือกไฟล์…\"")
        self.hint.setObjectName("Drop")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setMinimumHeight(60)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.hint)
        self.stack.addWidget(self.view)
        lay.addWidget(self.stack, 1)
        self._set_controls(False)
        self.restyle()

    def restyle(self):
        self.dot.setStyleSheet(f"color: {T.P[self.side]}; font-size: 13pt; background: transparent;")

    def _set_badge(self, text: str):
        self.badge.setText(text)
        self.badge.ensurePolished()   # ให้ได้ขนาดฟอนต์ตาม stylesheet ก่อนวัดความกว้าง
        self.badge.setMinimumWidth(self.badge.fontMetrics().horizontalAdvance(text) + 24)
        self.badge.show()
        self.layout().invalidate()
        self.layout().activate()

    def _set_controls(self, has_file: bool):
        self.sheet.setEnabled(has_file and self.sheet.count() > 0)
        self.header.setEnabled(has_file)

    def _drop_hover(self, on: bool):
        self.hint.setProperty("hover", "true" if on else "false")
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()
            self._drop_hover(True)

    def dragLeaveEvent(self, ev):
        self._drop_hover(False)

    def dropEvent(self, ev):
        self._drop_hover(False)
        urls = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.open_path(urls[0])

    def choose(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        p, _ = QFileDialog.getOpenFileName(self, f"เลือกไฟล์ {self.side}", start, FILE_FILTER)
        if p:
            self.open_path(p)

    def open_path(self, path: str):
        try:
            E.file_kind(path)
            sheets = E.list_sheets(path)
        except E.MergeError as e:
            self.error.emit(str(e), "")
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.path = path
        self.name.setText(os.path.basename(path))
        self.name.setStyleSheet(f"font-weight: bold; color: {T.P['TEXT']}; background: transparent;")
        self.name.setToolTip(path)
        self._suppress = True
        self.sheet.clear()
        self.sheet.addItems(sheets)
        self.sheet.setPlaceholderText("" if sheets else "(CSV ไม่มีชีต)")
        self.header.setValue(1)
        self._suppress = False
        self._set_controls(True)
        self._reload()

    def _reload(self):
        if self._suppress or not self.path:
            return
        if self._worker and self._worker.isRunning():
            self._pending = True
            return
        self._pending = False
        self._set_badge("กำลังอ่าน…")
        self.busy.emit(True)
        self._worker = Worker(E.load_table, self.path, self.sheet.currentText() or None, self.header.value(),
                              parent=self)
        self._worker.done.connect(self._on_loaded)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._after)
        self._worker.start()

    def _after(self):
        self.busy.emit(False)
        if self._pending:
            self._reload()

    def _on_loaded(self, df):
        self.df = df
        self.model.set_frame(df)
        self.stack.setCurrentIndex(1)
        hh = self.view.horizontalHeader()
        for i in range(min(df.width, 60)):  # ไฟล์กว้างมากไม่ต้องวัดทุกคอลัมน์
            self.view.resizeColumnToContents(i)
            hh.resizeSection(i, max(60, min(hh.sectionSize(i), 220)))
        self._set_badge(f"{df.height:,} แถว · {df.width} คอลัมน์")
        self.loaded.emit()

    def _on_failed(self, msg, detail):
        self.df = None
        self.model.set_frame(None)
        self.stack.setCurrentIndex(0)
        self._set_badge("อ่านไม่ได้")
        self.loaded.emit()
        self.error.emit(msg, detail)


# ---------------------------------------------------------------- เดา key

_SYNONYMS = [
    {"PID", "CID", "PERSON_ID", "PERSONID", "IDCARD", "ID_CARD", "เลขบัตร", "เลขบัตรประชาชน",
     "เลขประจำตัวประชาชน", "บัตรประชาชน", "เลขเฉพาะ", "เลขประจำตัว"},
    {"HCODE", "HMAIN", "HOSPCODE", "HCODE5", "รหัสหน่วยบริการ", "รหัสสถานพยาบาล", "HSUB", "HMAIN_OP"},
    {"HN"}, {"AN"}, {"TRAN_ID", "TRANID", "REP", "REP_NO"},
]


def _norm_name(s: str) -> str:
    return re.sub(r"[\s_\-.]", "", s).upper()


def suggest_pair(a_cols: list[str], b_cols: list[str]) -> tuple[str, str] | None:
    nb = {_norm_name(c): c for c in b_cols}
    for c in a_cols:
        if _norm_name(c) in nb:
            return c, nb[_norm_name(c)]
    for group in _SYNONYMS:
        g = {_norm_name(x) for x in group}
        ca = next((c for c in a_cols if _norm_name(c) in g), None)
        cb = next((c for c in b_cols if _norm_name(c) in g), None)
        if ca and cb:
            return ca, cb
    return None


def detect_kind(a: pl.DataFrame, col_a: str, b: pl.DataFrame | None, col_b: str | None) -> tuple[str, str]:
    """ดูค่าจริงจากทั้ง A และ B + ชื่อคอลัมน์ แล้วเลือกชนิด key ให้"""
    va = a.get_column(col_a).drop_nulls().head(300).to_list() if col_a in a.columns else []
    vb = (b.get_column(col_b).drop_nulls().head(300).to_list()
          if b is not None and col_b and col_b in b.columns else [])
    return E.guess_kind(va, col_a, vb, col_b or "")


# ---------------------------------------------------------------- หน้าต่างหลัก


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("arthit.f", "OpenThaiMerge")
        self.setWindowTitle(f"{APP_NAME_TH} {__version__}")
        ico = resource_path("assets/app_icon.png")
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))
        self._result: E.MergeResult | None = None
        self._result_settings = None
        self._worker = None
        self._busy_count = 0
        self._auto_reason: dict = {}
        self._auto_unchecked: set = set()
        self.last_error = ""
        self.tiles = {}

        root = QWidget()
        root.setObjectName("App")
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self._build_header())

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(12, 10, 12, 4)

        # ---- ไฟล์
        self.pa = FilePanel("A", "ไฟล์ A · ไฟล์หลัก", self.settings)
        self.pb = FilePanel("B", "ไฟล์ B · ไฟล์ที่จะดึงข้อมูลมาเติม", self.settings)
        for p in (self.pa, self.pb):
            p.loaded.connect(self._files_changed)
            p.busy.connect(self._panel_busy)
            p.error.connect(self._show_error)
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(10)
        tl.addWidget(self.pa)
        tl.addWidget(self.pb)

        # ---- ① key
        g1, l1, _ = card("① จับคู่ด้วยคอลัมน์", self.help)
        self.keys = QTableWidget(0, 5)
        self.keys.setHorizontalHeaderLabels(["คอลัมน์ใน A", "คอลัมน์ใน B", "ชนิด key", "เลข 0 นำหน้า", ""])
        hh = self.keys.horizontalHeader()
        for i in range(3):
            hh.setSectionResizeMode(i, QHeaderView.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.keys.verticalHeader().setVisible(False)
        self.keys.verticalHeader().setDefaultSectionSize(32)
        self.keys.setSelectionMode(QAbstractItemView.NoSelection)
        self.keys.setShowGrid(False)
        self.keys.setMinimumHeight(70)
        l1.addWidget(self.keys, 1)
        r = QHBoxLayout()
        self.btn_add_key = QPushButton("+ เพิ่ม key")
        self.btn_add_key.setToolTip("ใช้หลายคอลัมน์ร่วมกัน เช่น เลขบัตร + วันที่รับบริการ")
        self.btn_add_key.clicked.connect(lambda: self.add_key_row())
        r.addWidget(self.btn_add_key)
        hint = QLabel("ใช้หลายคอลัมน์ร่วมกันได้ เช่น เลขบัตร + วันที่")
        hint.setObjectName("Muted")
        r.addWidget(hint, 1)
        l1.addLayout(r)

        # ---- ② วิธีรวม
        g2, l2, _ = card("② วิธีรวม", self.help)
        tiles = QHBoxLayout()
        tiles.setSpacing(6)
        self.join_group = QButtonGroup(self)
        self.join_group.setExclusive(True)
        for how in E.JOIN_TYPES:
            t = JoinTile(how)
            self.tiles[how] = t
            self.join_group.addButton(t)
            tiles.addWidget(t)
        self.tiles["left"].setChecked(True)
        self.join_group.buttonToggled.connect(self._how_changed)
        l2.addLayout(tiles)
        dup_row = QHBoxLayout()
        lab = QLabel("ถ้า key ใน B ซ้ำ")
        lab.setObjectName("Muted")
        self.dup = QComboBox()
        for k, v in E.DUP_MODES.items():
            self.dup.addItem(v, k)
        self.dup.setToolTip("เช่น คนเดียวมีหลายแถวในไฟล์ B\n• ใช้ทุกแถว: แถวของ A จะถูกทำซ้ำ (ตรวจได้ครบ)\n"
                            "• ใช้แถวแรก/สุดท้าย: ได้ 1 แถวต่อ 1 key เหมือน VLOOKUP\n"
                            "• รวมค่าไว้ในช่องเดียว: เช่น \"UCS, OFC\"\nรายการที่ซ้ำทั้งหมดจะแยกไว้ในชีต \"key ซ้ำใน B\"")
        self.dup.currentIndexChanged.connect(self._invalidate)
        self.chk_count = QCheckBox("นับจำนวนที่พบใน B")
        self.chk_count.setToolTip("บอกว่าแต่ละแถวของ A พบใน B กี่แถว (0 = ไม่พบ, มากกว่า 1 = ซ้ำ)")
        self.chk_count.toggled.connect(self._invalidate)
        dup_row.addWidget(lab)
        dup_row.addWidget(self.dup, 1)
        dup_row.addWidget(self.chk_count)
        l2.addLayout(dup_row)
        opts = QHBoxLayout()
        self.chk_keys = QCheckBox("แสดง key ที่ปรับแล้ว")
        self.chk_keys.setToolTip("เพิ่มคอลัมน์ KEY_... ในผลลัพธ์ ไว้ตรวจว่าโปรแกรมจับคู่ด้วยค่าอะไร")
        self.chk_keys.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.chk_keys.toggled.connect(self._invalidate)
        self.chk_types = QCheckBox("แปลงตัวเลข/วันที่ให้ Excel")
        self.chk_types.setToolTip("แปลงตัวเลขและวันที่ให้ Excel คำนวณ/เรียงได้\n"
                                  "เลข 13 หลัก รหัสที่มี 0 นำหน้า และคอลัมน์รหัส (PID, HCODE, HMAIN ฯลฯ) ยังเป็นข้อความ")
        self.chk_types.setChecked(True)
        opts.addWidget(self.chk_keys)
        opts.addWidget(self.chk_types)
        opts.addStretch(1)
        l2.addLayout(opts)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(10)
        ll.addWidget(g1, 1)
        ll.addWidget(g2, 0)

        # ---- ③ คอลัมน์จาก B
        self.g3, l3, _ = card("③ คอลัมน์ที่ดึงจาก B", self.help)
        self.bcols = QTableWidget(0, 2)
        self.bcols.setHorizontalHeaderLabels(["คอลัมน์ใน B", "ใส่ลงใน"])
        bh = self.bcols.horizontalHeader()
        bh.setSectionResizeMode(0, QHeaderView.Stretch)
        bh.setSectionResizeMode(1, QHeaderView.Stretch)
        self.bcols.verticalHeader().setVisible(False)
        self.bcols.verticalHeader().setDefaultSectionSize(30)
        self.bcols.setSelectionMode(QAbstractItemView.NoSelection)
        self.bcols.setShowGrid(False)
        self.bcols.setToolTip("ติ๊กคอลัมน์ที่จะดึงมา แล้วเลือกว่าจะเป็นคอลัมน์ใหม่\n"
                              "หรือเติมลงคอลัมน์เดิมของ A (เช่น ชื่อ/เบอร์โทรที่ว่างอยู่)")
        self.bcols.itemChanged.connect(lambda it: (self._auto_unchecked.discard(it.text()), self._invalidate()))
        l3.addWidget(self.bcols, 1)
        self.chk_over = QCheckBox("เขียนทับค่าเดิมใน A")
        self.chk_over.setToolTip("ปกติจะเติมเฉพาะช่องที่ว่างของ A\nถ้าติ๊ก จะใช้ค่าจาก B แทนค่าเดิมทุกช่องที่ B มีข้อมูล\n"
                                 "ช่องที่ถูกเติม/เขียนทับจะระบายสีเขียวในไฟล์ Excel")
        self.chk_over.toggled.connect(self._invalidate)
        l3.addWidget(self.chk_over)
        r3 = QHBoxLayout()
        for txt, on in (("ทั้งหมด", True), ("ไม่เลือก", False)):
            b = QPushButton(txt)
            b.clicked.connect(lambda _=False, on=on: self._check_all(on))
            r3.addWidget(b)
        l3.addLayout(r3)

        # ---- ④ ตรวจสอบและบันทึก
        g4, l4, h4 = card("④ ตรวจสอบและบันทึก")
        self.seg_guide = QPushButton("ภาพอธิบาย")
        self.seg_result = QPushButton("ผลตรวจสอบ")
        self.seg_guide.setStyleSheet("border-top-left-radius: 7px; border-bottom-left-radius: 7px;")
        self.seg_result.setStyleSheet("border-top-right-radius: 7px; border-bottom-right-radius: 7px;")
        sg = QButtonGroup(self)
        h4.setSpacing(0)
        for i, b in enumerate((self.seg_guide, self.seg_result)):
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            sg.addButton(b, i)
            h4.addWidget(b)
        self.seg_guide.setChecked(True)
        sg.idClicked.connect(lambda i: self.right_stack.setCurrentIndex(i))
        self.right_stack = QStackedWidget()
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        sc.setWidget(self._build_guide())
        self.right_stack.addWidget(sc)
        self.summary = QTextBrowser()
        self.right_stack.addWidget(self.summary)
        l4.addWidget(self.right_stack, 1)
        r4 = QHBoxLayout()
        self.btn_check = QPushButton("ตรวจสอบการจับคู่")
        self.btn_check.clicked.connect(lambda: self.check())
        self.btn_csv = QPushButton("บันทึก CSV…")
        self.btn_csv.clicked.connect(lambda: self.save("csv"))
        self.btn_xlsx = QPushButton("บันทึกเป็น Excel…")
        self.btn_xlsx.setObjectName("Accent")
        self.btn_xlsx.clicked.connect(lambda: self.save("xlsx"))
        r4.addWidget(self.btn_check)
        r4.addStretch(1)
        r4.addWidget(self.btn_csv)
        r4.addWidget(self.btn_xlsx)
        l4.addLayout(r4)

        bottom = QWidget()
        bo = QHBoxLayout(bottom)
        bo.setContentsMargins(0, 0, 0, 0)
        bo.setSpacing(10)
        bo.addWidget(left, 43)
        bo.addWidget(self.g3, 22)
        bo.addWidget(g4, 35)

        split = self.split = QSplitter(Qt.Vertical)
        split.setHandleWidth(10)
        split.addWidget(top)
        split.addWidget(bottom)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 6)
        split.setChildrenCollapsible(False)
        bl.addWidget(split, 1)
        rl.addWidget(body, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(14, 2, 14, 6)
        credit = QLabel(f"พัฒนาโดย {CREDIT.split(' ')[0]} · เวอร์ชัน {__version__} · ข้อมูลประมวลผลในเครื่องนี้เท่านั้น")
        credit.setObjectName("Foot")
        self.status = QLabel("")
        self.status.setObjectName("Foot")
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(220)
        self.progress.hide()
        self.btn_cancel = QPushButton("ยกเลิก")
        self.btn_cancel.setToolTip("หยุดบันทึกไฟล์ (ไฟล์เดิมจะไม่ถูกเขียนทับ)")
        self.btn_cancel.clicked.connect(self.cancel_work)
        self.btn_cancel.hide()
        self._cancel_flag = False
        foot.addWidget(credit)
        foot.addStretch(1)
        foot.addWidget(self.status)
        foot.addSpacing(6)
        foot.addWidget(self.progress)
        foot.addWidget(self.btn_cancel)
        rl.addLayout(foot)

        self.setCentralWidget(root)
        self.setMinimumSize(1200, 660)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1320, 780)
        self._sized = False
        self.refresh_guide()
        self._update_buttons()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._sized:  # แบ่งพื้นที่ไฟล์/ตั้งค่า ~45:55 ตามความสูงจอ
            self._sized = True
            h = max(400, self.split.height())
            self.split.setSizes([int(h * 0.45), h - int(h * 0.45)])

    # ------------------------------------------------------------ หัวโปรแกรม / ธีม
    def _build_header(self) -> QWidget:
        head = QFrame()
        head.setObjectName("Head")
        h = QHBoxLayout(head)
        h.setContentsMargins(16, 8, 16, 8)
        icon = QLabel()
        pm = QPixmap(resource_path("assets/app_icon.png"))
        if not pm.isNull():
            icon.setPixmap(pm.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        icon.setStyleSheet("background: transparent;")
        h.addWidget(icon)
        h.addSpacing(8)
        tv = QVBoxLayout()
        tv.setSpacing(0)
        t = QLabel(APP_NAME_TH)
        t.setObjectName("HeadTitle")
        s = QLabel("จับคู่และรวมข้อมูล Excel / CSV สองไฟล์ ปรับ key ให้ตรงกันอัตโนมัติ · ทำงานออฟไลน์")
        s.setObjectName("HeadSub")
        tv.addWidget(t)
        tv.addWidget(s)
        h.addLayout(tv)
        h.addStretch(1)
        for txt, fn in (("คู่มือ", self.help), ("เกี่ยวกับ", self.about)):
            b = QPushButton(txt)
            b.setObjectName("Link")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addSpacing(12)
        self.theme_group = QButtonGroup(self)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        cur = self.settings.value("theme", "system")
        for i, (val, lab) in enumerate((("light", "สว่าง"), ("dark", "มืด"), ("system", "ตามระบบ"))):
            b = QPushButton(lab)
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setProperty("mode", val)
            if i == 0:
                b.setStyleSheet("border-top-left-radius: 7px; border-bottom-left-radius: 7px;")
            if i == 2:
                b.setStyleSheet("border-top-right-radius: 7px; border-bottom-right-radius: 7px;")
            b.setChecked(val == cur)
            self.theme_group.addButton(b)
            seg.addWidget(b)
        self.theme_group.buttonClicked.connect(lambda b: self.set_theme(b.property("mode")))
        h.addLayout(seg)
        return head

    def set_theme(self, mode: str):
        for b in self.theme_group.buttons():
            b.setChecked(b.property("mode") == mode)
        self.settings.setValue("theme", mode)
        T.apply(QApplication.instance(), mode)
        self.after_theme()

    def after_theme(self):
        for p in (self.pa, self.pb):
            p.restyle()
            if p.path:
                p.name.setStyleSheet(f"font-weight: bold; color: {T.P['TEXT']}; background: transparent;")
        if self._result is not None:
            self.render_summary(self._result)
        self.refresh_guide()
        for w in QApplication.allWidgets():
            w.update()

    # ------------------------------------------------------------ ภาพอธิบาย
    def _build_guide(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)
        self.g_title = QLabel()
        self.g_title.setStyleSheet("font-weight: bold; background: transparent;")
        self.g_canvas = ExampleCanvas()
        self.g_text = QLabel()
        self.g_text.setObjectName("Muted")
        self.g_text.setWordWrap(True)
        self.g_keys = QLabel()
        self.g_keys.setWordWrap(True)
        self.g_keys.setTextFormat(Qt.RichText)
        self.g_keys.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.g_keys.setStyleSheet("background: transparent;")
        lay.addWidget(self.g_title)
        lay.addWidget(self.g_canvas)
        lay.addWidget(self.g_text)
        lay.addSpacing(4)
        lay.addWidget(self.g_keys, 1)
        return w

    def current_how(self) -> str:
        b = self.join_group.checkedButton() if hasattr(self, "join_group") else None
        return b.how if b else "left"

    def refresh_guide(self):
        if not hasattr(self, "g_title"):
            return
        how = self.current_how()
        self.g_title.setText(f"ตัวอย่าง: {JOIN_SHORT[how]}")
        self.g_canvas.set_how(how)
        self.g_text.setText(JOIN_EXPLAIN[how])
        pairs = self.current_pairs(validate=False)
        c = T.P
        if not pairs or self.pa.df is None or self.pb.df is None:
            self.g_keys.setText(f"<span style='color:{c['MUTED']}'>เลือกไฟล์ A และ B แล้ว จะเห็นตัวอย่างการปรับ key "
                                "จากข้อมูลจริงของคุณที่นี่</span>")
            return
        rows = []
        for i, p in enumerate(pairs[:3]):
            why = self.key_reason(i)
            auto = (f"<br><span style='color:{c['ACCENT']}'>✦ เลือกให้อัตโนมัติ: {html.escape(why)}</span>"
                    if why else "")
            rows.append(f"<tr><td colspan='4'><b>{html.escape(p.col_a)} ↔ {html.escape(p.col_b)}</b> "
                        f"<span style='color:{c['MUTED']}'>· {E.KEY_TYPES[p.kind]}</span>{auto}</td></tr>")
            for side, df, col in (("A", self.pa.df, p.col_a), ("B", self.pb.df, p.col_b)):
                if col not in df.columns:
                    continue
                for old, new in self._samples(df, col, p):
                    same = old == new
                    rows.append(f"<tr><td style='color:{c[side]}'><b>&nbsp;{side}&nbsp;</b></td>"
                                f"<td><span>{html.escape(old)}</span></td><td style='color:{c['MUTED']}'>&nbsp;→&nbsp;</td>"
                                f"<td><span style='color:{c['MUTED'] if same else c['ACCENT']}'><b>"
                                f"{html.escape(new) if new else '(ว่าง — ไม่จับคู่)'}</b></span></td></tr>")
        extra = []
        if how in ("left", "inner", "full"):
            dm = self.dup.currentData()
            if dm != "all":
                extra.append(f"key ซ้ำใน B → {E.DUP_MODES[dm]}")
            fills = [(n, t) for n, (chk, t) in self._bcol_state().items() if chk == Qt.Checked and t]
            for n, t in fills[:4]:
                extra.append(f"{html.escape(n)} (B) → {'เขียนทับ' if self.chk_over.isChecked() else 'เติมช่องว่าง'}"
                             f"ใน {html.escape(t)} (A) <span style='background:{c['SEL']}'>&nbsp;สีเขียว&nbsp;</span>")
        ex = ("<p style='margin:6px 0 0 0'><b>ตั้งค่าเพิ่มเติม</b><br>" + "<br>".join(extra) + "</p>") if extra else ""
        self.g_keys.setText("<p style='margin:0 0 2px 0'><b>ตัวอย่างการปรับ key จากไฟล์ของคุณ</b></p>"
                            "<table cellpadding='1' cellspacing='0'>" + "".join(rows) + "</table>" + ex)

    @staticmethod
    def _samples(df: pl.DataFrame, col: str, p: E.KeyPair, n: int = 2) -> list[tuple[str, str | None]]:
        vals = df.get_column(col).head(3000).drop_nulls().unique(maintain_order=True).head(300).to_list()
        changed, same = [], []
        for v in vals:
            k = E.normalize_value(v, p.kind, p.width)[0]
            (changed if k != v else same).append((v, k))
            if len(changed) >= n:
                break
        return (changed + same)[:n]

    # ------------------------------------------------------------ สถานะ
    def _panel_busy(self, on: bool):
        self._busy_count = max(0, self._busy_count + (1 if on else -1))
        self._update_buttons()

    def _main_busy(self):
        return self._worker is not None and self._worker.isRunning()

    def _is_busy(self):
        return self._busy_count > 0 or self._main_busy()

    def _update_buttons(self):
        ready = self.pa.df is not None and self.pb.df is not None and self.keys.rowCount() > 0
        busy = self._is_busy()
        for b in (self.btn_check, self.btn_xlsx, self.btn_csv):
            b.setEnabled(ready and not busy)
        self.btn_add_key.setEnabled(self.pa.df is not None and self.pb.df is not None and not busy)
        mb = self._main_busy()
        for w in (self.pa, self.pb, self.keys, self.chk_keys, self.dup, self.chk_count):
            w.setEnabled(not mb)
        for t in self.tiles.values():
            t.setEnabled(not mb)
        anti = self.current_how() in ("anti_a", "anti_b")
        self.g3.setEnabled(not mb and not anti)
        self.dup.setEnabled(not mb and not anti)
        self.chk_count.setEnabled(not mb and not anti)
        self.seg_result.setEnabled(self._result is not None)

    def _invalidate(self, *_):
        had = self._result is not None
        self._result = None
        self._result_settings = None
        if had:
            self.status.setText("ตั้งค่าเปลี่ยนแล้ว — กดตรวจสอบใหม่")
            self.seg_guide.setChecked(True)
            self.right_stack.setCurrentIndex(0)
        self.refresh_guide()
        if hasattr(self, "seg_result"):
            self.seg_result.setEnabled(False)

    def _show_error(self, msg, detail=""):
        self.last_error = msg
        if no_dialog():
            _log("[แจ้งเตือน]", msg)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("แจ้งเตือน")
        box.setText(msg)
        if detail:
            box.setDetailedText(detail)
        box.exec()

    # ------------------------------------------------------------ key
    def _files_changed(self):
        a, b = self.pa.df, self.pb.df
        old = self.current_pairs(validate=False)
        self.keys.setRowCount(0)
        self._auto_reason = {}
        if a is not None and b is not None:
            kept = [p for p in old if p.col_a in a.columns and p.col_b in b.columns]
            if kept:
                for p in kept:
                    self.add_key_row(p)
            else:
                self.add_key_row(None)
        self._rebuild_bcols()
        self._invalidate()
        self._update_buttons()
        if a is not None and b is not None:
            self.status.setText("พร้อมแล้ว — ตรวจ key แล้วกด \"ตรวจสอบการจับคู่\"")

    def _pick_pair(self, used: list[E.KeyPair]) -> tuple[str, str, str]:
        """เลือกคู่คอลัมน์ให้อัตโนมัติ: หาจากชื่อคอลัมน์ และจากค่าข้างในที่ตรงกัน แล้วเลือกคู่ที่
        ระบุตัวได้ดีที่สุด (ค่าไม่ซ้ำกันมาก เช่น เลขเฉพาะ ดีกว่ารหัสหน่วยบริการที่ซ้ำกันทั้งคอลัมน์)"""
        a, b = self.pa.df, self.pb.df
        ua, ub = {p.col_a for p in used}, {p.col_b for p in used}
        free_a = [c for c in a.columns if c not in ua] or list(a.columns)
        free_b = [c for c in b.columns if c not in ub] or list(b.columns)
        cands = []
        sug = suggest_pair(free_a, free_b)
        if sug:
            same = _norm_name(sug[0]) == _norm_name(sug[1])
            cands.append((sug[0], sug[1], "ชื่อคอลัมน์ตรงกัน" if same else "ชื่อคอลัมน์มีความหมายเดียวกัน"))
        try:
            best = E.suggest_by_values(a, b, exclude_a=ua, exclude_b=ub)
        except Exception:  # noqa: BLE001  การเดาต้องไม่ทำให้โปรแกรมพัง
            best = None
        if best:
            cands.append((best[0], best[1], f"ค่าในสองคอลัมน์ตรงกันประมาณ {best[3] * 100:.0f}% ของตัวอย่าง"))
        if not cands:
            return free_a[0], free_b[0], ""

        def uniqueness(c) -> float:
            kind = detect_kind(a, c[0], b, c[1])[0]
            return E.key_uniqueness(a.get_column(c[0]), kind) * E.key_uniqueness(b.get_column(c[1]), kind)
        # ถ้าเท่ากัน ให้คู่ที่ได้จากชื่อคอลัมน์มาก่อน (อยู่ก่อนในรายการ)
        return max(cands, key=lambda c: uniqueness(c) + (0.05 if c is cands[0] else 0))

    def add_key_row(self, pair: E.KeyPair | None = None):
        a, b = self.pa.df, self.pb.df
        if a is None or b is None:
            return
        r = self.keys.rowCount()
        self.keys.insertRow(r)
        ca, cb, kind = QComboBox(), QComboBox(), QComboBox()
        ca.addItems(a.columns)
        cb.addItems(b.columns)
        for k, v in E.KEY_TYPES.items():
            kind.addItem(v, k)
            kind.setItemData(kind.count() - 1, KEY_EXPLAIN[k], Qt.ToolTipRole)
        w = QSpinBox()
        w.setRange(0, 30)
        w.setSpecialValueText("ตัดทิ้ง")
        w.setSuffix(" หลัก")
        w.setToolTip("ตัดทิ้ง = 04223 กับ 4223 ถือว่าตรงกัน\nใส่จำนวนหลัก = เติม 0 ข้างหน้าให้ครบ เช่น 5 หลัก → 04223")
        rm = QToolButton()
        rm.setObjectName("Del")
        rm.setText("✕")
        rm.setToolTip("ลบ key นี้")
        pair_why = ""
        if pair:
            ca.setCurrentText(pair.col_a)
            cb.setCurrentText(pair.col_b)
            w.setValue(pair.width)
        else:
            col_a, col_b, pair_why = self._pick_pair(self.current_pairs(validate=False))
            ca.setCurrentText(col_a)
            cb.setCurrentText(col_b)
        if pair and pair.kind:
            kind.setCurrentIndex(max(0, kind.findData(pair.kind)))
        else:
            k, why = detect_kind(a, ca.currentText(), b, cb.currentText())
            kind.setCurrentIndex(max(0, kind.findData(k)))
            self._auto_reason[id(kind)] = "; ".join(x for x in (pair_why, why) if x)
        w.setEnabled(kind.currentData() == "digits")

        def redetect(_=None, ca=ca, cb=cb, kind=kind):
            if self.pa.df is not None and self.pb.df is not None:
                k, why = detect_kind(self.pa.df, ca.currentText(), self.pb.df, cb.currentText())
                kind.blockSignals(True)
                kind.setCurrentIndex(max(0, kind.findData(k)))
                kind.blockSignals(False)
                w.setEnabled(k == "digits")
                self._auto_reason[id(kind)] = why
            self._rebuild_bcols()
            self._invalidate()

        def manual_kind(_=None, kind=kind, w=w):
            w.setEnabled(kind.currentData() == "digits")
            self._auto_reason.pop(id(kind), None)
            self._invalidate()

        ca.currentIndexChanged.connect(redetect)
        cb.currentIndexChanged.connect(redetect)
        kind.currentIndexChanged.connect(manual_kind)
        w.valueChanged.connect(self._invalidate)
        rm.clicked.connect(lambda *_, rm=rm: self._remove_key(rm))
        for c, wid in enumerate((ca, cb, kind, w, rm)):
            self.keys.setCellWidget(r, c, wid)
        self._rebuild_bcols()
        self._invalidate()
        self._update_buttons()

    def _remove_key(self, btn):
        for r in range(self.keys.rowCount()):
            if self.keys.cellWidget(r, 4) is btn:
                self.keys.removeRow(r)
                break
        self._rebuild_bcols()
        self._invalidate()
        self._update_buttons()

    # ---- ③ คอลัมน์จาก B
    def _bcol_state(self) -> dict:
        st = {}
        for i in range(self.bcols.rowCount()):
            it = self.bcols.item(i, 0)
            cmb = self.bcols.cellWidget(i, 1)
            if it is not None:
                st[it.text()] = (it.checkState(), cmb.currentData() if cmb else None)
        return st

    def _rebuild_bcols(self):
        """สร้างรายการคอลัมน์ของ B ใหม่ (คงค่าที่เลือกไว้) — คอลัมน์ key ของ B ไม่ต้องดึงซ้ำ"""
        if not hasattr(self, "bcols"):
            return
        a, b = self.pa.df, self.pb.df
        prev = self._bcol_state()
        pairs = self.current_pairs(validate=False)
        keys_a = {p.col_a for p in pairs}
        keys_b = {p.col_b for p in pairs}
        self.bcols.blockSignals(True)
        self.bcols.setRowCount(0)
        if b is not None:
            targets = [c for c in (a.columns if a is not None else []) if c not in keys_a]
            for c in b.columns:
                r = self.bcols.rowCount()
                self.bcols.insertRow(r)
                it = QTableWidgetItem(c)
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                it.setToolTip(c)
                chk, tgt = prev.get(c, (Qt.Checked, None))
                if c in keys_b:
                    if chk == Qt.Checked:
                        self._auto_unchecked.add(c)
                    chk = Qt.Unchecked
                elif c in self._auto_unchecked:      # เคยเป็น key แล้วถูกเปลี่ยน → คืนค่าเดิมให้
                    self._auto_unchecked.discard(c)
                    chk = Qt.Checked
                it.setCheckState(chk)
                self.bcols.setItem(r, 0, it)
                cmb = QComboBox()
                cmb.addItem("＋ คอลัมน์ใหม่", None)
                for t in targets:
                    cmb.addItem(f"เติมใน A: {t}", t)
                if tgt in targets:
                    cmb.setCurrentIndex(cmb.findData(tgt))
                cmb.setToolTip("คอลัมน์ใหม่ = เพิ่มต่อท้ายผลลัพธ์\nเติมใน A = เอาค่าจาก B ไปใส่ช่องที่ว่างของคอลัมน์นั้นใน A")

                cmb.setToolTip(cmb.currentText())

                def on_target(_=None, it=it, cmb=cmb):
                    cmb.setToolTip(cmb.currentText())
                    if cmb.currentData() and it.checkState() != Qt.Checked:
                        self.bcols.blockSignals(True)
                        it.setCheckState(Qt.Checked)
                        self.bcols.blockSignals(False)
                    self._invalidate()
                cmb.currentIndexChanged.connect(on_target)
                self.bcols.setCellWidget(r, 1, cmb)
        self.bcols.blockSignals(False)

    def _check_all(self, on: bool):
        self.bcols.blockSignals(True)
        for i in range(self.bcols.rowCount()):
            self.bcols.item(i, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.bcols.blockSignals(False)
        self._invalidate()

    def _how_changed(self, btn, checked):
        if checked:
            self._invalidate()
            self._update_buttons()

    def set_how(self, how: str):
        self.tiles[how].setChecked(True)

    def current_pairs(self, validate=True) -> list[E.KeyPair]:
        out = []
        if not hasattr(self, "keys"):
            return out
        for r in range(self.keys.rowCount()):
            ca, cb, kind, w = (self.keys.cellWidget(r, c) for c in range(4))
            if ca is None:
                continue
            out.append(E.KeyPair(ca.currentText(), cb.currentText(), kind.currentData(), w.value()))
        if validate:
            seen = set()
            for p in out:
                if (p.col_a, p.col_b) in seen:
                    raise E.MergeError(f"เลือก key ซ้ำกัน: {p.col_a} ↔ {p.col_b} — ลบแถวที่ซ้ำออก")
                seen.add((p.col_a, p.col_b))
        return out

    def key_reason(self, r: int) -> str:
        kind = self.keys.cellWidget(r, 2)
        return self._auto_reason.get(id(kind), "") if kind is not None else ""

    def current_settings(self) -> E.MergeSettings:
        cols, targets = [], {}
        for name, (chk, tgt) in self._bcol_state().items():
            if chk == Qt.Checked:
                cols.append(name)
                if tgt:
                    targets[name] = tgt
        return E.MergeSettings(self.current_pairs(), self.current_how(), cols, self.chk_keys.isChecked(),
                               dup_mode=self.dup.currentData(), targets=targets,
                               overwrite=self.chk_over.isChecked(), add_count=self.chk_count.isChecked())

    # ------------------------------------------------------------ ทำงาน
    def _run(self, fn, args, on_done, label, with_progress=False, cancellable=False, **kwargs):
        import time as _time
        self._cancel_flag = False
        if cancellable:
            kwargs["cancel"] = lambda: self._cancel_flag
        self._worker = Worker(fn, *args, with_progress=with_progress, parent=self, **kwargs)
        self._worker.done.connect(on_done)
        self._worker.failed.connect(self._failed)
        self._worker.cancelled.connect(lambda m: self.status.setText(m))
        self._worker.finished.connect(self._finished)
        t0 = _time.monotonic()

        def on_progress(f):
            self.progress.setValue(int(f * 1000))
            el = _time.monotonic() - t0
            if f > 0.02 and el > 2:
                left = el / f - el
                eta = f"{left / 60:.0f} นาที" if left >= 90 else f"{max(1, left):.0f} วินาที"
                self.status.setText(f"{label} {f * 100:.0f}% · เหลือประมาณ {eta}")
            else:
                self.status.setText(f"{label} {f * 100:.0f}%")
        if with_progress:
            self.progress.setRange(0, 1000)
            self.progress.setValue(0)
            self._worker.progress.connect(on_progress)
        else:
            self.progress.setRange(0, 0)
        self.progress.show()
        self.btn_cancel.setVisible(cancellable)
        self.btn_cancel.setEnabled(True)
        self.status.setText(label)
        self._worker.start()
        self._update_buttons()

    def cancel_work(self):
        self._cancel_flag = True
        self.btn_cancel.setEnabled(False)
        self.status.setText("กำลังยกเลิก…")

    def _failed(self, msg, detail):
        self.status.setText("ไม่สำเร็จ")
        self._show_error(msg, detail)

    def _finished(self):
        self.progress.hide()
        self.btn_cancel.hide()
        self._update_buttons()

    def check(self, then=None):
        if self.pa.df is None or self.pb.df is None or self._is_busy():
            return
        try:
            st = self.current_settings()
        except E.MergeError as e:
            self._show_error(str(e))
            return

        def done(res):
            self._result, self._result_settings = res, st
            self.render_summary(res)
            self.seg_result.setEnabled(True)
            self.seg_result.setChecked(True)
            self.right_stack.setCurrentIndex(1)
            self.status.setText("ตรวจสอบเสร็จแล้ว")
            if then:
                then()
        self._run(E.merge, (self.pa.df, self.pb.df, st), done, "กำลังจับคู่ข้อมูล…")

    def render_summary(self, res: E.MergeResult):
        s = res.stats
        c = T.P
        pct = (s["matched_a"] / s["rows_a"] * 100) if s["rows_a"] else 0
        color = c["OK"] if pct >= 95 else c["WARN"] if pct >= 50 else c["ERR"]

        def tile(n, label, col):
            return (f"<td width='33%' style='background:{c['CARD']}; padding:6px'>"
                    f"<span style='font-size:15pt; color:{col}'><b>{n:,}</b></span><br>"
                    f"<span style='color:{c['MUTED']}'>{label}</span></td>")
        h = [f"<p style='font-size:13pt; margin:2px 0 6px 0'><b style='color:{color}'>จับคู่ได้ {s['matched_a']:,} "
             f"จาก {s['rows_a']:,} แถว ({pct:.1f}%)</b></p>",
             "<table width='100%' cellspacing='4'><tr>",
             tile(s["unmatched_a"], "แถวของ A ที่ไม่พบใน B", c["ERR"] if s["unmatched_a"] else c["TEXT"]),
             tile(s["unmatched_b"], "แถวของ B ที่ไม่พบใน A", c["WARN"] if s["unmatched_b"] else c["TEXT"]),
             tile(s["result_rows"], f"แถวในผลลัพธ์ ({s['result_cols']} คอลัมน์)", c["ACCENT"]),
             "</tr></table>"]
        filled = {k: v for k, v in s.get("filled", {}).items() if v}
        if filled:
            h.append(f"<p style='margin:6px 0 2px 0'><b style='color:{c['OK']}'>✚ เติมข้อมูลจาก B</b> "
                     + ", ".join(f"{html.escape(k)} {v:,} ช่อง" for k, v in filled.items())
                     + f" <span style='color:{c['MUTED']}'>(ระบายสีเขียวในไฟล์ Excel)</span></p>")
        if res.warnings:
            h.append(f"<p style='margin:8px 0 2px 0'><b style='color:{c['WARN']}'>⚠ ข้อควรระวัง</b></p><ul style='margin:0'>")
            h += [f"<li>{html.escape(w)}</li>" for w in res.warnings]
            h.append("</ul>")
        else:
            h.append(f"<p style='color:{c['OK']}'>✓ ไม่พบ key ซ้ำหรือค่าผิดรูปแบบ</p>")
        if res.examples:
            h.append("<p style='margin:8px 0 2px 0'><b>ตัวอย่างการปรับ key ก่อนจับคู่</b></p><table cellpadding='2'>")
            for col, old, new in res.examples[:8]:
                h.append(f"<tr><td style='color:{c['MUTED']}'>{html.escape(col)}</td><td><span>{html.escape(str(old))}</span></td>"
                         f"<td>→</td><td><span style='color:{c['ACCENT']}'>{html.escape(str(new))}</span></td></tr>")
            h.append("</table>")
        self.summary.setHtml("".join(h))

    def save(self, fmt: str):
        if self._is_busy():
            return
        try:
            st = self.current_settings()
        except E.MergeError as e:
            self._show_error(str(e))
            return
        if self._result is None or self._result_settings != st:
            self.check(then=lambda: self.save(fmt))
            return
        if fmt == "xlsx":
            fmt = self._advise_format(self._result)
            if fmt is None:
                return
        base = os.path.splitext(os.path.basename(self.pa.path or "ผลลัพธ์"))[0]
        start = os.path.join(self.settings.value("last_save_dir", os.path.dirname(self.pa.path or "")),
                             f"{base}_จับคู่.{fmt}")
        filt = "Excel (*.xlsx)" if fmt == "xlsx" else "CSV UTF-8 (*.csv)"
        path, _ = QFileDialog.getSaveFileName(self, "บันทึกผลลัพธ์", start, filt)
        if not path:
            return
        if not path.lower().endswith("." + fmt):
            path += "." + fmt
        self.save_to(path, fmt)

    def _advise_format(self, res: E.MergeResult) -> str | None:
        """ผลลัพธ์ใหญ่: บอกเวลาที่ใช้ และแนะนำ CSV — คืน 'xlsx' | 'csv' | None (ยกเลิก)"""
        too_big = E.excel_too_big(res)
        secs = E.estimate_excel_seconds(res)
        if not too_big and secs < 30:
            return "xlsx"
        if no_dialog():
            return "csv" if too_big else "xlsx"
        n = res.result.height
        csv_note = ("<p style='color:gray'>หมายเหตุ: ถ้าดับเบิลคลิกเปิด CSV ใน Excel ตรง ๆ เลข 0 นำหน้าอาจหาย และเลข 13 หลัก"
                    " อาจแสดงเป็น 1.2E+12 — ให้เปิดผ่าน Excel เมนู <b>ข้อมูล &gt; จากข้อความ/CSV</b> แล้วตั้งคอลัมน์เหล่านั้นเป็น"
                    " <b>ข้อความ</b> (Power Query / Power BI / Python อ่านได้ตามปกติ)</p>")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("ผลลัพธ์มีขนาดใหญ่")
        if too_big:
            box.setText(f"<p>ชีต <b>{html.escape(too_big)}</b> มีเกิน 1,048,575 แถว ซึ่งเป็นขีดจำกัดของ Excel</p>"
                        f"<p><b>แนะนำให้บันทึกเป็น CSV</b> — ได้ข้อมูลครบทุกแถว และเสร็จในไม่กี่วินาที</p>{csv_note}")
            b_csv = box.addButton("บันทึกเป็น CSV", QMessageBox.AcceptRole)
            box.addButton("ยกเลิก", QMessageBox.RejectRole)
            box.setDefaultButton(b_csv)
            box.exec()
            return "csv" if box.clickedButton() is b_csv else None
        mins = secs / 60
        t = f"ประมาณ {mins:.0f} นาที" if mins >= 1.5 else f"ประมาณ {secs:.0f} วินาที"
        box.setText(f"<p>ผลลัพธ์มี <b>{n:,}</b> แถว — บันทึกเป็น Excel จะใช้เวลา<b>{t}</b> "
                    "(Excel ต้องจัดรูปแบบและระบายสีทีละช่อง)</p>"
                    "<p><b>CSV เร็วกว่ามาก</b> (ไม่กี่วินาที) แต่จะไม่มีสี ชีตสรุป และชีต ไม่พบ/key ซ้ำ</p>"
                    f"<p>ระหว่างบันทึก Excel กด <b>ยกเลิก</b> ที่มุมขวาล่างได้ตลอด</p>{csv_note}")
        b_x = box.addButton("บันทึก Excel ต่อ", QMessageBox.AcceptRole)
        b_c = box.addButton("บันทึกเป็น CSV แทน", QMessageBox.ActionRole)
        box.addButton("ยกเลิก", QMessageBox.RejectRole)
        box.setDefaultButton(b_x)
        box.exec()
        if box.clickedButton() is b_x:
            return "xlsx"
        if box.clickedButton() is b_c:
            return "csv"
        return None

    def save_to(self, path: str, fmt: str):
        res, st = self._result, self._result_settings
        if res is None:
            return
        for src in (self.pa.path, self.pb.path):
            if src and os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(path)):
                self._show_error("ห้ามบันทึกทับไฟล์ต้นฉบับ A หรือ B — กรุณาตั้งชื่อไฟล์ใหม่")
                return
        self.settings.setValue("last_save_dir", os.path.dirname(path))
        if fmt == "xlsx":
            rows = E.summary_rows(res, st, self.pa.path or "", self.pb.path or "")
            self._run(E.write_excel, (res, path, rows, self.chk_types.isChecked()),
                      lambda _: self._saved(path), "กำลังบันทึก Excel…", with_progress=True, cancellable=True)
        else:
            self._run(E.write_csv, (res.result, path), lambda _: self._saved(path), "กำลังบันทึก CSV…")

    def _saved(self, path):
        self.status.setText(f"บันทึกแล้ว: {os.path.basename(path)}")
        if no_dialog():
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle("บันทึกเรียบร้อย")
        box.setText(f"บันทึกไฟล์เรียบร้อยแล้ว\n{path}")
        b_open = box.addButton("เปิดไฟล์", QMessageBox.AcceptRole)
        b_dir = box.addButton("เปิดโฟลเดอร์", QMessageBox.ActionRole)
        box.addButton("ปิด", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif box.clickedButton() is b_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

    def help(self):
        HelpDialog(self).exec()

    def about(self):
        QMessageBox.about(self, "เกี่ยวกับ",
                          f"<b>{APP_NAME_TH}</b> ({APP_NAME}) เวอร์ชัน {__version__}<br>"
                          "จับคู่และรวมข้อมูลจากไฟล์ Excel/CSV สองไฟล์ ทำงานออฟไลน์ทั้งหมด<br><br>"
                          f"พัฒนาโดย {CREDIT}<br><br>"
                          "ใช้ Polars (MIT), fastexcel/calamine (MIT), XlsxWriter (BSD) "
                          "และ Qt for Python — PySide6 (LGPL v3)")

    def closeEvent(self, ev):
        if self._main_busy() and not no_dialog():
            if QMessageBox.question(self, "ยังทำงานอยู่", "กำลังประมวลผลอยู่ ต้องการปิดโปรแกรมหรือไม่?\n"
                                    "(โปรแกรมจะปิดเมื่องานที่ค้างอยู่หยุด)") != QMessageBox.Yes:
                ev.ignore()
                return
        # รอให้ thread จบก่อน ไม่งั้น Qt จะปิดโปรแกรมแบบ crash (QThread destroyed while running)
        self.hide()
        for wk in (self._worker, self.pa._worker, self.pb._worker):
            if wk is not None and wk.isRunning():
                wk.wait()
        self.settings.setValue("geometry", self.saveGeometry())
        super().closeEvent(ev)


def create_app(argv=None):
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    mode = QSettings("arthit.f", "OpenThaiMerge").value("theme", "system")
    T.apply(app, mode)
    return app


def run() -> int:
    app = create_app()
    w = MainWindow()
    try:
        app.styleHints().colorSchemeChanged.connect(
            lambda *_: T.mode() == "system" and (T.apply(app, "system"), w.after_theme()))
    except Exception:  # noqa: BLE001
        pass
    w.show()
    for p in sys.argv[1:3]:  # เปิดไฟล์ที่ลากไปวางบนไอคอนโปรแกรม
        if os.path.isfile(p):
            (w.pa if w.pa.path is None else w.pb).open_path(p)
    return app.exec()
