"""SQLite hash cache for FolderSync's "Verify content (hash)" option.

The database always lives in the same folder as the EXE (or next to the
source files when running from source) so it is easy to find.
A cached hash is reused only when the file's size and mtime_ns are unchanged.
The cache is disposable: delete the .db file at any time and it is rebuilt.
"""

import os
import sqlite3
import sys
from pathlib import Path

DB_NAME = "FolderSync_hashes.db"
_SCHEMA_VERSION = 1


def default_db_path() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return base / DB_NAME


class HashCache:
    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path else default_db_path()
        self._conn = self._open()
        self.hits = 0
        self.misses = 0
        self._pending = 0

    def _open(self) -> sqlite3.Connection:
        try:
            return self._init(sqlite3.connect(str(self.db_path)))
        except sqlite3.DatabaseError:
            # Corrupt or unreadable cache: it is only a cache, so start fresh.
            try:
                os.remove(self.db_path)
            except OSError:
                pass
            return self._init(sqlite3.connect(str(self.db_path)))

    @staticmethod
    def _init(conn: sqlite3.Connection) -> sqlite3.Connection:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        if conn.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION:
            conn.execute("DROP TABLE IF EXISTS file_hash")
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS file_hash (
                   path     TEXT    NOT NULL COLLATE NOCASE PRIMARY KEY,
                   size     INTEGER NOT NULL,
                   mtime_ns INTEGER NOT NULL,
                   hash     TEXT    NOT NULL
               ) WITHOUT ROWID"""
        )
        conn.commit()
        return conn

    def get(self, path: str, size: int, mtime_ns: int) -> str | None:
        row = self._conn.execute(
            "SELECT size, mtime_ns, hash FROM file_hash WHERE path = ?", (os.path.normpath(path),)
        ).fetchone()
        if row and row[0] == size and row[1] == mtime_ns:
            self.hits += 1
            return row[2]
        self.misses += 1
        return None

    def put(self, path: str, size: int, mtime_ns: int, digest: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO file_hash (path, size, mtime_ns, hash) VALUES (?, ?, ?, ?)",
            (os.path.normpath(path), size, mtime_ns, digest),
        )
        self._pending += 1
        if self._pending >= 200:
            self._conn.commit()
            self._pending = 0

    def close(self) -> None:
        try:
            self._conn.commit()
            self._conn.close()
        except sqlite3.Error:
            pass
