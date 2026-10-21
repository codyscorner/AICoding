"""Verify dialog: re-hash a disc / folder against its MANIFEST.csv on a worker thread."""
import threading

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)

from core import verifier
from .theme import dot
from .widgets import ElidedLabel, fmt_dur, human_bytes


class VerifyWorker(QThread):
    progress = pyqtSignal(object)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, folder, expected, parent=None):
        super().__init__(parent)
        self.folder, self.expected = folder, expected
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            self.done.emit(verifier.verify_folder(self.folder, self.expected, self.cancel_event, self.progress.emit))
        except verifier.VerifyError as ex:
            self.failed.emit(str(ex))
        except Exception as ex:                                  # never swallow: show it
            self.failed.emit(f"{type(ex).__name__}: {ex}")


class VerifyDialog(QDialog):
    """exec() it; afterwards `.result_obj` is the VerifyResult (None if it failed to start or was cancelled)."""

    def __init__(self, title: str, folder: str, expected: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Verify — {title}")
        self.resize(900, 560)
        self.result_obj = None
        self.worker = VerifyWorker(folder, expected, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)

        head = QLabel(f"Checking every file in <b>{folder}</b> against its MANIFEST.csv")
        head.setTextFormat(Qt.TextFormat.RichText)
        head.setWordWrap(True)
        self.status = QLabel(dot("accent", "Reading files…"))
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.detail = QLabel("")
        self.detail.setObjectName("dim")
        self.current = ElidedLabel("")
        self.current.setObjectName("dim")
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Problem", "File", "Detail"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_close = QPushButton("Close")
        self.btn_close.setObjectName("primary")
        self.btn_close.setEnabled(False)
        self.btn_close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_close)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        for w in (head, self.status, self.bar, self.detail, self.current):
            lay.addWidget(w)
        lay.addWidget(self.table, 1)
        lay.addLayout(row)

    def exec(self) -> int:                                       # noqa: A003 (Qt naming)
        self.worker.start()
        return super().exec()

    def reject(self) -> None:                                    # Esc / window close
        if self.worker.isRunning():
            self._cancel()
            self.worker.wait(30000)
        super().reject()

    def _cancel(self) -> None:
        self.btn_cancel.setEnabled(False)
        self.status.setText(dot("warn", "Cancelling…"))
        self.worker.cancel()

    def _progress(self, p) -> None:
        self.bar.setValue(int(1000 * p.bytes_done / p.bytes_total) if p.bytes_total else 0)
        self.detail.setText(f"{p.files_done:,} / {p.files_total:,} files · {human_bytes(p.bytes_done)} of "
                            f"{human_bytes(p.bytes_total)} · {p.mbps:,.0f} MB/s · {fmt_dur(p.eta_s)} left")
        self.current.setText(p.current)

    def _finish(self) -> None:
        self.btn_cancel.setEnabled(False)
        self.btn_close.setEnabled(True)
        self.current.setText("")

    def _failed(self, msg: str) -> None:
        self._finish()
        self.status.setText(dot("danger", msg))

    def _done(self, res) -> None:
        self._finish()
        if res.cancelled:
            self.status.setText(dot("warn", "Cancelled — nothing was changed"))
            return
        self.result_obj = res
        self.bar.setValue(1000)
        rows = ([("MISSING", n, "listed in the manifest but not on the disc") for n in res.missing]
                + [("DAMAGED", n, why) for n, why in res.mismatch]
                + [("WRONG DISC?", n, "the manifest doesn't match what this disc should hold") for n in res.not_this_disc]
                + [("Extra file", n, "on the disc but not in the manifest (harmless)") for n in res.unexpected])
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                self.table.setItem(i, j, QTableWidgetItem(v))
        if res.passed:
            extra = f" ({len(res.unexpected)} extra file(s) not in the manifest)" if res.unexpected else ""
            self.status.setText(dot("ok", f"All {res.ok:,} files match their stored hashes{extra}"))
        else:
            self.status.setText(dot("danger", f"{res.ok:,} OK · {len(res.missing):,} missing · {len(res.mismatch):,} damaged"
                                              + (f" · {len(res.not_this_disc):,} don't belong to this disc"
                                                 if res.not_this_disc else "")))
