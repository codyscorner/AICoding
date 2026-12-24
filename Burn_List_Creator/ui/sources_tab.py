"""Sources tab: the folders/drives to scan, their priority (preferred kept copy) and enabled flag."""
import os

from PyQt6.QtCore import QSortFilterProxyModel, QStorageInfo, Qt, pyqtSignal
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                             QPushButton, QTableView, QToolButton, QVBoxLayout, QWidget)

from core import db
from .widgets import human_bytes

SORT = Qt.ItemDataRole.UserRole + 1          # every cell stores a typed sort key here
ID = Qt.ItemDataRole.UserRole
HEADERS = ["On", "Priority", "Label", "Path", "Files", "Unhashed", "Size"]


class SourcesTab(QWidget):
    rootsChanged = pyqtSignal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self._loading = False

        self.model = QStandardItemModel(0, len(HEADERS), self)
        self.model.setHorizontalHeaderLabels(HEADERS)
        self.model.setHeaderData(1, Qt.Orientation.Horizontal,
                                 "Lower number = preferred as the kept copy when the same file is in several folders",
                                 Qt.ItemDataRole.ToolTipRole)
        self.model.setHeaderData(5, Qt.Orientation.Horizontal,
                                 "Files listed but not hashed yet (a scan was cancelled, or they are new)",
                                 Qt.ItemDataRole.ToolTipRole)
        self.model.itemChanged.connect(self._edited)

        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.verticalHeader().setVisible(False)
        self.view.setShowGrid(False)
        self.view.setWordWrap(False)
        hh = self.view.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(3, hh.ResizeMode.Stretch)
        for col, w in {0: 46, 1: 80, 2: 180, 4: 90, 5: 90, 6: 110}.items():
            hh.setSectionResizeMode(col, hh.ResizeMode.Interactive)
            self.view.setColumnWidth(col, w)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Type to filter…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.proxy.setFilterFixedString)

        self.btn_add = QPushButton("Add Folder…")
        self.btn_add.setObjectName("primary")
        self.btn_add.clicked.connect(self.add_folder)
        self.btn_drive = QToolButton()
        self.btn_drive.setText("Add Drive ▾")
        self.btn_drive.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.drive_menu = QMenu(self.btn_drive)
        self.drive_menu.aboutToShow.connect(self._fill_drives)
        self.btn_drive.setMenu(self.drive_menu)
        self.btn_remove = QPushButton("Remove")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_up = QPushButton("Higher Priority ▲")
        self.btn_up.clicked.connect(lambda: self.move_selected(-1))
        self.btn_down = QPushButton("Lower Priority ▼")
        self.btn_down.clicked.connect(lambda: self.move_selected(+1))

        bar = QHBoxLayout()
        for w in (self.btn_add, self.btn_drive, self.btn_remove):
            bar.addWidget(w)
        bar.addSpacing(16)
        bar.addWidget(self.btn_up)
        bar.addWidget(self.btn_down)
        bar.addStretch(1)
        bar.addWidget(self.filter, 1)

        hint = QLabel("Every copy stays in the database; only the burn list is deduplicated. When the same file "
                      "exists in several folders, the folder with the <b>lowest priority number</b> is the one that "
                      "gets burned. Double-click Priority or Label to edit. Folders inside another source are refused.")
        hint.setObjectName("dim")
        hint.setWordWrap(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addLayout(bar)
        lay.addWidget(self.view, 1)
        lay.addWidget(hint)
        self.reload()

    # ── model ─────────────────────────────────────────────────────────────────

    @staticmethod
    def _cell(text, rid, sort, editable=False, right=False):
        it = QStandardItem(text)
        it.setData(rid, ID)
        it.setData(sort, SORT)
        it.setEditable(editable)
        if right:
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return it

    def reload(self, select_ids=()) -> None:
        self._loading = True
        self.model.removeRows(0, self.model.rowCount())
        stats = db.root_stats(self.conn)
        for r in db.list_roots(self.conn):
            n, pending, size = stats.get(r["id"], (0, 0, 0))
            on = self._cell("", r["id"], r["enabled"])
            on.setCheckable(True)
            on.setCheckState(Qt.CheckState.Checked if r["enabled"] else Qt.CheckState.Unchecked)
            on.setEditable(False)
            self.model.appendRow([
                on,
                self._cell(str(r["priority"]), r["id"], r["priority"], editable=True, right=True),
                self._cell(r["label"] or "", r["id"], (r["label"] or "").lower(), editable=True),
                self._cell(r["path"], r["id"], r["path"].lower()),
                self._cell(f"{n:,}", r["id"], n, right=True),
                self._cell(f"{pending:,}" if pending else "–", r["id"], pending, right=True),
                self._cell(human_bytes(size) if n else "–", r["id"], size, right=True),
            ])
        self._loading = False
        if select_ids:
            sel = self.view.selectionModel()
            for row in range(self.proxy.rowCount()):
                if self.proxy.index(row, 0).data(ID) in select_ids:
                    sel.select(self.proxy.index(row, 0), sel.SelectionFlag.Select | sel.SelectionFlag.Rows)

    def selected_ids(self) -> list:
        return sorted({self.proxy.index(i.row(), 0).data(ID) for i in self.view.selectionModel().selectedRows()})

    def _edited(self, item) -> None:
        if self._loading:
            return
        rid, col = item.data(ID), item.column()
        try:
            if col == 0:
                db.update_root(self.conn, rid, enabled=int(item.checkState() == Qt.CheckState.Checked))
            elif col == 1:
                db.update_root(self.conn, rid, priority=int(item.text().strip()))
            elif col == 2:
                db.update_root(self.conn, rid, label=item.text().strip())
            else:
                return
        except ValueError:
            QMessageBox.warning(self, "Priority", "Priority must be a whole number (lower = preferred).")
        self.reload(self.selected_ids() or (rid,))
        self.rootsChanged.emit()

    # ── actions ───────────────────────────────────────────────────────────────

    def _add(self, path) -> None:
        try:
            db.add_root(self.conn, path)
        except ValueError as ex:
            QMessageBox.warning(self, "Can't add that folder", str(ex))
            return
        self.reload()
        self.rootsChanged.emit()

    def add_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder or drive to scan")
        if path:
            self._add(os.path.normpath(path))

    def _fill_drives(self) -> None:
        self.drive_menu.clear()
        have = {os.path.normcase(r["path"]).rstrip("\\/") for r in db.list_roots(self.conn)}
        for v in QStorageInfo.mountedVolumes():
            if not v.isValid() or not v.isReady():
                continue
            root = os.path.normpath(v.rootPath())
            name = v.displayName() or ""
            act = self.drive_menu.addAction(f"{root}   {name}   ({human_bytes(v.bytesTotal())})")
            act.setEnabled(os.path.normcase(root).rstrip("\\/") not in have)
            act.triggered.connect(lambda _=False, p=root: self._add(p))

    def remove_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        if QMessageBox.question(self, "Remove sources",
                                f"Remove {len(ids)} source(s) from the list?\n\nYour files are never touched; only "
                                "the scan records for these folders are forgotten.") != QMessageBox.StandardButton.Yes:
            return
        for rid in ids:
            try:
                db.remove_root(self.conn, rid)
            except ValueError as ex:
                QMessageBox.warning(self, "Can't remove", str(ex))
        self.reload()
        self.rootsChanged.emit()

    def move_selected(self, step: int) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        order = [r["id"] for r in db.list_roots(self.conn)]
        i = order.index(ids[0])
        j = i + step
        if not 0 <= j < len(order):
            return
        order[i], order[j] = order[j], order[i]
        db.set_priorities(self.conn, order)
        self.reload(ids)
        self.rootsChanged.emit()

    def set_busy(self, busy: bool) -> None:
        """Edits are locked while a scan owns the database."""
        for w in (self.btn_add, self.btn_drive, self.btn_remove, self.btn_up, self.btn_down, self.view):
            w.setEnabled(not busy)
