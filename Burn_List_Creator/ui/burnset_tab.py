"""Burn Set tab: pick file types + media, build the plan, export (stage) discs on a worker thread."""
import os
import threading

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSplitter, QTabWidget,
                             QVBoxLayout, QWidget)

from core import db, exporter, media, planner
from .tables import ListModel, MaskPicker, make_table, selected_ids
from .theme import dot
from .widgets import fmt_dur, human_bytes

DISC_HEADERS = ["Disc", "Files", "Data", "% full", "Status"]
FILE_HEADERS = ["Name on disc", "Size", "Source file"]


class ExportWorker(QThread):
    """Stages one or more planned discs. Own DB connection (SQLite connections are thread-bound)."""
    progress = pyqtSignal(object)
    done = pyqtSignal(object)            # list of (disc_id, ExportResult | None, error text | None)

    def __init__(self, db_path, disc_ids, out_dir, parent=None):
        super().__init__(parent)
        self.db_path, self.disc_ids, self.out_dir = db_path, list(disc_ids), out_dir
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        results, conn = [], db.connect(self.db_path)
        try:
            for did in self.disc_ids:
                if self.cancel_event.is_set():
                    break
                try:
                    results.append((did, exporter.export_disc(conn, did, self.out_dir, self.cancel_event,
                                                              self.progress.emit), None))
                except exporter.ExportError as ex:
                    results.append((did, None, str(ex)))
                except OSError as ex:
                    results.append((did, None, f"{type(ex).__name__}: {ex}"))
        finally:
            conn.close()
            self.done.emit(results)


class BurnSetTab(QWidget):
    discsChanged = pyqtSignal()
    exportingChanged = pyqtSignal(bool)

    def __init__(self, conn, db_path, cfg: dict, save_cfg, parent=None):
        super().__init__(parent)
        self.conn, self.db_path, self.cfg, self.save_cfg = conn, db_path, cfg, save_cfg
        self.plan = None
        self.ids: list = []
        self.worker: ExportWorker | None = None
        self._scanning = False

        # ── left column: what goes on the discs
        self.mask = MaskPicker(cfg.get("burn_mask", ""),
                               "Only matching files go into this plan. Make one set per type: plan Videos, "
                               "export it, then plan Images, then Documents. Blank = everything.",
                               cfg.get("presets"))
        types = QGroupBox("File types")
        QVBoxLayout(types).addWidget(self.mask)

        self.media = QComboBox()
        for k, v in media.PRESETS.items():
            self.media.addItem(f"{k}   ({v / 1e9:.1f} GB)", k)
        self.media.addItem("Custom size…", media.CUSTOM)
        self.media.setCurrentIndex(max(self.media.findData(cfg.get("media", "BD-25")), 0))
        self.custom = QDoubleSpinBox()
        self.custom.setRange(0.1, 2000)
        self.custom.setDecimals(2)
        self.custom.setSuffix(" GB")
        self.custom.setValue(float(cfg.get("custom_gb", 25.0)))
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 20)
        self.margin.setSingleStep(0.5)
        self.margin.setSuffix(" %")
        self.margin.setValue(float(cfg.get("margin_pct", 2.0)))
        self.chk_burned = QCheckBox("Skip files already on a burned disc")
        self.chk_burned.setChecked(bool(cfg.get("exclude_burned", True)))
        self.chk_staged = QCheckBox("Skip files already staged for a disc")
        self.chk_staged.setChecked(bool(cfg.get("reserve_staged", True)))
        self.media.currentIndexChanged.connect(self._media_changed)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("Disc:"))
        mrow.addWidget(self.media)
        mrow.addWidget(self.custom)
        mrow.addSpacing(14)
        mrow.addWidget(QLabel("Safety margin:"))
        mrow.addWidget(self.margin)
        mrow.addStretch(1)
        disc = QGroupBox("Disc size")
        dl = QVBoxLayout(disc)
        dl.addLayout(mrow)
        dl.addWidget(self.chk_burned)
        dl.addWidget(self.chk_staged)

        left = QVBoxLayout()
        left.addWidget(types)
        left.addWidget(disc)

        # ── right column: where it goes + actions
        self.out = QLineEdit(cfg.get("output_dir", ""))
        self.out.setPlaceholderText("Folder where each disc's staging folder + lists are written")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        orow = QHBoxLayout()
        orow.addWidget(self.out, 1)
        orow.addWidget(browse)
        self.btn_build = QPushButton("Build Plan")
        self.btn_build.setObjectName("primary")
        self.btn_build.clicked.connect(self.build)
        self.btn_export = QPushButton("Export Selected Disc")
        self.btn_export.clicked.connect(lambda: self.export(selected_only=True))
        self.btn_export_all = QPushButton("Export All Discs")
        self.btn_export_all.clicked.connect(lambda: self.export(selected_only=False))
        self.btn_cancel = QPushButton("Cancel Export")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_export)
        brow = QHBoxLayout()
        for b in (self.btn_build, self.btn_export, self.btn_export_all, self.btn_cancel):
            brow.addWidget(b)
        brow.addStretch(1)
        note = QLabel("Export copies each disc's files (flat, no folders) into its own staging folder and writes "
                      "MANIFEST.csv, a file list, and a skipped-duplicates list. Burn the folder with Windows or "
                      "ImgBurn, then mark it burned on the Discs tab so the next plan skips those files.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        outbox = QGroupBox("Output")
        ol = QVBoxLayout(outbox)
        ol.addWidget(QLabel("Output folder:"))
        ol.addLayout(orow)
        ol.addLayout(brow)
        ol.addWidget(note)

        top = QHBoxLayout()
        top.setSpacing(14)
        lw, rw = QWidget(), QWidget()
        lw.setLayout(left)
        rw.setLayout(QVBoxLayout())
        rw.layout().addWidget(outbox)
        rw.layout().addStretch(1)
        for w in (lw, rw):
            w.layout().setContentsMargins(0, 0, 0, 0)
        top.addWidget(lw, 1)
        top.addWidget(rw, 1)

        # ── results
        self.disc_model = ListModel(DISC_HEADERS, {2: human_bytes, 3: lambda v: f"{v:.1f} %"}, right=(1, 2, 3))
        self.disc_view, _ = make_table(self.disc_model, stretch_col=0, widths={1: 70, 2: 100, 3: 70, 4: 90})
        self.disc_view.selectionModel().selectionChanged.connect(self._show_disc_files)
        self.file_model = ListModel(FILE_HEADERS, {1: human_bytes}, right=(1,))
        self.file_view, _ = make_table(self.file_model, stretch_col=2, widths={0: 300, 1: 100})
        self.big_model = ListModel(["File", "Size", "Source"], {1: human_bytes}, right=(1,))
        self.big_view, _ = make_table(self.big_model, stretch_col=2, widths={0: 300, 1: 100})
        self.inner = QTabWidget()
        self.inner.addTab(self.file_view, "Files on selected disc")
        self.inner.addTab(self.big_view, "Too large for one disc")
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.disc_view)
        split.addWidget(self.inner)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)

        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        self.bar_label = QLabel("")
        self.bar_label.setObjectName("dim")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addLayout(top)
        lay.addWidget(self.summary)
        lay.addWidget(split, 1)
        lay.addWidget(self.bar)
        lay.addWidget(self.bar_label)
        self._media_changed()
        self.summary.setText(dot("fg_dim", "Pick the file types and disc size, then press Build Plan"))
        self._update_buttons()

    # ── helpers ───────────────────────────────────────────────────────────────

    def reload_from_cfg(self) -> None:
        """After the Settings dialog: new default disc size / margin / output folder / preset list."""
        self.media.setCurrentIndex(max(self.media.findData(self.cfg.get("media", "BD-25")), 0))
        self.custom.setValue(float(self.cfg.get("custom_gb", 25.0)))
        self.margin.setValue(float(self.cfg.get("margin_pct", 2.0)))
        self.chk_burned.setChecked(bool(self.cfg.get("exclude_burned", True)))
        self.chk_staged.setChecked(bool(self.cfg.get("reserve_staged", True)))
        self.out.setText(self.cfg.get("output_dir", ""))
        self.mask.set_presets(self.cfg.get("presets"))

    def _media_changed(self) -> None:
        self.custom.setEnabled(self.media.currentData() == media.CUSTOM)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Choose the output folder", self.out.text())
        if d:
            self.out.setText(os.path.normpath(d))

    def is_exporting(self) -> bool:
        """True from the moment an export is requested until its results are handled (cleared in _export_done)."""
        return self.worker is not None

    def set_busy(self, scanning: bool) -> None:
        self._scanning = scanning
        self._update_buttons()

    def _update_buttons(self) -> None:
        idle = not self.is_exporting() and not self._scanning
        has = bool(self.ids)
        self.btn_build.setEnabled(idle)
        self.btn_export.setEnabled(idle and has)
        self.btn_export_all.setEnabled(idle and has)
        self.btn_cancel.setEnabled(self.is_exporting())
        for w in (self.mask, self.media, self.custom, self.margin, self.chk_burned, self.chk_staged, self.out):
            w.setEnabled(idle)

    def _save_options(self) -> None:
        self.cfg.update(burn_mask=self.mask.text(), media=self.media.currentData(), custom_gb=self.custom.value(),
                        margin_pct=self.margin.value(), exclude_burned=self.chk_burned.isChecked(),
                        reserve_staged=self.chk_staged.isChecked(), output_dir=self.out.text().strip())
        self.save_cfg()

    # ── build ─────────────────────────────────────────────────────────────────

    def build(self) -> None:
        self._save_options()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.plan = planner.build_plan(
                self.conn, self.media.currentData(), self.margin.value(), int(self.custom.value() * 1e9),
                self.chk_burned.isChecked(), self.chk_staged.isChecked(), self.mask.selection() or None,
                self.cfg.get("presets"))
            self.ids = planner.save_plan(self.conn, self.plan)
        finally:
            QApplication.restoreOverrideCursor()
        p = self.plan
        files = sum(len(d.files) for d in p.discs)
        total = sum(d.payload for d in p.discs)
        bits = [f"{len(p.discs)} disc(s) of {p.media}", f"{files:,} files", human_bytes(total),
                f"{p.duplicates_skipped:,} duplicate copies not burned"]
        if p.already_archived:
            bits.append(f"{p.already_archived:,} already on burned/staged discs")
        if p.filtered_out:
            bits.append(f"{p.filtered_out:,} skipped by file type")
        if p.too_large:
            self.summary.setText(dot("warn", f"{p.kind}: " + " · ".join(bits) +
                                     f" · {len(p.too_large)} file(s) TOO LARGE for one disc (see the second tab)"))
        elif not p.discs:
            self.summary.setText(dot("warn", f"Nothing to burn for {p.kind}: " + " · ".join(bits[3:] or ["no scanned files"])))
        else:
            self.summary.setText(dot("ok", f"{p.kind}: " + " · ".join(bits)))
        self.big_model.set_rows([(os.path.basename(f.relpath), f.size, f.source_path) for f in p.too_large])
        self.inner.setTabText(1, f"Too large for one disc ({len(p.too_large)})")
        self.refresh_table()
        if self.disc_model.rowCount():
            self.disc_view.selectRow(0)
        self._update_buttons()
        self.discsChanged.emit()

    def refresh_table(self) -> None:
        keep = set(selected_ids(self.disc_view, self.disc_model))
        cap = self.plan.capacity if self.plan else 0
        rows, ids = [], []
        for d in db.list_discs(self.conn):
            if d["id"] in self.ids:
                used = d["bytes"] + d["files"] * media.PER_FILE_OVERHEAD
                rows.append((d["label"], d["files"], d["bytes"], 100.0 * used / cap if cap else 0.0, d["status"]))
                ids.append(d["id"])
        self.ids = ids
        self.disc_model.set_rows(rows, ids)
        for r, did in enumerate(ids):
            if did in keep:
                self.disc_view.selectRow(self.disc_view.model().mapFromSource(self.disc_model.index(r, 0)).row())
        self._show_disc_files()

    def _show_disc_files(self, *_args) -> None:
        sel = selected_ids(self.disc_view, self.disc_model)
        if len(sel) != 1:
            self.file_model.set_rows([])
            return
        self.file_model.set_rows([(r["disc_path"], r["size"], os.path.join(r["root_path"] or "", r["relpath"] or ""))
                                  for r in db.disc_file_list(self.conn, sel[0])])

    # ── export ────────────────────────────────────────────────────────────────

    def export(self, selected_only: bool) -> None:
        ids = selected_ids(self.disc_view, self.disc_model) if selected_only else list(self.ids)
        if not ids:
            QMessageBox.information(self, "Export", "Select a disc in the list first.")
            return
        out = self.out.text().strip()
        if not out:
            self._browse()
            out = self.out.text().strip()
            if not out:
                return
        self._save_options()
        self.worker = ExportWorker(self.db_path, ids, out, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._export_done)
        self.bar.setValue(0)
        self.summary.setText(dot("accent", f"Exporting {len(ids)} disc(s) to {out} …"))
        self._update_buttons()
        self.exportingChanged.emit(True)
        self.worker.start()

    def cancel_export(self) -> None:
        if self.is_exporting():
            self.btn_cancel.setEnabled(False)
            self.worker.cancel()
            self.summary.setText(dot("warn", "Cancelling — finishing the current file…"))

    def shutdown(self) -> None:
        if self.is_exporting():
            self.worker.cancel()
            self.worker.wait(30000)

    def _progress(self, p) -> None:
        self.bar.setValue(int(1000 * p.bytes_done / p.bytes_total) if p.bytes_total else 0)
        self.bar_label.setText(f"{p.disc}: {p.files_done:,}/{p.files_total:,} files · {human_bytes(p.bytes_done)} of "
                               f"{human_bytes(p.bytes_total)} · {p.mbps:,.0f} MB/s · {fmt_dur(p.eta_s)} left · {p.current}")

    def _export_done(self, results) -> None:
        out = self.out.text().strip()
        self.worker = None
        self.exportingChanged.emit(False)
        self.refresh_table()
        self._update_buttons()
        self.discsChanged.emit()
        ok = [r for _, r, _ in results if r is not None and r.ok]
        bad = [(did, r, err) for did, r, err in results if err or (r is not None and not r.ok)]
        cancelled = any(r is not None and r.cancelled for _, r, _ in results)
        self.bar.setValue(1000 if ok and not bad else self.bar.value())
        self.bar_label.setText("")
        if cancelled:
            self.summary.setText(dot("warn", f"Export cancelled — {len(ok)} disc(s) finished. Re-export resumes: files already "
                                             "copied are kept."))
        elif bad:
            self.summary.setText(dot("warn", f"{len(ok)} disc(s) staged, {len(bad)} need attention"))
            lines = []
            for did, r, err in bad:
                lines.append(f"• {r.label if r else 'disc ' + str(did)}: " + (err or f"{len(r.failed)} file(s) failed"))
                lines += [f"      {n}: {why}" for n, why in (r.failed[:8] if r else [])]
            QMessageBox.warning(self, "Export finished with problems", "\n".join(lines) +
                                "\n\nFailed discs stay 'planned'. Fix the cause (rescan if a source changed) and export again.")
        else:
            self.summary.setText(dot("ok", f"{len(ok)} disc(s) staged in {out}. Burn them, then mark each burned on the Discs tab."))
