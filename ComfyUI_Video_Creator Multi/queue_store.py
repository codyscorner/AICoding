"""The queue on disk (SQLite), so that closing the app or a crash loses no videos.

One small file next to the settings holds every run that hasn't finished: being
rendered, waiting, or set aside from last time. It is written each time one of
those changes, not on exit, because a crash has no exit.

The file stays locked while the app is open. A second copy of the app from the
same folder can't load the same queue and render everything twice; it works,
but its own queue isn't saved. Windows drops the lock when a program ends in
any way, so a crash leaves nothing to clean up.
"""

import dataclasses
import json
import sqlite3
import time
from pathlib import Path

from run_worker import RunRequest
from workflow_tools import ValueField

QUEUE_FILE = "video_creator_queue.db"

# What a saved run was doing
RENDERING, WAITING, ASIDE = "rendering", "waiting", "aside"

_PATHS = ("workflow_path", "source_path", "output_dir_override", "thumb_path")
_PAIRS = ("prompts", "lora_edits")                # keyed by (node id, input name), which JSON has no keys for
_DAMAGED = (sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_CORRUPT)


def encode(req: RunRequest) -> str:
    d = {f.name: getattr(req, f.name) for f in dataclasses.fields(req)}
    for name in _PATHS:
        d[name] = None if d[name] is None else str(d[name])
    for name in _PAIRS:
        d[name] = [[node, key, value] for (node, key), value in d[name].items()]
    if d["length_field"] is not None:
        d["length_field"] = dataclasses.asdict(d["length_field"])
    return json.dumps(d)


def decode(text: str) -> RunRequest:
    """Fields this version doesn't know are left out, and missing ones get
    their default, so a queue saved by another version still loads."""
    saved = json.loads(text)
    d = {f.name: saved[f.name] for f in dataclasses.fields(RunRequest) if f.name in saved}
    for name in _PATHS:
        if d.get(name) is not None:
            d[name] = Path(d[name])
    for name in _PAIRS:
        d[name] = {(node, key): value for node, key, value in d.get(name) or []}
    if d.get("length_field") is not None:
        d["length_field"] = ValueField(**d["length_field"])
    return RunRequest(**d)


class QueueStore:
    """Used from the GUI thread only. Nothing here raises: a queue that can't
    be saved must not stop the videos. `problem` says why it isn't saved."""

    def __init__(self, path: Path):
        self.path = path
        self.problem = ""
        self.notes: list[str] = []                  # what loading ran into, for the log
        self._db: sqlite3.Connection | None = None
        self._written: dict[str, tuple] = {}        # run id -> (position, state, restarts) as on disk

    def load(self) -> list[tuple[RunRequest, str]]:
        """Open the file and return what was left in it, in order."""
        try:
            try:
                return self._load()
            except sqlite3.DatabaseError as e:
                if getattr(e, "sqlite_errorcode", 0) not in _DAMAGED:
                    raise
                self.close()
                kept = self.path.with_name(f"{self.path.stem}_{time.strftime('%Y%m%d_%H%M%S')}.db.bak")
                self.path.replace(kept)
                self.notes.append(f"The saved queue was damaged and couldn't be read. It is kept as {kept.name}")
                return self._load()
        except (sqlite3.Error, OSError) as e:
            self.close()
            busy = getattr(e, "sqlite_errorcode", 0) == sqlite3.SQLITE_BUSY
            self.problem = "another copy of this app is open and is using the saved queue" if busy else str(e)
            return []

    def _load(self) -> list[tuple[RunRequest, str]]:
        db = self._db = sqlite3.connect(self.path, timeout=0, isolation_level=None)
        db.execute("PRAGMA locking_mode=EXCLUSIVE")
        db.execute("BEGIN EXCLUSIVE")               # taken here and kept until the app ends
        db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, position INTEGER, state TEXT, run TEXT)")
        db.execute("COMMIT")
        found, unreadable = [], 0
        for uid, position, state, text in db.execute("SELECT id, position, state, run FROM runs ORDER BY position"):
            try:
                req = decode(text)
            except (ValueError, TypeError, KeyError):
                unreadable += 1                     # stays in the file, another version may know it
                continue
            self._written[uid] = (position, state, req.restarts)
            found.append((req, state))
        if unreadable:
            self.notes.append(f"{unreadable} saved video{'s' if unreadable != 1 else ''} couldn't be read")
        return found

    def save(self, runs: list[tuple[RunRequest, str]]):
        """Make the file say exactly this. Only what changed is written, all
        of it or nothing."""
        if self._db is None:
            return
        reqs = {req.uid: req for req, _state in runs}
        now = {req.uid: (i, state, req.restarts) for i, (req, state) in enumerate(runs)}
        if now == self._written and not self.problem:
            return
        try:
            self._db.execute("BEGIN IMMEDIATE")
            for uid in self._written.keys() - now.keys():
                self._db.execute("DELETE FROM runs WHERE id = ?", (uid,))
            for uid, (position, state, restarts) in now.items():
                old = self._written.get(uid)
                if old is None or old[2] != restarts:
                    self._db.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?)",
                                     (uid, position, state, encode(reqs[uid])))
                elif old != (position, state, restarts):
                    self._db.execute("UPDATE runs SET position = ?, state = ? WHERE id = ?", (position, state, uid))
            self._db.execute("COMMIT")
        except (sqlite3.Error, TypeError, ValueError) as e:
            try:
                self._db.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            self.problem = str(e)
            return
        self._written, self.problem = now, ""

    def close(self):
        db, self._db = self._db, None
        self._written = {}
        if db is not None:
            db.close()
