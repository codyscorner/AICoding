"""Duplicates tab: summary tiles + expandable groups of identical files; choose which copy is kept."""
import datetime
import os
import subprocess

from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from core import db
from .tables import Tile
from .widgets import human_bytes

GROUP_LIMIT = 5000
HEADERS = ["Group / file", "Copies", "Size", "Reclaimable", "Modified", "Source", "Kept copy"]
KEY = Qt.ItemDataRole.UserRole


class DupesTab(QWidget):
    keepChanged = pyqtSignal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self._groups = []
        self._sort = (3, False)                          # (column, ascending)

        self.tiles = {k: Tile(c) for k, c in [("total", "Files scanned"), ("unique", "Unique files"),
                                              ("dupes", "Duplicate copies"), ("space", "Space freed by deduping")]}
        tiles = QHBoxLayout()
        for t in self.tiles.values():
            tiles.addWidget(t)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Type to filter by file name, folder or hash…")
        self.filter.setClearButtonEnabled(True)
        self._debounce = QTimer(self, singleShot=True, interval=300)
        self._debounce.timeout.connect(self.refresh)
        self.filter.textChanged.connect(lambda _=None: self._debounce.start())
        self.btn_refresh = QPushButton("Refresh")
        self.btn_refresh.clicked.connect(self.refresh)
        bar = QHBoxLayout()
        bar.addWidget(self.filter, 1)
        bar.addWidget(self.btn_refresh)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(HEADERS))
        self.tree.setHeaderLabels(HEADERS)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemExpanded.connect(self._expanded)
        hh = self.tree.header()
        hh.setSectionsClickable(True)
        hh.setSortIndicatorShown(True)
        hh.setSortIndicator(self._sort[0], Qt.SortOrder.DescendingOrder)
        hh.sectionClicked.connect(self._header_clicked)
        hh.setSectionResizeMode(0, hh.ResizeMode.Stretch)
        for col, w in {1: 80, 2: 110, 3: 120, 4: 140, 5: 170, 6: 140}.items():
            hh.setSectionResizeMode(col, hh.ResizeMode.Interactive)
            self.tree.setColumnWidth(col, w)

        self.note = QLabel()
        self.note.setObjectName("dim")
        self.note.setWordWrap(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addLayout(tiles)
        lay.addLayout(bar)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.note)
        self.refresh()

    # ── data ──────────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        t = db.summary(self.conn)
        self.tiles["total"].set(f"{t['total_files']:,}")
        self.tiles["unique"].set(f"{t['unique_hashes']:,}")
        self.tiles["dupes"].set(f"{t['duplicate_files']:,}")
        self.tiles["space"].set(human_bytes(t["reclaimable_bytes"]))
        text = self.filter.text().strip()
        self._groups = db.duplicate_groups(self.conn, text or None, GROUP_LIMIT + 1)
        extra = len(self._groups) > GROUP_LIMIT
        self._groups = self._groups[:GROUP_LIMIT]
        self._render()
        if not self._groups:
            self.note.setText("No duplicates match." if text else
                              "No duplicates yet — scan two or more folders that share files. "
                              "(Unhashed files are not compared until a scan finishes.)")
        else:
            self.note.setText(
                (f"Showing the {GROUP_LIMIT:,} groups with the most reclaimable space — use the filter to narrow. "
                 if extra else "") +
                "Right-click a copy to choose which one is burned; by default it's the one from the source with the "
                "lowest priority number, then the oldest. Only the kept copy goes on a disc.")

    def _render(self) -> None:
        col, asc = self._sort
        keyfn = {0: lambda g: (g["kept_relpath"] or "").lower(), 1: lambda g: g["copies"], 2: lambda g: g["size"],
                 3: lambda g: g["reclaimable"]}.get(col, lambda g: g["reclaimable"])
        rows = sorted(self._groups, key=keyfn, reverse=not asc)
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        for g in rows:
            top = QTreeWidgetItem([f"{os.path.basename(g['kept_relpath'])}   ·   {g['hash'][:12]}",
                                   f"{g['copies']:,}", human_bytes(g["size"]), human_bytes(g["reclaimable"]), "", "", ""])
            top.setData(0, KEY, ("group", g["hash"]))
            top.setToolTip(0, g["hash"])
            for c in (1, 2, 3):
                top.setTextAlignment(c, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            top.addChild(QTreeWidgetItem(["…"]))                  # placeholder: makes the expand arrow appear
            self.tree.addTopLevelItem(top)
        self.tree.setUpdatesEnabled(True)

    def _fill_group(self, top: QTreeWidgetItem) -> None:
        kind, hash_ = top.data(0, KEY)
        top.takeChildren()
        members = db.group_members(self.conn, hash_)
        if members:                                           # the group title names the kept copy
            top.setText(0, f"{os.path.basename(members[0]['relpath'])}   ·   {hash_[:12]}")
        for m in members:
            when = datetime.datetime.fromtimestamp(m["mtime_ns"] / 1e9).strftime("%Y-%m-%d %H:%M")
            kept = ("KEPT (you chose)" if m["is_override"] else "KEPT") if m["dup_rank"] == 1 else ""
            it = QTreeWidgetItem([os.path.join(m["root_path"], m["relpath"]), "", human_bytes(m["size"]), "", when,
                                  m["root_label"] or "", kept])
            it.setTextAlignment(2, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            it.setData(0, KEY, ("file", hash_, m["id"], os.path.join(m["root_path"], m["relpath"]), m["is_override"]))
            it.setToolTip(0, it.text(0))
            if m["dup_rank"] == 1:
                f = it.font(0)
                f.setBold(True)
                for c in range(len(HEADERS)):
                    it.setFont(c, f)
            top.addChild(it)

    def _expanded(self, item) -> None:
        if item.parent() is None and item.childCount() == 1 and item.child(0).data(0, KEY) is None:
            self._fill_group(item)

    def _header_clicked(self, col: int) -> None:
        if col > 3:
            return
        asc = not self._sort[1] if col == self._sort[0] else (col == 0)
        self._sort = (col, asc)
        self.tree.header().setSortIndicator(col, Qt.SortOrder.AscendingOrder if asc else Qt.SortOrder.DescendingOrder)
        self._render()

    # ── actions ───────────────────────────────────────────────────────────────

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if item is None:
            return
        info = item.data(0, KEY)
        if info is None or info[0] == "group":
            hash_ = info[1] if info else None
            if hash_ is None:
                return
            menu = QMenu(self)
            auto = menu.addAction("Use the automatic choice for this group")
            auto.triggered.connect(lambda: self._set_keep(hash_, None, item))
            menu.exec(self.tree.viewport().mapToGlobal(pos))
            return
        _, hash_, file_id, path, is_override = info
        top = item.parent()
        menu = QMenu(self)
        a_keep = menu.addAction("Make this the kept copy")
        a_keep.triggered.connect(lambda: self._set_keep(hash_, file_id, top))
        if is_override:
            menu.addAction("Use the automatic choice instead").triggered.connect(lambda: self._set_keep(hash_, None, top))
        menu.addSeparator()
        menu.addAction("Open containing folder").triggered.connect(lambda: self._open_folder(path))
        menu.addAction("Copy path").triggered.connect(lambda: QGuiApplication.clipboard().setText(path))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _set_keep(self, hash_, file_id, top) -> None:
        if file_id is None:
            db.clear_keep_override(self.conn, hash_)
        else:
            db.set_keep_override(self.conn, hash_, file_id)
        if top is not None:
            self._fill_group(top)
        self.keepChanged.emit()

    @staticmethod
    def _open_folder(path: str) -> None:
        if os.path.exists(path):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            subprocess.Popen(["explorer", os.path.dirname(os.path.normpath(path))])
