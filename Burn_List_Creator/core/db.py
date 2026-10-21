"""SQLite connection, schema, migrations (PRAGMA user_version) and queries."""
import datetime
import os
import sqlite3

MIN_SQLITE = (3, 25)          # window functions

SCHEMA_V1 = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO meta VALUES ('hash_algo', 'blake2b-256');

CREATE TABLE roots (
    id        INTEGER PRIMARY KEY,
    path      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    label     TEXT,
    priority  INTEGER NOT NULL DEFAULT 100,
    enabled   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE files (
    id         INTEGER PRIMARY KEY,
    root_id    INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
    relpath    TEXT NOT NULL,
    size       INTEGER NOT NULL,
    mtime_ns   INTEGER NOT NULL,
    hash       TEXT,
    hashed_at  TEXT,
    last_seen  INTEGER NOT NULL,
    missing    INTEGER NOT NULL DEFAULT 0,
    UNIQUE(root_id, relpath)
);
CREATE INDEX idx_files_hash ON files(hash);
CREATE INDEX idx_files_size ON files(size);

CREATE TABLE scans (
    id INTEGER PRIMARY KEY, started TEXT, finished TEXT,
    files_seen INTEGER, files_hashed INTEGER, bytes_hashed INTEGER, errors INTEGER
);

CREATE TABLE scan_errors (
    scan_id INTEGER, root_id INTEGER, relpath TEXT, message TEXT
);

CREATE TABLE discs (
    id INTEGER PRIMARY KEY, label TEXT NOT NULL, media TEXT, created TEXT,
    kind TEXT NOT NULL DEFAULT 'Archive',      -- disc set: Videos / Pictures / Documents / Archive ...
    status TEXT NOT NULL DEFAULT 'planned',
    verified_at TEXT, notes TEXT
);

CREATE TABLE disc_files (
    disc_id INTEGER REFERENCES discs(id) ON DELETE CASCADE,
    hash TEXT NOT NULL,
    file_id INTEGER REFERENCES files(id),
    size INTEGER NOT NULL,
    disc_path TEXT NOT NULL,
    PRIMARY KEY (disc_id, hash)
);
CREATE INDEX idx_disc_files_hash ON disc_files(hash);

CREATE TABLE keep_overrides (
    hash    TEXT PRIMARY KEY,
    file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE
);

CREATE VIEW file_ranked AS
SELECT f.*, r.priority AS root_priority, r.path AS root_path,
       ROW_NUMBER() OVER (
           PARTITION BY f.hash
           ORDER BY COALESCE(k.file_id = f.id, 0) DESC,
                    r.priority ASC, f.mtime_ns ASC, length(f.relpath) ASC, f.relpath ASC
       ) AS dup_rank,
       COUNT(*) OVER (PARTITION BY f.hash) AS copies
FROM files f
JOIN roots r ON r.id = f.root_id
LEFT JOIN keep_overrides k ON k.hash = f.hash
WHERE f.hash IS NOT NULL AND f.missing = 0 AND r.enabled = 1;
"""

SCHEMA_V2 = """
ALTER TABLE discs ADD COLUMN folder TEXT;      -- where the disc was staged (Open Folder button)
"""

MIGRATIONS = [SCHEMA_V1, SCHEMA_V2]      # index i upgrades user_version i -> i+1


def check_sqlite() -> None:
    if sqlite3.sqlite_version_info < MIN_SQLITE:
        raise RuntimeError(
            f"SQLite {sqlite3.sqlite_version} is too old; need >= "
            f"{'.'.join(map(str, MIN_SQLITE))} for window functions")


def connect(path) -> sqlite3.Connection:
    """Open (creating/migrating) the database. Connections are thread-affine: open one
    per thread that needs it."""
    check_sqlite()
    conn = sqlite3.connect(os.fspath(path), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for v in range(version, len(MIGRATIONS)):
        conn.executescript(MIGRATIONS[v])
        conn.execute(f"PRAGMA user_version = {v + 1}")
    conn.commit()


# ── roots ─────────────────────────────────────────────────────────────────────

def _norm(path) -> str:
    return os.path.normpath(os.path.abspath(os.fspath(path)))


def _inside(child: str, parent: str) -> bool:
    c, p = os.path.normcase(child), os.path.normcase(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def add_root(conn, path, label=None, priority=100, allow_overlap=False) -> int:
    """Add a scan root (or return the existing id). Nested roots would make a file
    look like a duplicate of itself, so they are refused unless allow_overlap."""
    path = _norm(path)
    row = conn.execute("SELECT id FROM roots WHERE path = ?", (path,)).fetchone()
    if row:
        return row["id"]
    if not allow_overlap:
        for r in conn.execute("SELECT path FROM roots"):
            if _inside(path, r["path"]) or _inside(r["path"], path):
                raise ValueError(f"{path} overlaps existing root {r['path']}")
    cur = conn.execute("INSERT INTO roots(path, label, priority) VALUES (?,?,?)",
                       (path, label or os.path.basename(path) or path, priority))
    conn.commit()
    return cur.lastrowid


def update_root(conn, root_id, **fields) -> None:
    """Edit label / priority / enabled."""
    allowed = {"label", "priority", "enabled"}
    if not fields or not set(fields) <= allowed:
        raise ValueError(f"can only edit {sorted(allowed)}")
    conn.execute(f"UPDATE roots SET {', '.join(k + '=?' for k in fields)} WHERE id=?",
                 (*fields.values(), root_id))
    conn.commit()


def set_priorities(conn, ordered_ids) -> None:
    """Renumber priorities 10, 20, 30... in the given order (first = preferred kept copy)."""
    conn.executemany("UPDATE roots SET priority=? WHERE id=?",
                     [((i + 1) * 10, rid) for i, rid in enumerate(ordered_ids)])
    conn.commit()


def remove_root(conn, root_id) -> None:
    """Forget a root and its file rows. Refused if any of its files are recorded on a disc
    (disc history must stay intact) - disable the root instead."""
    n = conn.execute("""SELECT COUNT(*) FROM disc_files df JOIN files f ON f.id = df.file_id
                        WHERE f.root_id = ?""", (root_id,)).fetchone()[0]
    if n:
        raise ValueError(f"{n} file(s) from this folder are recorded on discs; disable it instead of removing it")
    conn.execute("DELETE FROM roots WHERE id=?", (root_id,))
    conn.commit()


def root_stats(conn) -> dict:
    """root_id -> (files listed, still unhashed, bytes), ignoring missing files."""
    return {r["root_id"]: (r["n"], r["pending"], r["bytes"]) for r in conn.execute("""
        SELECT root_id, COUNT(*) AS n, COALESCE(SUM(hash IS NULL), 0) AS pending,
               COALESCE(SUM(size), 0) AS bytes
        FROM files WHERE missing = 0 GROUP BY root_id""")}


def list_roots(conn):
    return conn.execute("SELECT * FROM roots ORDER BY priority, id").fetchall()


# ── discs ─────────────────────────────────────────────────────────────────────

def list_discs(conn):
    return conn.execute("""
        SELECT d.*, COUNT(df.hash) AS files, COALESCE(SUM(df.size), 0) AS bytes
        FROM discs d LEFT JOIN disc_files df ON df.disc_id = d.id
        GROUP BY d.id ORDER BY d.id""").fetchall()


def set_disc_status(conn, disc_id, status) -> None:
    """planned -> staged -> burned -> verified (the user marks 'burned' by hand)."""
    if status not in ("planned", "staged", "burned", "verified"):
        raise ValueError(status)
    conn.execute("UPDATE discs SET status=? WHERE id=?", (status, disc_id))
    conn.commit()


def mark_verified(conn, disc_id) -> None:
    """A burned disc whose contents re-hashed clean: status -> verified, verified_at stamped."""
    cur = conn.execute("UPDATE discs SET status='verified', verified_at=? WHERE id=?",
                       (datetime.datetime.now().isoformat(timespec="seconds"), disc_id))
    if cur.rowcount == 0:
        raise ValueError(f"no disc {disc_id}")
    conn.commit()


def delete_disc(conn, disc_id) -> None:
    """Drop a planned/staged disc (releases its files for the next plan). Burned discs are history."""
    row = conn.execute("SELECT status FROM discs WHERE id=?", (disc_id,)).fetchone()
    if row is None or row["status"] in ("burned", "verified"):
        raise ValueError("only planned or staged discs can be deleted")
    conn.execute("DELETE FROM discs WHERE id=?", (disc_id,))
    conn.commit()


# ── queries ───────────────────────────────────────────────────────────────────

def summary(conn) -> dict:
    """Tiles for the Duplicates tab: total files, unique hashes, duplicates, bytes reclaimable."""
    row = conn.execute("""
        SELECT COUNT(*) AS total,
               COALESCE(SUM(dup_rank = 1), 0) AS unique_hashes,
               COALESCE(SUM(CASE WHEN dup_rank > 1 THEN size END), 0) AS reclaimable
        FROM file_ranked""").fetchone()
    return {"total_files": row["total"], "unique_hashes": row["unique_hashes"],
            "duplicate_files": row["total"] - row["unique_hashes"],
            "reclaimable_bytes": row["reclaimable"]}


def _like(text: str) -> str:
    esc = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")      # LIKE ... ESCAPE '\'
    return f"%{esc}%"


def duplicate_groups(conn, text=None, limit=None):
    """One row per hash with more than one copy, largest reclaimable first. `text` keeps only
    groups where any copy's path (or the hash) contains it; `kept_*` describe the kept copy."""
    where, args = "", []
    if text:
        where = r"""AND hash IN (SELECT hash FROM file_ranked
                                 WHERE relpath LIKE ? ESCAPE '\' OR root_path LIKE ? ESCAPE '\' OR hash LIKE ? ESCAPE '\')"""
        args = [_like(text)] * 3
    sql = f"""SELECT hash, size, copies, size * (copies - 1) AS reclaimable,
                     relpath AS kept_relpath, root_path AS kept_root
              FROM file_ranked WHERE dup_rank = 1 AND copies > 1 {where}
              ORDER BY reclaimable DESC, hash"""
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return conn.execute(sql, args).fetchall()


def group_members(conn, hash_):
    """Every present copy of a hash, kept one first; is_override = the user picked it."""
    return conn.execute("""
        SELECT f.id, f.root_path, f.relpath, f.size, f.mtime_ns, f.dup_rank, f.root_id,
               ro.label AS root_label, COALESCE(k.file_id = f.id, 0) AS is_override
        FROM file_ranked f JOIN roots ro ON ro.id = f.root_id
        LEFT JOIN keep_overrides k ON k.hash = f.hash
        WHERE f.hash = ? ORDER BY f.dup_rank""", (hash_,)).fetchall()


def disc_file_list(conn, disc_id):
    """What is (planned to be) on a disc: flat disc name, size, source path."""
    return conn.execute("""
        SELECT df.disc_path, df.size, df.hash, r.path AS root_path, f.relpath
        FROM disc_files df LEFT JOIN files f ON f.id = df.file_id LEFT JOIN roots r ON r.id = f.root_id
        WHERE df.disc_id = ? ORDER BY lower(df.disc_path)""", (disc_id,)).fetchall()


def clear_keep_override(conn, hash_) -> None:
    conn.execute("DELETE FROM keep_overrides WHERE hash = ?", (hash_,))
    conn.commit()


def set_keep_override(conn, hash_, file_id) -> None:
    conn.execute("INSERT OR REPLACE INTO keep_overrides(hash, file_id) VALUES (?,?)",
                 (hash_, file_id))
    conn.commit()
