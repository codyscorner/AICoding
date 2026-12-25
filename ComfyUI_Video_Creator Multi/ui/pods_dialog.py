"""Pod pickers: which running pods to use (and how many to start), and which
ones to stop on the way out."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QSpinBox, QStyleFactory, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

import runpod_api
from fleet import card_name
from ui.styles import COLORS

MAX_SERVERS = 16            # top of the Max servers box

# (header, width in characters). Budgets rather than measurements: a longer
# name elides, and the tooltip has all of it.
COLS = (("Pod", 30), ("GPU", 25), ("Up", 9), ("$/hr", 8), ("Spent", 9), ("", 22))
PAD = 10


def count(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


class PodTable(QTableWidget):
    """One line per pod with a tick in front of its name."""

    def __init__(self, pods: list[dict], notes: dict[str, str], ticked: set[str], parent=None):
        super().__init__(len(pods), len(COLS), parent)
        self.setHorizontalHeaderLabels([c for c, _ in COLS])
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)      # no dotted focus cell
        # The native Windows style paints its own per-cell highlight frame on
        # the selected row whatever the stylesheet says; Fusion doesn't.
        self.setStyle(QStyleFactory.create("Fusion"))
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        for row, pod in enumerate(pods):
            pid = pod.get("id", "")
            cells = [pod.get("name") or pid, card_name(pod),
                     runpod_api.format_duration(runpod_api.uptime_seconds(pod)),
                     f"${runpod_api.hourly_cost(pod):.2f}", f"${runpod_api.spend_so_far(pod):.2f}",
                     notes.get(pid, "")]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, pid)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked if pid in ticked else Qt.CheckState.Unchecked)
                else:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)    # matches the headers
                self.setItem(row, col, item)
        fm = self.fontMetrics()
        total = 0
        for col, (_label, chars) in enumerate(COLS):
            width = fm.horizontalAdvance("0" * chars) + 2 * PAD
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.setColumnWidth(col, width)
            total += width
        header.setStretchLastSection(True)
        self.setStyleSheet(
            f"QTableWidget {{ background-color: {COLORS['bg_input']}; color: {COLORS['fg_primary']};"
            f" border: 1px solid {COLORS['border']}; outline: none; }}"
            f"QTableWidget::item {{ padding: 6px {PAD}px; border: none; }}"
            f"QTableWidget::item:selected {{ background-color: {COLORS['accent_dark']}; color: {COLORS['fg_primary']}; }}"
            f"QTableWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {COLORS['fg_secondary']};"
            f" border-radius: 3px; background-color: {COLORS['bg_dark']}; }}"
            f"QTableWidget::indicator:checked {{ background-color: {COLORS['success']};"
            f" border-color: {COLORS['success']}; }}"
            f"QHeaderView::section {{ background-color: {COLORS['bg_light']}; color: {COLORS['fg_secondary']};"
            f" border: none; border-bottom: 1px solid {COLORS['border']}; padding: 6px {PAD}px; font-weight: bold; }}")
        self._row_h = fm.height() + 14
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setDefaultSectionSize(self._row_h)
        self.setMinimumWidth(total + 2 * self.frameWidth() + 20)
        self._fit()
        # A click anywhere on the line ticks it, not only on the small box.
        self.cellClicked.connect(self._on_click)
        self.itemPressed.connect(self._note_state)
        self._before = None

    def _note_state(self, item: QTableWidgetItem):
        box = self.item(item.row(), 0)
        self._before = (item.row(), box.checkState())

    def _on_click(self, row: int, _col: int):
        box = self.item(row, 0)
        if self._before == (row, box.checkState()):          # the click missed the box itself
            box.setCheckState(Qt.CheckState.Unchecked if box.checkState() == Qt.CheckState.Checked
                              else Qt.CheckState.Checked)
        self._before = None

    def _fit(self):
        """Tall enough for its rows, up to six."""
        rows = min(max(self.rowCount(), 1), 6)
        self.setFixedHeight(self.horizontalHeader().sizeHint().height() + rows * self._row_h
                            + 2 * self.frameWidth() + 4)

    def ticked(self) -> list[str]:
        return [self.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.rowCount())
                if self.item(r, 0).checkState() == Qt.CheckState.Checked]

    def highlighted(self) -> tuple[int, str, str]:
        """(row, pod id, name), or (-1, "", "")."""
        rows = self.selectionModel().selectedRows()
        if not rows:
            return -1, "", ""
        item = self.item(rows[0].row(), 0)
        return rows[0].row(), item.data(Qt.ItemDataRole.UserRole), item.text()

    def drop(self, row: int):
        self.removeRow(row)
        self._fit()


class PodsDialog(QDialog):
    """Which running pods to use, and how many pods to have at once. After an
    accepted exec(): `picked`, `max_servers` and `starts`."""

    def __init__(self, running: list[dict], opener: str, notes: dict[str, str], max_servers: int,
                 in_use: int, stop: Callable[[str], bool], parent=None):
        """in_use: pods already connected and checked. stop: stops a pod by id."""
        super().__init__(parent)
        self.setWindowTitle("RunPod pods")
        self._in_use = in_use
        self._stop = stop
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        text = QLabel(opener)
        text.setWordWrap(True)
        lay.addWidget(text)

        self._table = PodTable(running, notes, {p.get("id") for p in running}, self) if running else None
        if self._table is not None:
            lay.addWidget(self._table)
            self._table.itemChanged.connect(self._update)
            self._table.itemSelectionChanged.connect(self._update)
            hint = QLabel("Ticked pods share the queue. Untick one that something else is using.")
            hint.setObjectName("subtitle")
            lay.addWidget(hint)

        row = QHBoxLayout()
        row.addWidget(QLabel("Max servers:"))
        self._spin = QSpinBox()
        self._spin.setRange(1, MAX_SERVERS)
        self._spin.setValue(max_servers)
        self._spin.setMinimumWidth(70)
        self._spin.valueChanged.connect(self._update)
        row.addWidget(self._spin)
        hint = QLabel("If fewer pods are available, it runs on the ones it gets.")
        hint.setObjectName("subtitle")
        row.addWidget(hint)
        row.addStretch()
        lay.addLayout(row)

        btns = QHBoxLayout()
        self._stop_btn = QPushButton("Stop Highlighted Pod")
        self._stop_btn.setObjectName("secondary_btn")
        self._stop_btn.setToolTip("Click a pod's line first. Stops it on RunPod, whoever started it.")
        self._stop_btn.clicked.connect(self._stop_highlighted)
        self._stop_btn.setVisible(self._table is not None)
        btns.addWidget(self._stop_btn)
        btns.addStretch()
        self._go = QPushButton("")
        self._go.setDefault(True)
        self._go.clicked.connect(self.accept)
        btns.addWidget(self._go)
        skip = QPushButton("Not Now")
        skip.setObjectName("secondary_btn")
        skip.clicked.connect(self.reject)
        btns.addWidget(skip)
        lay.addLayout(btns)
        self.setMinimumWidth(max(560, lay.minimumSize().width()))
        self._update()

    @property
    def picked(self) -> list[str]:
        return self._table.ticked() if self._table is not None else []

    @property
    def max_servers(self) -> int:
        return self._spin.value()

    @property
    def starts(self) -> int:
        """How many pods to start on top of the ones picked."""
        return max(0, self.max_servers - self._in_use - len(self.picked))

    def _update(self, *_):
        use, start = len(self.picked), self.starts
        more = " More" if use or self._in_use else ""
        pods = "" if more else (" Pod" if start == 1 else " Pods")
        if use and start:
            text = f"Use {use} Running, Start Up to {start} More"
        elif use:
            text = "Use " + count(use, "Running Pod")
        elif start:
            text = f"Start Up to {start}{more}{pods}"
        else:
            text = "Raise Max Servers to Add Pods"
        self._go.setText(text)
        self._go.setEnabled(bool(use or start))
        self._stop_btn.setEnabled(self._table is not None and self._table.highlighted()[0] >= 0)

    def _stop_highlighted(self):
        row, pod_id, name = self._table.highlighted()
        if row < 0:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok = self._stop(pod_id)
        finally:
            QApplication.restoreOverrideCursor()
        if ok:
            self._table.drop(row)
            self._update()
        else:
            QMessageBox.warning(self, "RunPod", f"Couldn't stop {name}. Stop it in the RunPod console so it "
                                                "doesn't keep billing.")


class QuitPodsDialog(QDialog):
    """Pods are still up and the app is closing. After an accepted exec(),
    `stop` holds the pods to stop."""

    def __init__(self, pods: list[dict], notes: dict[str, str], ticked: set[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Stop the pods?")
        self.stop: list[str] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        n = len(pods)
        lay.addWidget(QLabel(f"{count(n, 'pod')} {'is' if n == 1 else 'are'} still running. "
                             "Tick the ones to stop."))
        self._table = PodTable(pods, notes, ticked, self)
        lay.addWidget(self._table)
        hint = QLabel("A pod left running keeps billing until you stop it. The next launch offers to use it again.")
        hint.setObjectName("subtitle")
        lay.addWidget(hint)
        btns = QHBoxLayout()
        btns.addStretch()
        self._go = QPushButton("")
        self._go.setDefault(True)
        self._go.clicked.connect(self._stop_ticked)
        btns.addWidget(self._go)
        leave = QPushButton("Quit, Leave All Running")
        leave.setObjectName("secondary_btn")
        leave.clicked.connect(self.accept)
        btns.addWidget(leave)
        stay = QPushButton("Cancel")
        stay.setObjectName("secondary_btn")
        stay.clicked.connect(self.reject)
        btns.addWidget(stay)
        lay.addLayout(btns)
        self._table.itemChanged.connect(self._update)
        self._update()

    def _update(self, *_):
        n = len(self._table.ticked())
        self._go.setText(f"Stop {count(n, 'Pod')} and Quit")
        self._go.setEnabled(n > 0)

    def _stop_ticked(self):
        self.stop = self._table.ticked()
        self.accept()
