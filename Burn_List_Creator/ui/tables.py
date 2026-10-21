"""Shared table model, stat tiles and the file-mask picker used by several tabs."""
from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QTableView,
                             QVBoxLayout, QWidget)

from core.filetypes import PRESETS

SORT_ROLE = Qt.ItemDataRole.UserRole + 1


class ListModel(QAbstractTableModel):
    """Read-only table over a list of row tuples. `formats[c]` turns a raw value into text;
    sorting uses the raw value; `ids[r]` carries a database id per row."""

    def __init__(self, headers, formats=None, right=(), parent=None):
        super().__init__(parent)
        self.headers, self.formats, self.right = list(headers), formats or {}, set(right)
        self.rows, self.ids = [], []

    def set_rows(self, rows, ids=None) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.ids = list(ids) if ids is not None else [None] * len(self.rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):          # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):       # noqa: N802
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):    # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        v = self.rows[index.row()][index.column()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            fmt = self.formats.get(index.column())
            return fmt(v) if fmt else ("" if v is None else str(v))
        if role == SORT_ROLE:
            return "" if v is None else (v.lower() if isinstance(v, str) else v)
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() in self.right:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None


def make_table(model: ListModel, stretch_col=None, widths=None):
    """-> (QTableView, QSortFilterProxyModel) with the app's standard look: sortable, row select."""
    proxy = QSortFilterProxyModel()
    proxy.setSourceModel(model)
    proxy.setSortRole(SORT_ROLE)
    proxy.setFilterKeyColumn(-1)
    proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    view = QTableView()
    view.setModel(proxy)
    view.setSortingEnabled(True)
    view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    view.setAlternatingRowColors(True)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    view.verticalHeader().setVisible(False)
    view.verticalHeader().setDefaultSectionSize(26)
    view.setShowGrid(False)
    view.setWordWrap(False)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    hh = view.horizontalHeader()
    for col, w in (widths or {}).items():
        hh.setSectionResizeMode(col, hh.ResizeMode.Interactive)
        view.setColumnWidth(col, w)
    if stretch_col is not None:
        hh.setSectionResizeMode(stretch_col, hh.ResizeMode.Stretch)
    return view, proxy


def selected_ids(view: QTableView, model: ListModel) -> list:
    proxy = view.model()
    return [model.ids[proxy.mapToSource(i).row()] for i in view.selectionModel().selectedRows()]


class Tile(QFrame):
    """Big number with a caption - the Duplicates tab summary cards."""

    def __init__(self, caption: str, parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        self.value = QLabel("–")
        self.value.setObjectName("tilevalue")
        cap = QLabel(caption)
        cap.setObjectName("dim")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(2)
        lay.addWidget(self.value)
        lay.addWidget(cap)

    def set(self, text: str) -> None:
        self.value.setText(text)


class MaskPicker(QWidget):
    """File-type mask line + preset dropdown, same convention as FolderSync / File Copy Move Manager."""

    def __init__(self, text="", hint="", presets=None, parent=None):
        super().__init__(parent)
        self._presets = dict(presets or PRESETS)
        self.preset = QComboBox()
        self.preset.activated.connect(self._chosen)
        self._fill_presets()
        self.edit = QLineEdit(text)
        self.edit.setPlaceholderText("e.g.  *.mp4, *.mkv   or leave blank for all files")
        note = QLabel(hint or "Comma-separated wildcards — *.mp4, *.mov — or just mp4, mov. Blank = all files.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(QLabel("File mask:"))
        row.addSpacing(8)
        row.addWidget(QLabel("Presets:"))
        row.addWidget(self.preset)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row)
        lay.addWidget(self.edit)
        lay.addWidget(note)

    def _fill_presets(self) -> None:
        self.preset.clear()
        self.preset.addItem("Presets…")
        self.preset.addItems(list(self._presets))
        self.preset.addItem("Other")

    def set_presets(self, presets: dict) -> None:
        """Called after the Settings dialog edits the preset list."""
        self._presets = dict(presets or PRESETS)
        self._fill_presets()

    def _chosen(self, idx: int) -> None:
        name = self.preset.itemText(idx)
        if idx > 0:
            self.edit.setText("" if name == "All Files" else ("Other" if name == "Other" else self._presets.get(name, "")))
        self.preset.setCurrentIndex(0)

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, t: str) -> None:             # noqa: N802
        self.edit.setText(t)

    def selection(self) -> list:
        """Value for the core's `only` / `scan_include` arguments."""
        return [self.text()] if self.text() else []
