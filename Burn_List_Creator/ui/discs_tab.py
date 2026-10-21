"""Discs tab: history of planned / staged / burned discs; mark burned, open folder, delete."""
import os
import subprocess

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter, QVBoxLayout,
                             QWidget)

from core import db
from .tables import ListModel, make_table, selected_ids
from .theme import dot
from .widgets import human_bytes

HEADERS = ["ID", "Disc", "Set", "Media", "Status", "Files", "Data", "Created", "Staged in"]
FILE_HEADERS = ["Name on disc", "Size", "Source file"]


class DiscsTab(QWidget):
    discsChanged = pyqtSignal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.model = ListModel(HEADERS, {6: human_bytes, 7: lambda v: (v or "").replace("T", " ")[:16]},
                               right=(0, 5, 6))
        self.view, self.proxy = make_table(self.model, stretch_col=8,
                                           widths={0: 50, 1: 210, 2: 100, 3: 70, 4: 90, 5: 70, 6: 100, 7: 140})
        self.view.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.view.selectionModel().selectionChanged.connect(self._selection_changed)
        self.files = ListModel(FILE_HEADERS, {1: human_bytes}, right=(1,))
        self.files_view, _ = make_table(self.files, stretch_col=2, widths={0: 320, 1: 100})

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Type to filter…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        self.btn_burned = QPushButton("Mark Burned")
        self.btn_burned.setObjectName("primary")
        self.btn_burned.clicked.connect(self.mark_burned)
        self.btn_unburn = QPushButton("Not Burned (undo)")
        self.btn_unburn.clicked.connect(self.mark_staged)
        self.btn_open = QPushButton("Open Folder")
        self.btn_open.clicked.connect(self.open_folder)
        self.btn_delete = QPushButton("Delete Plan")
        self.btn_delete.clicked.connect(self.delete)
        bar = QHBoxLayout()
        for b in (self.btn_burned, self.btn_unburn, self.btn_open, self.btn_delete):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.filter, 1)

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.RichText)
        hint = QLabel("planned = in a plan, not copied yet · staged = copied to the output folder, ready to burn · "
                      "burned = you burned it (later plans skip its files). Delete releases a planned/staged disc's "
                      "files; burned discs are permanent history.")
        hint.setObjectName("dim")
        hint.setWordWrap(True)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.view)
        split.addWidget(self.files_view)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addLayout(bar)
        lay.addWidget(split, 1)
        lay.addWidget(self.status)
        lay.addWidget(hint)
        self.refresh()

    # ── data ──────────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        keep = set(selected_ids(self.view, self.model))
        discs = db.list_discs(self.conn)
        self.model.set_rows([(d["id"], d["label"], d["kind"], d["media"], d["status"], d["files"], d["bytes"],
                              d["created"], d["folder"]) for d in discs], [d["id"] for d in discs])
        for r, did in enumerate(self.model.ids):
            if did in keep:
                self.view.selectRow(self.proxy.mapFromSource(self.model.index(r, 0)).row())
        counts = {}
        for d in discs:
            counts[d["status"]] = counts.get(d["status"], 0) + 1
        self.status.setText(dot("ok" if counts.get("burned") else "fg_dim",
                                f"{len(discs)} disc(s): " + (", ".join(f"{n} {s}" for s, n in sorted(counts.items())) or "none yet")))
        self._selection_changed()

    def _selected(self) -> list:
        ids = set(selected_ids(self.view, self.model))
        return [d for d in db.list_discs(self.conn) if d["id"] in ids]

    def _selection_changed(self, *_args) -> None:
        sel = self._selected()
        st = {d["status"] for d in sel}
        self.btn_burned.setEnabled(bool(sel) and st == {"staged"})
        self.btn_unburn.setEnabled(bool(sel) and st == {"burned"})
        self.btn_delete.setEnabled(bool(sel) and st <= {"planned", "staged"})
        self.btn_open.setEnabled(len(sel) == 1 and bool(sel[0]["folder"]))
        if len(sel) == 1:
            self.files.set_rows([(r["disc_path"], r["size"], os.path.join(r["root_path"] or "", r["relpath"] or ""))
                                 for r in db.disc_file_list(self.conn, sel[0]["id"])])
        else:
            self.files.set_rows([])

    # ── actions ───────────────────────────────────────────────────────────────

    def mark_burned(self) -> None:
        sel = self._selected()
        if QMessageBox.question(
                self, "Mark as burned",
                f"Mark {len(sel)} disc(s) as burned?\n\nFiles on burned discs are left out of every future plan, so "
                "only do this once the disc is really burned and checked.") != QMessageBox.StandardButton.Yes:
            return
        for d in sel:
            db.set_disc_status(self.conn, d["id"], "burned")
        self._changed()

    def mark_staged(self) -> None:
        for d in self._selected():
            db.set_disc_status(self.conn, d["id"], "staged")
        self._changed()

    def delete(self) -> None:
        sel = self._selected()
        if QMessageBox.question(self, "Delete plan",
                                f"Delete {len(sel)} planned/staged disc(s) from the list?\n\nTheir files become "
                                "available to the next plan. Staging folders already on disk are not deleted."
                                ) != QMessageBox.StandardButton.Yes:
            return
        for d in sel:
            db.delete_disc(self.conn, d["id"])
        self._changed()

    def open_folder(self) -> None:
        sel = self._selected()
        if len(sel) == 1 and sel[0]["folder"]:
            path = os.path.normpath(sel[0]["folder"])
            if os.path.isdir(path):
                subprocess.Popen(["explorer", path])
            else:
                QMessageBox.information(self, "Open folder", f"That folder no longer exists:\n{path}")

    def _changed(self) -> None:
        self.refresh()
        self.discsChanged.emit()
