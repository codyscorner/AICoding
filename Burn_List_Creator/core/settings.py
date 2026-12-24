"""settings.json next to the EXE, merged over defaults."""
import json
from pathlib import Path

from .filetypes import PRESETS

DEFAULTS = {
    "workers": 4,
    "chunk_mb": 4,
    "exclusions": ["Thumbs.db", "desktop.ini", "$RECYCLE.BIN", "System Volume Information", "*.tmp"],
    "presets": PRESETS,   # editable: name -> comma-separated wildcards
    "scan_mask": "",        # GUI scan-tab file mask text (blank = all files)
    "scan_include": [],     # only list/hash these presets or masks; [] = everything
    "min_size": 0,          # bytes, 0 = no minimum
    "max_size": 0,          # bytes, 0 = no maximum
    "margin_pct": 2.0,
    "media": "BD-25",
    "output_dir": "",
    "exclude_burned": True,
}


def load(path: Path) -> dict:
    data = dict(DEFAULTS)
    try:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return data


def save(path: Path, data: dict) -> None:
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
