"""Scan tab: start/cancel a scan on a worker thread with live progress, MB/s and ETA."""
import sqlite3
import time

from PyQt6.QtCore import QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                             QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget, QHeaderView)

from core import db, planner
from core.scanner import Scanner
from .tables import ListModel, MaskPicker, make_table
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
        self.mask = MaskPicker(cfg.get("scan_mask", ""),
                               "Comma-separated wildcards — *.mp4, *.mov — or just mp4, mov. Blank = all files. "
                               "Only matching files are listed and hashed, so you can skip what you'll never burn.",
                               cfg.get("presets"))
        types = QGroupBox("File types")
        QVBoxLayout(types).addWidget(self.mask)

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

        # results: what a plan would burn right now (dedupe + skip files already on discs)
        self.last = QLabel()                                   # last-scan line, moved here from the window bottom
        self.last.setTextFormat(Qt.TextFormat.RichText)
        self.last.setWordWrap(True)
        self.res = {k: QLabel("–") for k in ("scanned", "dupes", "archived", "eligible", "discs")}
        for k, v in self.res.items():
            v.setObjectName("value")
            v.setWordWrap(True)
        self.res["eligible"].setStyleSheet("font-size: 12pt;")
        rgrid = QGridLayout()
        rgrid.setHorizontalSpacing(18)
        rgrid.setVerticalSpacing(7)
        for i, (key, name) in enumerate([("scanned", "Files scanned"), ("dupes", "Duplicate copies"),
                                         ("archived", "Already on discs"), ("eligible", "Eligible to burn"),
                                         ("discs", "Would fill about")]):
            lab = QLabel(name)
            lab.setObjectName("dim")
            rgrid.addWidget(lab, i, 0, Qt.AlignmentFlag.AlignTop)
            rgrid.addWidget(self.res[key], i, 1)
        rgrid.setColumnStretch(1, 1)
        self.type_model = ListModel(["File type", "Files", "Data"], {1: lambda v: f"{v:,}", 2: human_bytes}, right=(1, 2))
        self.type_view, _ = make_table(self.type_model, stretch_col=0, widths={1: 90, 2: 110})
        self.type_view.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.type_view.setMinimumHeight(150)
        self.res_note = QLabel()
        self.res_note.setObjectName("dim")
        self.res_note.setWordWrap(True)
        results = QGroupBox("Results — what would be burned")
        rl = QVBoxLayout(results)
        rl.addWidget(self.last)
        rl.addSpacing(4)
        rl.addLayout(rgrid)
        rl.addSpacing(6)
        rl.addWidget(self.type_view, 1)
        rl.addWidget(self.res_note)

        left = QVBoxLayout()
        left.addWidget(types)
        left.addWidget(hashing)
        left.addWidget(results, 1)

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

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)
        lay.addLayout(top)
        lay.addLayout(cols, 1)

        self.tick = QTimer(self)
        self.tick.setInterval(500)
        self.tick.timeout.connect(self._tick)
        self.reload_roots()
        self._show_last_scan()
        QTimer.singleShot(0, self.refresh_results)             # after the window is up: big libraries take a moment

    # ── helpers ───────────────────────────────────────────────────────────────

    def is_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def reload_from_cfg(self) -> None:
        """After the Settings dialog: new worker default and preset list."""
        self.workers.setValue(int(self.cfg.get("workers", 4)))
        self.mask.set_presets(self.cfg.get("presets"))
        self.refresh_results()

    def refresh_results(self) -> None:
        """Fill the Results section: what a plan would burn right now. Called after a scan, when discs change
        (staged/burned files drop out) and when sources are enabled/disabled."""
        try:
            e = planner.eligible_summary(self.conn, self.cfg.get("presets"), self.cfg.get("exclude_burned", True),
                                         self.cfg.get("reserve_staged", True), float(self.cfg.get("margin_pct", 2.0)))
            pending = sum(s[1] for s in db.root_stats(self.conn).values())
        except sqlite3.ProgrammingError:          # window already closed its database (deferred call fired late)
            return
        self.type_model.set_rows(e.by_type)
        if not e.scanned_files:
            for v in self.res.values():
                v.setText("–")
            self.res_note.setText("Nothing scanned yet." if not pending else
                                  f"{pending:,} file(s) are listed but not hashed yet — finish the scan to see results.")
            return
        def files(n):
            return f"{n:,} file" + ("" if n == 1 else "s")

        self.res["scanned"].setText(f"{files(e.scanned_files)}  ·  {human_bytes(e.scanned_bytes)}")
        self.res["dupes"].setText(f"{e.duplicate_files:,} extra cop{'y' if e.duplicate_files == 1 else 'ies'}  ·  "
                                  f"{human_bytes(e.duplicate_bytes)} left off the discs")
        self.res["archived"].setText(f"{files(e.archived_files)}  ·  {human_bytes(e.archived_bytes)}" if e.archived_files
                                     else "none")
        self.res["eligible"].setText(f"{files(e.eligible_files)}  ·  {human_bytes(e.eligible_bytes)}")
        self.res["discs"].setText("   ·   ".join(
            f"{n:,} × {name}" + (f" ({pct:.0f}% full)" if n == 1 else "")
            for name, (n, pct) in e.discs.items()) or "nothing left to burn")
        self.res_note.setText(
            "Eligible = unique files (one copy of each), minus anything already on a burned or staged disc. "
            "Disc counts are size estimates; Build Plan on the Burn Set tab gives the exact split."
            + (f"  {pending:,} file(s) still waiting to be hashed are not counted." if pending else ""))

    def set_locked(self, locked: bool) -> None:
        """Another job (an export) owns the files: don't let a scan start."""
        self._locked = locked
        self.btn_start.setEnabled(not locked and not self.is_running())

    def reload_roots(self) -> None:
        keep = self.root_combo.currentData()
        self.root_combo.clear()
        self.root_combo.addItem("All enabled sources", None)
        for r in db.list_roots(self.conn):
            self.root_combo.addItem(f"{r['label'] or r['path']}   ({r['path']})", r["id"])
        i = self.root_combo.findData(keep)
        self.root_combo.setCurrentIndex(max(i, 0))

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
        self.btn_start.setEnabled(not running and not getattr(self, "_locked", False))
        self.btn_cancel.setEnabled(running)
        for w in (self.root_combo, self.mask, self.workers):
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
        self.cfg["scan_mask"] = self.mask.text()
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
        self.refresh_results()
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
