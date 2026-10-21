"""Scan tab: start/cancel a scan on a worker thread with live progress, MB/s and ETA."""
import time

from PyQt6.QtCore import QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                             QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget, QHeaderView)

from core import db
from core.filetypes import PRESETS
from core.scanner import Scanner
from .theme import dot
from .widgets import ElidedLabel, fmt_dur, human_bytes


class ScanWorker(QThread):
    """Runs the Qt-free Scanner. Progress is a plain object (never pyqtSignal(int): byte counts pass 2 GB)."""
    progress = pyqtSignal(object)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, db_path, cfg, root_ids=None, parent=None):
        super().__init__(parent)
        self.scanner = Scanner(db_path, cfg, progress_cb=self.progress.emit)
        self.root_ids = root_ids

    def cancel(self) -> None:
        self.scanner.cancel.set()

    def run(self) -> None:
        try:
            self.done.emit(self.scanner.scan(self.root_ids))
        except Exception as ex:                      # surfaced in the UI, never swallowed
            self.failed.emit(f"{type(ex).__name__}: {ex}")


class ErrorsDialog(QDialog):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scan errors (latest scan)")
        self.resize(960, 480)
        rows = conn.execute("""
            SELECT COALESCE(r.label, r.path) AS root, e.relpath, e.message FROM scan_errors e
            LEFT JOIN roots r ON r.id = e.root_id
            WHERE e.scan_id = (SELECT MAX(scan_id) FROM scan_errors) ORDER BY root, e.relpath""").fetchall()
        t = QTableWidget(len(rows), 3)
        t.setHorizontalHeaderLabels(["Source", "File", "Problem"])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        for i, r in enumerate(rows):
            for j, v in enumerate((r["root"], r["relpath"], r["message"])):
                t.setItem(i, j, QTableWidgetItem(v or ""))
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Files that couldn't be read were skipped; the scan carried on. "
                             "They are retried on the next scan."))
        lay.addWidget(t, 1)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)


class ScanTab(QWidget):
    scanningChanged = pyqtSignal(bool)
    scanFinished = pyqtSignal()

    def __init__(self, conn, db_path, cfg: dict, save_cfg, parent=None):
        super().__init__(parent)
        self.conn, self.db_path, self.cfg, self.save_cfg = conn, db_path, cfg, save_cfg
        self.worker: ScanWorker | None = None
        self._t0 = 0.0
        self._errors = 0

        # ── controls row
        self.btn_start = QPushButton("Start Scan")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self.start)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel)
        self.root_combo = QComboBox()
        self.root_combo.setMinimumWidth(260)
        self.btn_errors = QPushButton("View Errors")
        self.btn_errors.setEnabled(False)
        self.btn_errors.clicked.connect(lambda: ErrorsDialog(self.conn, self).exec())
        top = QHBoxLayout()
        top.addWidget(self.btn_start)
        top.addWidget(self.btn_cancel)
        top.addSpacing(12)
        top.addWidget(QLabel("Scan:"))
        top.addWidget(self.root_combo)
        top.addStretch(1)
        top.addWidget(self.btn_errors)

        # ── left column: what to scan
        self.preset = QComboBox()
        self.preset.addItem("Presets…")
        self.preset.addItems([k for k in PRESETS])
        self.preset.addItem("Other")
        self.preset.activated.connect(self._preset_chosen)
        self.mask = QLineEdit(cfg.get("scan_mask", ""))
        self.mask.setPlaceholderText("e.g.  *.mp4, *.mkv   or leave blank for all files")
        mask_hint = QLabel("Comma-separated wildcards — *.mp4, *.mov — or just mp4, mov. Blank = all files. "
                           "Only matching files are listed and hashed, so you can skip what you'll never burn.")
        mask_hint.setObjectName("dim")
        mask_hint.setWordWrap(True)
        types = QGroupBox("File types")
        tl = QVBoxLayout(types)
        row = QHBoxLayout()
        row.addWidget(QLabel("File mask:"))
        row.addSpacing(8)
        row.addWidget(QLabel("Presets:"))
        row.addWidget(self.preset)
        row.addStretch(1)
        tl.addLayout(row)
        tl.addWidget(self.mask)
        tl.addWidget(mask_hint)

        self.workers = QSpinBox()
        self.workers.setRange(1, 32)
        self.workers.setValue(int(cfg.get("workers", 4)))
        self.workers.setFixedWidth(80)
        hash_hint = QLabel("Spinning hard drives do best with 1–2 workers; SSD / NVMe can use 4–8.")
        hash_hint.setObjectName("dim")
        hash_hint.setWordWrap(True)
        hashing = QGroupBox("Hashing")
        hl = QVBoxLayout(hashing)
        wr = QHBoxLayout()
        wr.addWidget(QLabel("Parallel workers:"))
        wr.addWidget(self.workers)
        wr.addStretch(1)
        hl.addLayout(wr)
        hl.addWidget(hash_hint)

        left = QVBoxLayout()
        left.addWidget(types)
        left.addWidget(hashing)
        left.addStretch(1)

        # ── right column: progress
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)                 # permille: QProgressBar is an int, byte totals aren't
        self.bar.setValue(0)
        self.vals = {k: QLabel("–") for k in ("files", "data", "speed", "eta", "elapsed", "errors")}
        for v in self.vals.values():
            v.setObjectName("value")
        self.current = ElidedLabel("")
        self.current.setObjectName("dim")
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(8)
        for i, (key, name) in enumerate([("files", "Files"), ("data", "Data to hash"), ("speed", "Speed"),
                                         ("eta", "Time left"), ("elapsed", "Elapsed"), ("errors", "Errors")]):
            lab = QLabel(name)
            lab.setObjectName("dim")
            grid.addWidget(lab, i, 0)
            grid.addWidget(self.vals[key], i, 1)
        grid.setColumnStretch(1, 1)
        cur_lab = QLabel("Current file")
        cur_lab.setObjectName("dim")
        prog = QGroupBox("Progress")
        pl = QVBoxLayout(prog)
        pl.addWidget(self.status)
        pl.addWidget(self.bar)
        pl.addSpacing(6)
        pl.addLayout(grid)
        pl.addSpacing(6)
        pl.addWidget(cur_lab)
        pl.addWidget(self.current)
        pl.addStretch(1)

        cols = QHBoxLayout()
        cols.setSpacing(14)
        cols.addLayout(left, 1)
        cols.addWidget(prog, 1)

        self.last = QLabel()
        self.last.setTextFormat(Qt.TextFormat.RichText)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)
        lay.addLayout(top)
        lay.addLayout(cols, 1)
        lay.addWidget(self.last)

        self.tick = QTimer(self)
        self.tick.setInterval(500)
        self.tick.timeout.connect(self._tick)
        self.reload_roots()
        self._show_last_scan()

    # ── helpers ───────────────────────────────────────────────────────────────

    def is_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def reload_roots(self) -> None:
        keep = self.root_combo.currentData()
        self.root_combo.clear()
        self.root_combo.addItem("All enabled sources", None)
        for r in db.list_roots(self.conn):
            self.root_combo.addItem(f"{r['label'] or r['path']}   ({r['path']})", r["id"])
        i = self.root_combo.findData(keep)
        self.root_combo.setCurrentIndex(max(i, 0))

    def _preset_chosen(self, idx: int) -> None:
        name = self.preset.itemText(idx)
        if idx > 0:
            self.mask.setText("" if name == "All Files" else ("Other" if name == "Other" else PRESETS[name]))
        self.preset.setCurrentIndex(0)

    def _show_last_scan(self) -> None:
        row = self.conn.execute("""SELECT * FROM scans WHERE finished IS NOT NULL ORDER BY id DESC LIMIT 1""").fetchone()
        if row is None:
            self.status.setText(dot("fg_dim", "Idle — add a source folder, then press Start Scan"))
            self.last.setText("")
            return
        self.status.setText(dot("fg_dim", "Idle"))
        self.last.setText(dot("ok" if not row["errors"] else "warn",
                              f"Last scan {row['finished'].replace('T', ' ')}: {row['files_seen']:,} files listed, "
                              f"{row['files_hashed']:,} hashed ({human_bytes(row['bytes_hashed'])}), "
                              f"{row['errors']:,} error(s)"))
        self._set_errors(row["errors"])

    def _set_errors(self, n: int) -> None:
        self._errors = n
        self.vals["errors"].setText(f"{n:,}")
        self.btn_errors.setText(f"View Errors ({n:,})" if n else "View Errors")
        self.btn_errors.setEnabled(n > 0)

    def _set_running(self, running: bool) -> None:
        self.btn_start.setEnabled(not running)
        self.btn_cancel.setEnabled(running)
        for w in (self.root_combo, self.mask, self.preset, self.workers):
            w.setEnabled(not running)
        self.scanningChanged.emit(running)
        self.tick.start() if running else self.tick.stop()

    # ── run ───────────────────────────────────────────────────────────────────

    def start(self) -> None:
        if self.is_running():
            return
        if not any(r["enabled"] for r in db.list_roots(self.conn)):
            self.status.setText(dot("warn", "Nothing to scan — add (and enable) a source folder on the Sources tab"))
            return
        self.cfg["scan_mask"] = self.mask.text().strip()
        self.cfg["workers"] = self.workers.value()
        self.save_cfg()
        run_cfg = dict(self.cfg)
        run_cfg["scan_include"] = [self.cfg["scan_mask"]] if self.cfg["scan_mask"] else []
        rid = self.root_combo.currentData()
        self.worker = ScanWorker(self.db_path, run_cfg, {rid} if rid is not None else None, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self._t0 = time.monotonic()
        self._tick()
        self.bar.setRange(0, 0)                    # busy indicator while listing
        self.last.setText("")
        self._set_errors(0)
        self.status.setText(dot("accent", "Starting…"))
        self._set_running(True)
        self.worker.start()

    def cancel(self) -> None:
        if self.is_running():
            self.btn_cancel.setEnabled(False)
            self.status.setText(dot("warn", "Cancelling — finishing the current files…"))
            self.worker.cancel()

    def shutdown(self) -> None:
        """Called when the window closes mid-scan."""
        if self.is_running():
            self.worker.cancel()
            self.worker.wait(15000)

    def _progress(self, p) -> None:
        if p.phase == "listing":
            self.status.setText(dot("accent", f"Listing files in {p.root} …  {p.files_total:,} found"))
        elif p.phase == "hashing":
            self.status.setText(dot("accent", f"Hashing {p.root}"))
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 1000)
            self.bar.setValue(int(1000 * p.bytes_done / p.bytes_total) if p.bytes_total else 1000)
        listing = p.phase == "listing"
        self.vals["files"].setText(f"{p.files_total:,} found" if listing else f"{p.files_done:,} / {p.files_total:,}")
        self.vals["data"].setText("–" if listing else
                                  f"{human_bytes(p.bytes_done)} / {human_bytes(p.bytes_total)}" if p.bytes_total
                                  else "nothing new to hash")
        self.vals["speed"].setText(f"{p.mbps:,.0f} MB/s" if p.phase == "hashing" else "–")
        self.vals["eta"].setText(fmt_dur(p.eta_s) if p.phase == "hashing" and p.bytes_done else "–")
        self.vals["errors"].setText(f"{p.errors:,}")
        self.current.setText(p.current)

    def _tick(self) -> None:
        self.vals["elapsed"].setText(fmt_dur(time.monotonic() - self._t0))

    def _done(self, res) -> None:
        self._tick()
        self.bar.setRange(0, 1000)
        self.current.setText("")
        self.vals["eta"].setText("–")
        self._set_running(False)
        if res.cancelled:
            self.status.setText(dot("warn", "Cancelled — progress is saved; the next scan resumes where this one stopped"))
        elif res.offline_roots:
            self.status.setText(dot("danger", "Offline (not found): " + ", ".join(res.offline_roots)))
        elif res.errors:
            self.status.setText(dot("warn", f"Scan complete with {res.errors:,} unreadable file(s)"))
        else:
            self.bar.setValue(1000)
            self.status.setText(dot("ok", "Scan complete"))
        self._show_last_done(res)
        self._set_errors(res.errors)
        self.worker = None
        self.scanFinished.emit()

    def _show_last_done(self, res) -> None:
        self.last.setText(dot("ok" if not res.errors and not res.cancelled else "warn",
                              f"{res.files_seen:,} files listed, {res.files_hashed:,} hashed "
                              f"({human_bytes(res.bytes_hashed)}), {res.errors:,} error(s)"))

    def _failed(self, msg: str) -> None:
        self.bar.setRange(0, 1000)
        self._set_running(False)
        self.status.setText(dot("danger", f"Scan failed — {msg}"))
        self.worker = None
