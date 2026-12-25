"""One line per connected pod, under the header: its checkbox, what it is
rendering, what it has cost, Cancel and Stop. Hidden while there are none."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout,
    QWidget,
)

import runpod_api
from fleet import PodSlot, pod_state
from ui.styles import COLORS
from ui.widgets import ElidedLabel

ROW_H = 30
SPACING = 3
MAX_ROWS = 4            # more than this scrolls


class _Row:
    def __init__(self, strip: "PodStrip", grid: QGridLayout, line: int, slot: PodSlot):
        self.slot = slot
        pid = slot.id
        self.use = QCheckBox()
        self.use.setFixedWidth(190)
        self.use.setText(self.use.fontMetrics().elidedText(slot.name, Qt.TextElideMode.ElideRight, 140))
        self.use.setToolTip(f"{slot.name}\n\nTicked: this pod takes videos from the queue.\n"
                            "Unticked: it finishes the video it is on and is then left alone, still running\n"
                            "(and billing), so you can use it for something else. Tick it again any time.")
        self.use.setChecked(slot.use)
        self.use.toggled.connect(lambda on: strip.use_changed.emit(pid, on))
        self.card = ElidedLabel(slot.card)
        self.state = QLabel("")
        self.state.setFixedWidth(165)
        self.video = ElidedLabel("")
        self.bar = QProgressBar()
        self.bar.setFixedSize(130, 16)
        self.bar.setTextVisible(True)
        self.time = ElidedLabel("")
        self.time.setMinimumWidth(170)
        self.spend = QLabel("")
        self.spend.setFixedWidth(118)
        self.spend.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.cancel = QPushButton("✕ Cancel")
        self.cancel.setToolTip("Cancel the video on this pod. The pod then takes the next one in the queue.")
        self.cancel.clicked.connect(lambda: strip.cancel_clicked.emit(pid))
        self.stop = QPushButton("■ Stop")
        self.stop.setToolTip("Stop this pod, which ends its billing. If it is rendering you are asked first.")
        self.stop.clicked.connect(lambda: strip.stop_clicked.emit(pid))
        keep = self.cancel.sizePolicy()
        keep.setRetainSizeWhenHidden(True)       # so the line doesn't jump when a video starts
        self.cancel.setSizePolicy(keep)
        for b in (self.cancel, self.stop):
            b.setObjectName("secondary_btn")
            b.setFixedHeight(ROW_H - 2)
        for col, w in enumerate((self.use, self.card, self.state, self.video, self.bar, self.time,
                                 self.spend, self.cancel, self.stop)):
            grid.addWidget(w, line, col)
        self.refresh()

    def refresh(self):
        s = self.slot
        if self.use.isChecked() != s.use:
            self.use.blockSignals(True)
            self.use.setChecked(s.use)
            self.use.blockSignals(False)
        colour, words = pod_state(s)
        self.state.setText(f"<span style='color:{COLORS[colour]}'>●</span> {words}")
        if self.card.fullText() != s.card:
            self.card.setFullText(s.card)
        label, progress = s.run if s.run is not None else ("", None)
        if self.video.fullText() != label:
            self.video.setFullText(label)
        self.bar.setVisible(progress is not None)
        # The time first: on a narrow window the end of the step is what is cut.
        now = f"{progress.elapsed()}  ·  {progress.label}" if progress is not None else ""
        if self.time.fullText() != now:
            self.time.setFullText(now)
        if progress is not None:
            draw_bar(self.bar, progress.fraction)
        self.spend.setText(f"${s.spend:.2f}  ·  {runpod_api.format_duration(runpod_api.uptime_seconds(s.record))}")
        self.spend.setToolTip(f"${runpod_api.hourly_cost(s.record):.2f} an hour. Compute only; storage bills separately.")
        self.cancel.setVisible(s.run is not None and not s.stopping)
        self.stop.setEnabled(not s.stopping and not s.gone)


def draw_bar(bar: QProgressBar, fraction: float | None):
    """None: a busy bar, for work that can't be measured (yet)."""
    if fraction is None:
        bar.setRange(0, 0)
        bar.setFormat("")
    else:
        bar.setRange(0, 1000)
        bar.setValue(int(fraction * 1000))
        bar.setFormat("%p%")


class PodStrip(QWidget):
    use_changed = pyqtSignal(str, bool)      # pod id, ticked
    cancel_clicked = pyqtSignal(str)
    stop_clicked = pyqtSignal(str)
    cancel_start = pyqtSignal()
    try_now = pyqtSignal()
    stop_looking = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self._scroll)
        self._rows: dict[str, _Row] = {}

        self._status = QWidget()
        row = QHBoxLayout(self._status)
        row.setContentsMargins(0, 0, 0, 0)
        self._status_lbl = ElidedLabel("")
        row.addWidget(self._status_lbl, stretch=1)
        def button(text: str, tip: str, signal) -> QPushButton:
            b = QPushButton(text)
            b.setObjectName("secondary_btn")
            b.setToolTip(tip)
            b.clicked.connect(signal.emit)
            row.addWidget(b)
            return b

        self._cancel = button("✕ Cancel Start", "Stop looking for pods. One that is still starting is stopped; the "
                              "ones already up stay up.", self.cancel_start)
        self._try = button("↻ Try Now", "Ask the pods that aren't running right away.", self.try_now)
        self._quit = button("✕ Stop Looking", "Carry on with the pods you have. Add Pods starts looking again.",
                            self.stop_looking)
        lay.addWidget(self._status)
        self._status.hide()
        self._scroll.hide()
        self.hide()

    def set_status(self, text: str, looking: bool = False, busy: bool = False):
        """What the pod starter is doing; "" when it isn't. looking: it fills
        up missing pods by itself; busy: it is asking them right now."""
        if self._status_lbl.fullText() != text:
            self._status_lbl.setFullText(text)
        self._cancel.setVisible(not looking)
        self._try.setVisible(looking)
        self._try.setEnabled(not busy)
        self._quit.setVisible(looking)
        self._status.setVisible(bool(text))
        self.setVisible(bool(text) or bool(self._rows))

    def show_pods(self, slots: list[PodSlot]):
        """Draw these pods. Lines are only rebuilt when a pod joins or leaves."""
        if [r.slot for r in self._rows.values()] != slots:
            body = QWidget()
            grid = QGridLayout(body)
            grid.setContentsMargins(0, 0, 4, 0)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(SPACING)
            grid.setColumnStretch(1, 2)
            grid.setColumnStretch(3, 3)
            grid.setColumnStretch(5, 2)
            self._rows = {s.id: _Row(self, grid, i, s) for i, s in enumerate(slots)}
            for i in range(len(slots)):
                grid.setRowMinimumHeight(i, ROW_H)
            self._scroll.setWidget(body)             # takes the old one down with it
            n = min(len(slots), MAX_ROWS)
            self._scroll.setFixedHeight(n * ROW_H + max(n - 1, 0) * SPACING + 2)
            self._scroll.setVisible(bool(slots))
            self.setVisible(bool(slots) or self._status.isVisibleTo(self))
        for row in self._rows.values():
            row.refresh()
