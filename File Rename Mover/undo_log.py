"""
The record of the last run, kept next to the EXE so it can be undone.

Every move is written down the moment it is complete, so a run that is
interrupted (or an app that crashes) still leaves an exact record of what
has moved so far. A new run replaces the record of the one before it.
"""

from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from json_files import read_json_object, write_json_atomic

FILE_NAME = "Filemove_last_run.json"


class UndoLog:
    """
    The moves of the last run: where each file came from and where it went.

    The data is a plain JSON object::

        {"when": "2026-12-13 14:02:11", "source_folder": "...", "dest_folder": "...",
         "moves": [{"from": "C:\\\\From\\\\a.png", "to": "D:\\\\To\\\\Base_000001.png"}, ...],
         "created_dirs": ["D:\\\\To\\\\2026", "D:\\\\To\\\\2026\\\\01"]}

    ``moves`` is in the order the files moved; undo goes back through it in
    reverse. ``created_dirs`` are the folders the run made, so undo can take
    away the ones it leaves empty.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._data: Dict = {}
        self.load_warning: Optional[str] = None
        self._read()

    # ── reading ──────────────────────────────────────────────────────────────

    def _read(self) -> None:
        data, kept_as, damaged = read_json_object(self.path)
        if data is None:
            self._data = {}
            if damaged:
                self.load_warning = (
                    f"The record of the last run could not be read, so there is nothing to undo."
                    + (f"\nThe damaged file was kept as:\n{kept_as}" if kept_as else "")
                )
            return
        moves = data.get("moves")
        if not isinstance(moves, list):
            moves = []
        self._data = {
            "when": str(data.get("when", "")),
            "source_folder": str(data.get("source_folder", "")),
            "dest_folder": str(data.get("dest_folder", "")),
            "moves": [
                {"from": str(m.get("from", "")), "to": str(m.get("to", ""))}
                for m in moves if isinstance(m, dict) and m.get("from") and m.get("to")
            ],
            "created_dirs": [str(d) for d in data.get("created_dirs", []) if d],
        }

    @property
    def moves(self) -> List[Tuple[str, str]]:
        """(from, to) for every move of the last run, in the order they happened."""
        return [(m["from"], m["to"]) for m in self._data.get("moves", [])]

    @property
    def created_dirs(self) -> List[str]:
        return list(self._data.get("created_dirs", []))

    @property
    def when(self) -> str:
        return self._data.get("when", "")

    @property
    def source_folder(self) -> str:
        return self._data.get("source_folder", "")

    @property
    def dest_folder(self) -> str:
        return self._data.get("dest_folder", "")

    def __len__(self) -> int:
        return len(self._data.get("moves", []))

    def __bool__(self) -> bool:
        return len(self) > 0

    def describe(self) -> str:
        """One line for a tooltip or a question: what undo would put back."""
        if not self:
            return "There is no run to undo."
        count = len(self)
        return (
            f"Put back {count} file{'s' if count != 1 else ''} moved on {self.when} "
            f"from {self.source_folder} to {self.dest_folder}."
        )

    # ── writing ──────────────────────────────────────────────────────────────

    def _write(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        return write_json_atomic(self.path, self._data)

    def start(self, source_folder: str, dest_folder: str) -> None:
        """A new run begins: forget the run before it."""
        self._data = {
            "when": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source_folder": source_folder,
            "dest_folder": dest_folder,
            "moves": [],
            "created_dirs": [],
        }
        self._write()

    def add(self, source_path: str, dest_path: str) -> None:
        """One file has just finished moving: write it down at once."""
        self._data.setdefault("moves", []).append({"from": source_path, "to": dest_path})
        self._write()

    def add_dirs(self, dirs: List[str]) -> None:
        """Folders the run has just created (written with the next move)."""
        if dirs:
            known = self._data.setdefault("created_dirs", [])
            for d in dirs:
                if d not in known:
                    known.append(d)

    def keep_only(self, remaining: List[Tuple[str, str]]) -> None:
        """After an undo: the moves that could not be put back stay on record."""
        self._data["moves"] = [{"from": a, "to": b} for a, b in remaining]
        if remaining:
            self._write()
        else:
            self.clear()

    def clear(self) -> None:
        """Nothing left to undo: the record goes away."""
        self._data = {}
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            self._write()
