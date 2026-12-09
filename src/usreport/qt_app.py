"""Native Qt (PySide6) version of the review UI, for comparing look and feel with the browser UI.

Same pipeline, same rules: everything runs in this process on this machine (no web server, no sockets),
the reviewer sees and may edit every value, and nothing is typed into Epic until they click Transcribe.
Extraction, approval metrics, failure capture and typing reuse the functions behind the web UI
(`server._result`, `server.transcribe`, ...), so behaviour cannot drift between the two front ends.
Logs hold slot letters, counts and timings only.
"""
import io
import secrets
import sys
import threading

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QDoubleValidator, QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
                               QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import capture, logs, server
from .synth import make_sample

log = logs.log.getChild("qt")

# Same palette as static/app.css. Light/dark follows the OS color scheme.
LIGHT = dict(bg="#f6f7f9", card="#ffffff", ink="#1c2230", dim="#667085", line="#d9dde5", acc="#2457d6",
             err="#c62828", warn="#b26a00", ok="#1b7f3b", errbg="#fdecea", warnbg="#fff4e0")
DARK = dict(bg="#12151c", card="#1b202b", ink="#e8ebf2", dim="#98a2b3", line="#303747", acc="#6b95ff",
            err="#ff8a80", warn="#ffb74d", ok="#6fdc8c", errbg="#3a1f1f", warnbg="#3a2d12")


def palette(app):
    return DARK if app.styleHints().colorScheme() == Qt.ColorScheme.Dark else LIGHT


def stylesheet(c):
    return f"""
    QMainWindow, QWidget#root {{ background:{c['bg']}; }}
    QWidget {{ color:{c['ink']}; font-size:14px; }}
    QFrame#card {{ background:{c['card']}; border:1px solid {c['line']}; border-radius:10px; }}
    QFrame#header {{ background:{c['card']}; border-bottom:1px solid {c['line']}; }}
    QLabel {{ background:transparent; }}
    QLabel#h1 {{ font-size:18px; font-weight:600; }}
    QLabel#h2 {{ font-size:15px; font-weight:600; }}
    QLabel#dim, QLabel#msg {{ color:{c['dim']}; font-size:12px; }}
    QLabel#sub {{ color:{c['dim']}; font-size:13px; }}
    QPushButton, QComboBox {{ padding:7px 12px; border:1px solid {c['line']}; border-radius:8px; background:{c['card']}; }}
    QPushButton:disabled {{ color:{c['dim']}; }}
    QPushButton#primary {{ background:{c['acc']}; border-color:{c['acc']}; color:#fff; }}
    QPushButton#primary:disabled {{ background:{c['acc']}; opacity:.5; color:#dfe6fb; }}
    QPushButton#big {{ font-size:18px; padding:14px 22px; }}
    QTableWidget {{ background:{c['card']}; border:none; gridline-color:{c['line']}; }}
    QHeaderView::section {{ background:{c['card']}; color:{c['dim']}; border:none; border-bottom:1px solid {c['line']}; padding:4px 6px; }}
    QLineEdit {{ padding:3px 6px; border:1px solid {c['line']}; border-radius:6px; background:{c['bg']}; }}
    QLineEdit[level="ok"] {{ border-color:{c['ok']}; }}
    QLineEdit[level="warn"] {{ border-color:{c['warn']}; background:{c['warnbg']}; }}
    QLineEdit[level="error"] {{ border-color:{c['err']}; background:{c['errbg']}; }}
    QScrollArea {{ border:none; background:transparent; }}
    QStatusBar {{ color:{c['dim']}; }}
    """


class Worker(QThread):
    """Runs one blocking job (capture + OCR) off the UI thread."""
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # shown to the reviewer; the log gets the type only
            log.error("job failed: %s", type(e).__name__)
            self.failed.emit(str(e) or type(e).__name__)


def fmt(v):
    return "" if v is None else f"{v:g}"


class Window(QMainWindow):
    def __init__(self, colors):
        super().__init__()
        self.c = colors
        self.cur = None
        self.inputs = {}  # slot key -> QLineEdit
        self.rows = {}  # slot key -> (letter, level)
        self.worker = None
        self.setWindowTitle("US Report Assistant")
        self.resize(1280, 820)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._header())
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._capture_card())
        split.addWidget(self._review_card())
        split.setSizes([620, 600])
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(16, 16, 16, 16)
        wl.addWidget(split)
        outer.addWidget(wrap, 1)
        self.statusBar().showMessage("Ready")
        self.poll = QTimer(self)
        self.poll.setInterval(400)
        self.poll.timeout.connect(self._poll_transcribe)
        self.flagged = []
        self.monitors = []
        try:
            self.monitors = capture.monitors()
        except Exception as e:
            log.warning("screen capture unavailable: %s", e)
        if len(self.monitors) > 1:
            for m in self.monitors:
                self.mon.addItem(f"Monitor {m[0]} ({m[1]}×{m[2]})", m[0])
            self.mon.setVisible(True)

    # ---- layout ----
    def _header(self):
        h = QFrame(objectName="header")
        l = QHBoxLayout(h)
        l.setContentsMargins(16, 12, 16, 12)
        l.addWidget(QLabel("US Report Assistant", objectName="h1"))
        l.addWidget(QLabel("Local only · you review and approve every value · nothing leaves this machine", objectName="sub"))
        l.addStretch(1)
        l.addWidget(QLabel(f"build {server.BUILD} · Qt", objectName="sub"))
        return h

    def _card(self, title):
        f = QFrame(objectName="card")
        v = QVBoxLayout(f)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)
        v.addWidget(QLabel(title, objectName="h2"))
        return f, v

    def _capture_card(self):
        f, v = self._card("1. Capture")
        bar = QHBoxLayout()
        self.snap_btn = QPushButton("Capture screen", objectName="primary")
        self.snap_btn.setObjectName("big")  # sized like the web button; colored via the primary id below
        self.snap_btn.setStyleSheet(f"background:{self.c['acc']};border-color:{self.c['acc']};color:#fff;font-size:18px;padding:14px 22px;")
        self.snap_btn.clicked.connect(self.snap)
        bar.addWidget(self.snap_btn)
        self.mon = QComboBox()
        self.mon.setVisible(False)
        bar.addWidget(self.mon)
        bar.addStretch(1)
        v.addLayout(bar)
        v.addWidget(QLabel("Click, then bring the GE measurement page to the front. The screen is captured after 3 seconds.", objectName="msg"))
        bar2 = QHBoxLayout()
        b = QPushButton("Open image file…")
        b.clicked.connect(self.open_file)
        bar2.addWidget(b)
        if server.DEV_UI:
            b2 = QPushButton("Synthetic sample")
            b2.setToolTip("Demo/test: a generated GE-style page")
            b2.clicked.connect(self.synthetic)
            bar2.addWidget(b2)
        bar2.addStretch(1)
        v.addLayout(bar2)
        self.img = QLabel("No image yet.", alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.img.setObjectName("dim")
        self.img.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.img)
        v.addWidget(scroll, 1)
        self.pix = None
        return f

    def _review_card(self):
        f, v = self._card("2. Review")
        self.summary = QLabel("Nothing captured yet.", objectName="msg")
        self.summary.setWordWrap(True)
        v.addWidget(self.summary)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "Epic field", "Value", "Check"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hd = self.table.horizontalHeader()
        hd.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hd.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hd.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(2, 110)
        hd.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(True)
        v.addWidget(self.table, 1)
        bar = QHBoxLayout()
        self.ok = QPushButton("3. Transcribe to Epic")
        self.ok.setStyleSheet(f"background:{self.c['acc']};border-color:{self.c['acc']};color:#fff;font-size:18px;padding:14px 22px;")
        self.ok.setEnabled(False)
        self.ok.clicked.connect(self.transcribe)
        bar.addWidget(self.ok)
        self.stop = QPushButton("Stop")
        self.stop.setVisible(False)
        self.stop.clicked.connect(lambda: server.transcribe_abort())
        bar.addWidget(self.stop)
        bar.addStretch(1)
        v.addLayout(bar)
        self.tstat = QLabel("", objectName="msg")
        self.tstat.setWordWrap(True)
        v.addWidget(self.tstat)
        v.addWidget(QLabel("After you click, click the first field in the Epic template. The values are typed in; you review them in Epic before signing.", objectName="msg"))
        return f

    # ---- acquiring an image ----
    def _run(self, fn, msg):
        if self.worker and self.worker.isRunning():
            return
        self.statusBar().showMessage(msg)
        for b in (self.snap_btn,):
            b.setEnabled(False)
        self.worker = Worker(fn)
        self.worker.done.connect(self._got)
        self.worker.failed.connect(self._err)
        self.worker.start()

    def _err(self, msg):
        self.snap_btn.setEnabled(True)
        self.statusBar().showMessage("Ready")
        QMessageBox.warning(self, "US Report Assistant", msg)

    def _extract(self, img):
        return server._result(server._remember(img), img)

    def snap(self):
        mon = self.mon.currentData() or 1
        self.showMinimized() if self.isActiveWindow() else None  # get out of the way of the GE page

        def job():
            return self._extract(capture.grab(mon, 3.0))
        self._run(job, "Switch to the GE page… capturing in 3 s")

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a screenshot", "", "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if not path:
            return
        from PIL import Image

        def job():
            img = Image.open(path)
            img.load()
            return self._extract(img)
        self._run(job, "Reading image…")

    def synthetic(self):
        def job():
            img, truth = make_sample(secrets.randbelow(10**6), "mm", False, 1.0)
            return server._result(server._remember(img), img, truth)
        self._run(job, "Generating and reading a synthetic page…")

    def _got(self, r):
        self.snap_btn.setEnabled(True)
        self.statusBar().showMessage("Ready")
        if self.isMinimized():
            self.showNormal()
        self.activateWindow()
        self.render(r)

    # ---- review grid ----
    def render(self, r):
        self.cur = r
        self.inputs.clear()
        self.rows.clear()
        self.table.setRowCount(len(r["slots"]))
        for i, s in enumerate(r["slots"]):
            iss = r["issues"].get(s["letter"], [])
            lc = s["letter"] in r["low_conf"]
            ver = (r.get("verified") or {}).get(s["letter"])
            lvl = "error" if any(x["level"] == "error" for x in iss) else ("warn" if iss or lc else ("ok" if ver else ""))
            msgs = ([f"✓ {ver}"] if ver else []) + [x["msg"] for x in iss] + (["low OCR confidence"] if lc else [])
            if r.get("match") and r["match"].get(s["key"]) is False:
                msgs.append("(synthetic truth differs)")
            letter = QTableWidgetItem(s["letter"])
            letter.setForeground(QColor(self.c["dim"]))
            f = QFont(); f.setBold(True); letter.setFont(f)
            self.table.setItem(i, 0, letter)
            self.table.setItem(i, 1, QTableWidgetItem(s["label"]))
            e = QLineEdit(fmt(r["values"].get(s["key"])))
            e.setValidator(QDoubleValidator(-1e6, 1e6, 3, e))
            e.setProperty("level", lvl)
            e.setFixedWidth(90)
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(4, 2, 4, 2)
            hl.addWidget(e)
            hl.addStretch(1)
            self.table.setCellWidget(i, 2, holder)
            m = QTableWidgetItem("; ".join(msgs))
            m.setForeground(QColor(self.c[{"error": "err", "warn": "warn", "ok": "ok"}.get(lvl, "dim")]))
            self.table.setItem(i, 3, m)
            if lvl in ("error", "warn"):
                bg = QColor(self.c["errbg" if lvl == "error" else "warnbg"])
                for col in (0, 1, 3):
                    self.table.item(i, col).setBackground(bg)
            self.inputs[s["key"]] = e
            self.rows[s["key"]] = (s["letter"], lvl)
        self.table.resizeRowsToContents()
        # image
        data = server.IMAGES.get(r["id"])
        if data:
            self.pix = QPixmap()
            self.pix.loadFromData(data)
            self._fit_image()
        n = len(r["issues"]) + len([l for l in r["low_conf"] if l not in r["issues"]])
        nv = len(r.get("verified") or {})
        cc = r.get("crosscheck") or {"status": "off"}
        no_check = "" if cc["status"] == "ok" else " The second-engine cross-check did NOT run, so check every value against the image."
        self.summary.setText((f"{nv} field(s) ✓ confirmed by formula. " if nv else "") +
                             (f"{n} field(s) need your attention (highlighted)." if n else
                              "Both OCR engines agree on every field. Still check against the image." if cc["status"] == "ok" else "No field was flagged.") + no_check)
        self.ok.setEnabled(True)
        self.tstat.setText("")

    def _fit_image(self):
        if self.pix and not self.pix.isNull():
            w = max(self.img.parentWidget().width() - 4, 200)
            self.img.setPixmap(self.pix.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation))
            self.img.setMinimumHeight(self.img.pixmap().height())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_image()

    # ---- approve + type ----
    def transcribe(self):
        values, self.flagged = {}, []
        for k, e in self.inputs.items():
            t = e.text().strip()
            values[k] = float(t) if t else None
            letter, lvl = self.rows[k]
            was = self.cur["values"].get(k)
            if lvl in ("error", "warn") and fmt(was) == t:  # flagged and left unedited by the reviewer
                self.flagged.append(letter)
        body = dict(values=values, original=self.cur["values"], id=self.cur["id"], source="qt", flagged=self.flagged, countdown=5)
        try:
            server.transcribe(body)
        except server.HTTPException as e:
            QMessageBox.warning(self, "US Report Assistant", str(e.detail))
            return
        self.ok.setEnabled(False)
        self.stop.setVisible(True)
        self.poll.start()

    def _poll_transcribe(self):
        j = dict(server.JOB)
        self.tstat.setText(j.get("message", ""))
        if j.get("status") != "running":
            self.poll.stop()
            if j["status"] == "done" and self.flagged:
                self.tstat.setText(j["message"] + f" Fields {', '.join(self.flagged)} were flagged and not edited: check them in Epic.")
            self.ok.setEnabled(True)
            self.stop.setVisible(False)


def main():
    server._startup()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    c = palette(app)
    app.setStyleSheet(stylesheet(c))
    w = Window(c)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
