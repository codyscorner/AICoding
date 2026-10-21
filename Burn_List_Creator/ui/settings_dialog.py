"""Settings dialog: hashing, exclusions, size filters, planning defaults and file-type presets.
Two equal columns so it fits 1080p; values are written back into the cfg dict only on Save."""
import copy

from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout,
                             QWidget)

from core import media
from core.filetypes import PRESETS, parse_mask
from core.hasher import ALGO
from .widgets import human_bytes

MB = 1_000_000


def presets_to_text(presets: dict) -> str:
    return "\n".join(f"{name} = {mask}" for name, mask in presets.items() if name != "All Files")


def text_to_presets(text: str) -> dict:
    """'Name = *.a, *.b' per line -> dict ('All Files' is always kept). Raises ValueError with the bad line."""
    out = {"All Files": "*.*"}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        name, sep, mask = line.partition("=")
        if not sep or not name.strip() or not parse_mask(mask):
            raise ValueError(f"Line {n} should look like   Name = *.ext, *.ext   —  got: {line.strip()!r}")
        if name.strip().lower() in ("other", "all files"):
            raise ValueError(f"Line {n}: '{name.strip()}' is a built-in name; pick another")
        out[name.strip()] = ", ".join(parse_mask(mask))
    return out


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.cfg = cfg
        self.resize(1100, 620)

        # ── left column: scanning
        self.workers = QSpinBox()
        self.workers.setRange(1, 32)
        self.chunk = QSpinBox()
        self.chunk.setRange(1, 64)
        self.chunk.setSuffix(" MB")
        self.min_mb = QDoubleSpinBox()
        self.max_mb = QDoubleSpinBox()
        for s in (self.min_mb, self.max_mb):
            s.setRange(0, 1_000_000)
            s.setDecimals(2)
            s.setSuffix(" MB")
            s.setSpecialValueText("no limit")
        self.excl = QPlainTextEdit()
        self.excl.setPlaceholderText("Thumbs.db\n*.tmp")
        scan = QGroupBox("Scanning")
        sl = QVBoxLayout(scan)
        for label, w in [("Parallel hash workers:", self.workers), ("Read chunk size:", self.chunk),
                         ("Skip files smaller than:", self.min_mb), ("Skip files larger than:", self.max_mb)]:
            r = QHBoxLayout()
            r.addWidget(QLabel(label))
            r.addStretch(1)
            r.addWidget(w)
            sl.addLayout(r)
        sl.addWidget(QLabel("Never list files or folders named (one pattern per line, * and ? allowed):"))
        sl.addWidget(self.excl, 1)
        algo = QLabel(f"Hash algorithm: <b>{ALGO}</b> (fixed — it is stored in the database so it can change later)")
        algo.setObjectName("dim")
        sl.addWidget(algo)

        # ── right column: planning + presets
        self.media = QComboBox()
        for k, v in media.PRESETS.items():
            self.media.addItem(f"{k}   ({v / 1e9:.1f} GB)", k)
        self.media.addItem("Custom size…", media.CUSTOM)
        self.custom = QDoubleSpinBox()
        self.custom.setRange(0.1, 2000)
        self.custom.setSuffix(" GB")
        self.media.currentIndexChanged.connect(lambda: self.custom.setEnabled(self.media.currentData() == media.CUSTOM))
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 20)
        self.margin.setSingleStep(0.5)
        self.margin.setSuffix(" %")
        self.out = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.chk_burned = QCheckBox("Skip files already on a burned disc")
        self.chk_staged = QCheckBox("Skip files already staged for a disc")
        plan = QGroupBox("Planning defaults")
        pl = QVBoxLayout(plan)
        r = QHBoxLayout()
        r.addWidget(QLabel("Disc:"))
        r.addWidget(self.media)
        r.addWidget(self.custom)
        r.addStretch(1)
        r.addWidget(QLabel("Safety margin:"))
        r.addWidget(self.margin)
        pl.addLayout(r)
        r = QHBoxLayout()
        r.addWidget(QLabel("Output folder:"))
        r.addWidget(self.out, 1)
        r.addWidget(browse)
        pl.addLayout(r)
        pl.addWidget(self.chk_burned)
        pl.addWidget(self.chk_staged)

        self.presets = QPlainTextEdit()
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(lambda: self.presets.setPlainText(presets_to_text(PRESETS)))
        pres = QGroupBox("File-type presets")
        pr = QVBoxLayout(pres)
        note = QLabel("One per line:  Name = *.ext, *.ext   (same style as FolderSync). They fill the Presets "
                      "dropdowns on the Scan and Burn Set tabs. “All Files” and “Other” are built in.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        pr.addWidget(note)
        pr.addWidget(self.presets, 1)
        pr.addWidget(reset)

        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(scan, 1)
        right.addWidget(plan)
        right.addWidget(pres, 1)
        cols = QHBoxLayout()
        cols.setSpacing(14)
        lw, rw = QWidget(), QWidget()
        lw.setLayout(left)
        rw.setLayout(right)
        for w in (lw, rw):
            w.layout().setContentsMargins(0, 0, 0, 0)
        cols.addWidget(lw, 1)
        cols.addWidget(rw, 1)

        save = QPushButton("Save")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btns = QHBoxLayout()
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(save)
        lay = QVBoxLayout(self)
        lay.addLayout(cols, 1)
        lay.addLayout(btns)
        self._load()

    # ── values <-> widgets ────────────────────────────────────────────────────

    def _load(self) -> None:
        c = self.cfg
        self.workers.setValue(int(c.get("workers", 4)))
        self.chunk.setValue(int(c.get("chunk_mb", 4)))
        self.min_mb.setValue(c.get("min_size", 0) / MB)
        self.max_mb.setValue(c.get("max_size", 0) / MB)
        self.excl.setPlainText("\n".join(c.get("exclusions", [])))
        self.media.setCurrentIndex(max(self.media.findData(c.get("media", "BD-25")), 0))
        self.custom.setValue(float(c.get("custom_gb", 25.0)))
        self.custom.setEnabled(self.media.currentData() == media.CUSTOM)
        self.margin.setValue(float(c.get("margin_pct", 2.0)))
        self.out.setText(c.get("output_dir", ""))
        self.chk_burned.setChecked(bool(c.get("exclude_burned", True)))
        self.chk_staged.setChecked(bool(c.get("reserve_staged", True)))
        self.presets.setPlainText(presets_to_text(c.get("presets") or PRESETS))

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Default output folder", self.out.text())
        if d:
            self.out.setText(d)

    def _save(self) -> None:
        try:
            presets = text_to_presets(self.presets.toPlainText())
        except ValueError as ex:
            QMessageBox.warning(self, "File-type presets", str(ex))
            return
        lo, hi = self.min_mb.value(), self.max_mb.value()
        if hi and lo >= hi:
            QMessageBox.warning(self, "Size filters", "“Skip files smaller than” must be less than “larger than”.")
            return
        self.cfg.update(
            workers=self.workers.value(), chunk_mb=self.chunk.value(), min_size=int(lo * MB), max_size=int(hi * MB),
            exclusions=[l.strip() for l in self.excl.toPlainText().splitlines() if l.strip()],
            media=self.media.currentData(), custom_gb=self.custom.value(), margin_pct=self.margin.value(),
            output_dir=self.out.text().strip(), exclude_burned=self.chk_burned.isChecked(),
            reserve_staged=self.chk_staged.isChecked(), presets=copy.deepcopy(presets))
        self.accept()
