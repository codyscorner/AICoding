"""Qt-free two-pass scan engine.

Pass 1 (inventory): walk every root and write ONE row per full path into `files`
(hash NULL for new/changed files). UNIQUE(root_id, relpath) means a path can only ever
be listed once. Pass 2 (hashing): walk the list of rows whose hash is NULL, one file at
a time (thread pool), and fill the hash in. The DB is the work queue, so a cancelled or
crashed scan loses nothing: the next scan re-walks cheaply and hashes only what is left.

One DB writer (the thread that calls scan()); cancel is a threading.Event; commits happen
every BATCH rows, so the DB is always consistent.
"""
import datetime
import fnmatch
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

from . import db
from .filetypes import Matcher
from .hasher import CHUNK, Cancelled, hash_file
from .paths import long_path

BATCH = 500
_INT64_MIN, _INT64_MAX = -(2 ** 63), 2 ** 63 - 1


def _db_ns(ns: int):
    """The timestamp as SQLite can store it, or None if it can't. Windows allows dates up to the year
    ~30800 (and from 1601) but SQLite integers stop at 2262: a photo with a junk 'max' timestamp used to
    crash the whole scan. None means "junk date": _inventory substitutes the current date."""
    return ns if _INT64_MIN <= ns <= _INT64_MAX else None


@dataclass
class Progress:
    root: str = ""
    files_total: int = 0        # every file listed in pass 1
    files_done: int = 0         # already hashed (unchanged) + hashed this run
    bytes_total: int = 0        # bytes that actually need hashing
    bytes_done: int = 0         # plain ints: do NOT carry through pyqtSignal(int) (2 GB overflow)
    mbps: float = 0.0
    eta_s: float = 0.0
    current: str = ""
    errors: int = 0
    phase: str = "listing"      # listing | hashing | finishing


@dataclass
class ScanResult:
    scan_id: int = 0
    files_seen: int = 0
    files_hashed: int = 0
    bytes_hashed: int = 0
    errors: int = 0
    cancelled: bool = False
    offline_roots: tuple = ()


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


class Scanner:
    def __init__(self, db_path, settings: dict, progress_cb=None, cancel: threading.Event | None = None):
        self.db_path = db_path
        self.workers = max(1, int(settings.get("workers", 4)))
        self.chunk = max(64 * 1024, int(settings.get("chunk_mb", 4) * 1024 * 1024) or CHUNK)
        self.exclusions = [p.lower() for p in settings.get("exclusions", []) if p.strip()]
        self.matcher = Matcher(settings.get("scan_include") or [], settings.get("presets"))
        self.min_size = int(settings.get("min_size", 0))
        self.max_size = int(settings.get("max_size", 0))
        self.progress_cb = progress_cb
        self.cancel = cancel or threading.Event()
        self._lock = threading.Lock()
        self._bytes = 0
        self._current = ""
        self._errors: list[tuple] = []          # (root_id, relpath, message)
        self._last_emit = 0.0
        self._walk_ctx = None

    # ── public ────────────────────────────────────────────────────────────────

    def scan(self, root_ids=None) -> ScanResult:
        conn = db.connect(self.db_path)
        try:
            return self._scan(conn, root_ids)
        finally:
            conn.close()

    # ── pass 1: walking + inventory ───────────────────────────────────────────

    def _excluded(self, name: str) -> bool:
        n = name.lower()
        return any(fnmatch.fnmatchcase(n, pat) for pat in self.exclusions)

    def _walk(self, root_id: int, root_path: str):
        """-> (entries, failed_dirs). entries = [(relpath, size, mtime_ns)]."""
        entries, failed = [], []
        stack = [""]
        while stack and not self.cancel.is_set():
            rel_dir = stack.pop()
            full_dir = os.path.join(root_path, rel_dir) if rel_dir else root_path
            try:
                with os.scandir(long_path(full_dir)) as it:
                    for e in it:
                        if self._excluded(e.name):
                            continue
                        rel = os.path.join(rel_dir, e.name) if rel_dir else e.name
                        try:
                            is_junction = getattr(e, "is_junction", None)
                            if e.is_symlink() or (is_junction and is_junction()):
                                continue                      # never follow links (loops)
                            if e.is_dir(follow_symlinks=False):
                                stack.append(rel)
                            elif e.is_file(follow_symlinks=False):
                                if not self.matcher(e.name):          # file-type mask
                                    continue
                                st = e.stat(follow_symlinks=False)
                                if st.st_size < self.min_size:
                                    continue
                                if self.max_size and st.st_size > self.max_size:
                                    continue
                                entries.append((rel, st.st_size, _db_ns(st.st_mtime_ns)))
                                if self._walk_ctx and len(entries) % 1000 == 0:      # live count while listing
                                    prog, t0, base = self._walk_ctx
                                    prog.files_total, self._current = base + len(entries), rel
                                    self._emit(prog, t0)
                        except OSError as ex:
                            self._errors.append((root_id, rel, str(ex)))
            except OSError as ex:
                self._errors.append((root_id, rel_dir or ".", str(ex)))
                failed.append(rel_dir)
        return entries, failed

    def _inventory(self, conn, scan_id, rid, entries) -> None:
        """One row per path. New -> insert (hash NULL). Unchanged -> touch last_seen, keep hash.
        Changed (size/mtime differ) -> drop the now-stale hash so pass 2 redoes it.
        A file whose real timestamp SQLite can't store (mtime None) is stored with the date it was first
        listed; afterwards it counts as unchanged while its size is unchanged (writing a file resets its
        timestamp, so a still-junk date means untouched) - otherwise it would be re-hashed every scan."""
        existing = {r["relpath"]: r for r in conn.execute(
            "SELECT id, relpath, size, mtime_ns FROM files WHERE root_id = ?", (rid,))}
        new, touch, changed = [], [], []
        now_ns = time.time_ns()
        for rel, size, mtime in entries:
            row = existing.get(rel)
            stored = now_ns if mtime is None else mtime
            if row is None:
                new.append((rid, rel, size, stored, scan_id))
            elif row["size"] == size and (mtime is None or row["mtime_ns"] == mtime):
                touch.append((scan_id, row["id"]))
            else:
                changed.append((size, stored, scan_id, row["id"]))
        for i in range(0, len(new), BATCH):
            conn.executemany("INSERT INTO files(root_id, relpath, size, mtime_ns, last_seen) VALUES (?,?,?,?,?)",
                             new[i:i + BATCH])
        for i in range(0, len(touch), BATCH):
            conn.executemany("UPDATE files SET last_seen=?, missing=0 WHERE id=?", touch[i:i + BATCH])
        for i in range(0, len(changed), BATCH):
            conn.executemany("""UPDATE files SET size=?, mtime_ns=?, hash=NULL, hashed_at=NULL,
                                last_seen=?, missing=0 WHERE id=?""", changed[i:i + BATCH])
        conn.commit()

    def _mark_missing(self, conn, scan_id, rid, failed_dirs) -> None:
        """Rows pass 1 didn't see -> missing=1, except under directories we couldn't read.
        Only called after a complete walk of a reachable root."""
        if "" in failed_dirs:                      # the root itself was unreadable
            return
        prefixes = tuple(d + os.sep for d in failed_dirs)
        ids = [r["id"] for r in conn.execute(
            "SELECT id, relpath FROM files WHERE root_id=? AND missing=0 AND last_seen<>?", (rid, scan_id))
            if not (prefixes and r["relpath"].startswith(prefixes))]
        for i in range(0, len(ids), BATCH):
            conn.executemany("UPDATE files SET missing=1 WHERE id=?", [(x,) for x in ids[i:i + BATCH]])
        conn.commit()

    # ── progress ──────────────────────────────────────────────────────────────

    def _add_bytes(self, n: int) -> None:
        with self._lock:
            self._bytes += n

    def _emit(self, prog: Progress, t0: float, force=False) -> None:
        if not self.progress_cb:
            return
        now = time.monotonic()
        if not force and now - self._last_emit < 0.2:
            return
        self._last_emit = now
        with self._lock:
            prog.bytes_done = self._bytes
        elapsed = max(now - t0, 1e-6)
        prog.mbps = prog.bytes_done / elapsed / 1e6
        left = max(prog.bytes_total - prog.bytes_done, 0)
        prog.eta_s = left / (prog.bytes_done / elapsed) if prog.bytes_done else 0.0
        prog.current = self._current
        prog.errors = len(self._errors)
        self.progress_cb(prog)

    # ── main ──────────────────────────────────────────────────────────────────

    def _scan(self, conn, root_ids) -> ScanResult:
        roots = [r for r in db.list_roots(conn) if r["enabled"] and (root_ids is None or r["id"] in root_ids)]
        scan_id = conn.execute("INSERT INTO scans(started) VALUES (?)", (_now(),)).lastrowid
        conn.commit()
        res = ScanResult(scan_id=scan_id)
        self._bytes, self._current, self._errors = 0, "", []
        offline, listed = [], []
        prog = Progress()
        t0 = time.monotonic()

        # pass 1: list every path of every reachable root
        for root in roots:
            if self.cancel.is_set():
                break
            rid, rpath = root["id"], root["path"]
            prog.root = root["label"] or rpath
            if not os.path.isdir(long_path(rpath)):
                offline.append(rpath)             # unplugged drive: leave its rows alone
                continue
            self._emit(prog, t0, force=True)
            base = prog.files_total
            self._walk_ctx = (prog, t0, base)
            entries, failed_dirs = self._walk(rid, rpath)
            self._walk_ctx = None
            if self.cancel.is_set():
                break
            self._inventory(conn, scan_id, rid, entries)
            self._mark_missing(conn, scan_id, rid, failed_dirs)
            res.files_seen += len(entries)
            prog.files_total = base + len(entries)
            listed.append(rid)

        # pass 2: hash what is still NULL, one listed file at a time
        if not self.cancel.is_set() and listed:
            marks = ",".join("?" * len(listed))
            pending = conn.execute(f"""
                SELECT f.id, f.root_id, f.relpath, f.size, r.path AS root_path
                FROM files f JOIN roots r ON r.id = f.root_id
                WHERE f.hash IS NULL AND f.missing = 0 AND f.root_id IN ({marks})
                ORDER BY f.root_id, f.relpath""", listed).fetchall()
            prog.phase = "hashing"
            prog.bytes_total = sum(p["size"] for p in pending)
            prog.files_done = prog.files_total - len(pending)
            self._hash_phase(conn, pending, prog, t0, res)

        res.cancelled = self.cancel.is_set()
        res.offline_roots = tuple(offline)
        res.errors = len(self._errors)
        conn.executemany("INSERT INTO scan_errors VALUES (?,?,?,?)",
                         [(scan_id, rid, rel, msg) for rid, rel, msg in self._errors])
        conn.execute("""UPDATE scans SET finished=?, files_seen=?, files_hashed=?,
                        bytes_hashed=?, errors=? WHERE id=?""",
                     (_now(), res.files_seen, res.files_hashed, res.bytes_hashed, res.errors, scan_id))
        conn.commit()
        prog.phase = "finishing"
        self._emit(prog, t0, force=True)
        return res

    def _job(self, root_path: str, relpath: str) -> str:
        self._current = relpath
        return hash_file(os.path.join(root_path, relpath), chunk=self.chunk,
                         cancel=self.cancel, on_bytes=self._add_bytes)

    def _hash_phase(self, conn, pending_rows, prog, t0, res) -> None:
        inflight: dict = {}
        it = iter(pending_rows)
        since_commit = 0

        def submit_more(pool):
            while len(inflight) < self.workers * 2 and not self.cancel.is_set():
                row = next(it, None)
                if row is None:
                    return
                inflight[pool.submit(self._job, row["root_path"], row["relpath"])] = row

        with ThreadPoolExecutor(self.workers) as pool:
            submit_more(pool)
            while inflight:
                done, _ = wait(inflight, timeout=0.25, return_when=FIRST_COMPLETED)
                for fut in done:
                    row = inflight.pop(fut)
                    try:
                        digest = fut.result()
                    except Cancelled:
                        continue
                    except OSError as ex:                     # row stays hash NULL; retried next scan
                        self._errors.append((row["root_id"], row["relpath"], str(ex)))
                        prog.files_done += 1
                        continue
                    conn.execute("UPDATE files SET hash=?, hashed_at=? WHERE id=?", (digest, _now(), row["id"]))
                    res.files_hashed += 1
                    res.bytes_hashed += row["size"]
                    prog.files_done += 1
                    since_commit += 1
                    if since_commit >= BATCH:
                        conn.commit()
                        since_commit = 0
                submit_more(pool)
                self._emit(prog, t0)
        conn.commit()
