"""
The Preview table: every file, its new name and what will happen to it

Opened by the Preview button. The rows are the plan exactly as Move and
Rename would carry it out; the "Move and Rename" button on the dialog runs
that very plan, so what was looked at is what is done. Nothing is moved
while the table is open.
"""

from typing import Dict, List, Tuple

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout
)

from file_operations import IN_DEST, IN_RUN, FileRenamer, PlanItem, PlanStatus, RenamePlan

# Status dot colours (a coloured ● in front of plain light text, never tinted text)
DOT_MOVE = "#4caf50"       # will be moved
DOT_NOTE = "#ffb300"       # will be moved, but with something to know
DOT_KEEP = "#9e9e9e"       # left alone on purpose
DOT_PROBLEM = "#ff4444"    # will not be moved
ROW_PROBLEM_BG = "#3a1a1a"  # the highlight behind a row with a problem

_dot_cache: Dict[str, QIcon] = {}


def status_dot(color: str) -> QIcon:
    """A small filled circle, drawn once per colour."""
    icon = _dot_cache.get(color)
    if icon is None:
        pixmap = QPixmap(12, 12)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(1, 1, 10, 10)
        painter.end()
        icon = QIcon(pixmap)
        _dot_cache[color] = icon
    return icon


def describe_item(item: PlanItem, in_place: bool) -> Tuple[str, str, bool]:
    """
    (status words, dot colour, is it a problem) for one row of the table.

    The words say what will happen in plain language; the colour is the dot
    in front of them.
    """
    if item.status is PlanStatus.MOVE:
        verb = "Will be renamed" if in_place and not item.subfolder else "Will be moved"
        if item.note:
            return f"{verb} ({item.note})", DOT_NOTE, False
        return verb, DOT_MOVE, False
    if item.status is PlanStatus.KEEP:
        return "Already named, left alone", DOT_KEEP, False
    if item.status is PlanStatus.INVALID:
        return f"Windows cannot use this name: {item.note}", DOT_PROBLEM, True
    if item.status is PlanStatus.CLASH:
        return f"Clash: {item.note or IN_RUN}", DOT_PROBLEM, True
    if item.status is PlanStatus.TAKEN:
        return f"Skipped: {item.note or IN_DEST}", DOT_PROBLEM, True
    return f"Skipped: {item.note}", DOT_PROBLEM, True


def ordered_rows(plan: RenamePlan) -> List[PlanItem]:
    """Problems first, so they are seen without scrolling; then the moves; then the files left alone."""
    return plan.invalid + plan.clashes + plan.taken + plan.errors + plan.moves + plan.kept


class PreviewDialog(QDialog):
    """Old name, new name and status for every file, with a Run button."""

    run_requested = Signal()   # the user pressed "Move and Rename" on the table

    COLUMNS = ("Old name", "New name", "Status")

    def __init__(self, plan: RenamePlan, theme, parent=None):
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle("Preview — nothing has been moved")
        self.setModal(True)
        self.setStyleSheet(theme.get_stylesheet())
        self.resize(1000, 640)
        self.setMinimumSize(760, 420)

        self._in_place = FileRenamer._same_folder(plan.source_folder, plan.dest_folder)
        self._setup_ui()
        self._fill()

    # ── building ─────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.summary_label = QLabel()
        summary_font = QFont("Arial", 11)
        summary_font.setBold(True)
        self.summary_label.setFont(summary_font)
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.detail_label = QLabel()
        self.detail_label.setWordWrap(True)
        self.detail_label.setStyleSheet("color: #ffffff;")
        layout.addWidget(self.detail_label)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 300)
        self.table.setColumnWidth(1, 300)
        layout.addWidget(self.table, 1)

        self.reason_label = QLabel()
        self.reason_label.setWordWrap(True)
        self.reason_label.setStyleSheet("color: #ffffff;")
        self.reason_label.setVisible(False)
        layout.addWidget(self.reason_label)

        buttons = QHBoxLayout()
        self.run_button = QPushButton("Move and Rename")
        self.run_button.setToolTip("Carry out exactly what this table shows")
        self.run_button.clicked.connect(self._run)
        buttons.addWidget(self.run_button)

        self.close_button = QPushButton("Close")
        self.close_button.setToolTip("Close the preview and move nothing")
        self.close_button.clicked.connect(self.reject)
        buttons.addWidget(self.close_button)
        buttons.addStretch()
        layout.addLayout(buttons)

    def _fill(self) -> None:
        plan = self.plan
        rows = ordered_rows(plan)
        self.table.setRowCount(len(rows))
        problems = 0
        for row, item in enumerate(rows):
            words, color, is_problem = describe_item(item, self._in_place)
            problems += is_problem
            new_name = item.shown_path if item.status is not PlanStatus.KEEP else ""
            cells = (
                QTableWidgetItem(item.source_name),
                QTableWidgetItem(new_name),
                QTableWidgetItem(words),
            )
            cells[2].setIcon(status_dot(color))
            for column, cell in enumerate(cells):
                cell.setToolTip(cell.text())
                if is_problem:
                    cell.setBackground(QColor(ROW_PROBLEM_BG))
                self.table.setItem(row, column, cell)
        self.table.resizeRowsToContents()
        self.table.setCurrentCell(-1, -1)   # no cell starts out outlined

        self.summary_label.setText(self._summary())
        details = self._details(problems)
        self.detail_label.setText("\n".join(details))
        self.detail_label.setVisible(bool(details))

        reason = plan.blocking_reason
        can_run = reason is None and bool(plan.moves)
        self.run_button.setEnabled(can_run)
        if reason:
            self.reason_label.setText(f"Nothing can be moved: {reason}")
            self.reason_label.setVisible(True)
            self.run_button.setToolTip("Nothing can be moved until the problem above is fixed")
        elif not plan.moves:
            self.run_button.setToolTip("There is nothing to move")

    def _summary(self) -> str:
        plan = self.plan
        moves, total = len(plan.moves), len(plan.items)
        if plan.blocking_reason:
            return f"Nothing would be moved. {total} file(s) found; the rows marked ● red have a problem."
        if self._in_place and not any(item.subfolder for item in plan.moves):
            return f"{moves} of {total} file(s) would be renamed in {plan.dest_folder}"
        return f"{moves} of {total} file(s) would be moved to {plan.dest_folder}"

    def _details(self, problems: int) -> List[str]:
        plan = self.plan
        lines = []
        if plan.highest_existing > 0:
            lines.append(
                f"Numbering continues at {plan.highest_existing + 1} "
                f"(highest already in the destination: {plan.highest_existing})"
            )
        if plan.kept:
            lines.append(f"{len(plan.kept)} file(s) already fit the pattern and would be left alone")
        if problems and not plan.blocking_reason:
            lines.append(f"{problems} file(s) would be skipped; see the rows marked ● red")
        if plan.space_line:
            lines.append(plan.space_line)
        return lines

    # ── actions ──────────────────────────────────────────────────────────────

    @Slot()
    def _run(self) -> None:
        self.run_requested.emit()
        self.accept()

    def row_texts(self) -> List[Tuple[str, str, str]]:
        """Every row as (old name, new name, status), for tests and for copying out."""
        out = []
        for row in range(self.table.rowCount()):
            out.append(tuple(self.table.item(row, c).text() for c in range(len(self.COLUMNS))))
        return out
