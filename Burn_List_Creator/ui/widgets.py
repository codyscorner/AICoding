"""Small shared helpers: number formatting and an eliding label."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QLabel


def human_bytes(n) -> str:
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.2f} {unit}"
        n /= 1000.0


def fmt_dur(seconds) -> str:
    s = int(max(seconds, 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


class ElidedLabel(QLabel):
    """Single-line label that shortens long text in the middle (paths) instead of widening the window."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(80)
        self.setText(text)

    def setText(self, text):                   # noqa: N802 (Qt naming)
        self._full = text
        self.setToolTip(text)
        self.update()

    def paintEvent(self, _event):              # noqa: N802
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                   self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, self.width()))
