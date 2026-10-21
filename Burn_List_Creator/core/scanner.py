"""Qt-free incremental scan + hash engine.

One DB writer (the thread that calls scan()); hashing happens in a thread pool and
results come back through futures. Cancel is a threading.Event; the DB is committed
every BATCH results, so a cancel always leaves it consistent.
"""
import datetime
import fnmatch
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass

from . import db
from .hasher import CHUNK, Cancelled, hash_file
from .paths import long_path

BATCH = 500


@dataclass
class Progress:
    root: str = ""
    files_total: int = 0        # every file seen in the walk
    files_done: int = 0         # unchanged (skipped) + hashed so far
    bytes_total: int = 0        # bytes that actually need hashing
    bytes_done: int = 0         # plain ints: do NOT carry through pyqtSignal(int) (2 GB overflow)
    mbps: float = 0.0
    eta_s: float = 0.0
    current: str = ""
    errors: int = 0
    phase: str = "walking"      # walking | hashing | finishing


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
        self.min_size = int(settings.get("min_size", 0))
        self.max_size = int(settings.get("max_size", 0))
        self.progress_cb = progress_cb
        self.cancel = cancel or threading.Event()
        self._lock = threading.Lock()
        self._bytes = 0
        self._current = ""
        self._errors: list[tuple] = []          # (root_id, relpath, message)

    # ── public ────────────────────────────────────────────────────────────────

    def scan(self, root_ids=None) -> ScanResult:
        conn = db.connect(self.db_path)
        try:
            return self._scan(conn, root_ids)
        finally:
            conn.close()

    # ── walking ───────────────────────────────────────────────────────────────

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
                                st = e.stat(follow_symlinks=False)
                                if st.st_size < self.min_size:
                                    continue
                                if self.max_size and st.st_size > self.max_size:
                                    continue
                                entries.append((rel, st.st_size, st.st_mtime_ns))
                        except OSError as ex:
                            self._errors.append((root_id, rel, str(ex)))
            except OSError as ex:
                self._errors.append((root_id, rel_dir or ".", str(ex)))
                failed.append(rel_dir)
        return entries, failed

    # ── per-scan state ────────────────────────────────────────────────────────

    def _add_bytes(self, n: int) -> None:
        with self._lock:
            self._bytes += n

    def _job(self, root_path: str, relpath: str) -> str:
        self._current = relpath
        return hash_file(os.path.join(root_path, relpath), chunk=self.chunk,
                         cancel=self.cancel, on_bytes=self._add_bytes)

    def _emit(self, prog: Progress, t0: float, force=False) -> None:
        if not self.progress_cb:
            return
        now = time.monotonic()
        if not force and now - getattr(self, "_last_emit", 0) < 0.2:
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
        offline = []
        prog = Progress()
        t0 = time.monotonic()

        for root in roots:
            if self.cancel.is_set():
                break
            rid, rpath = root["id"], root["path"]
            prog.root = root["label"] or rpath
            if not os.path.isdir(long_path(rpath)):
                offline.append(rpath)             # unplugged drive: leave its rows alone
                continue

            prog.phase = "walking"
            self._emit(prog, t0, force=True)
            entries, failed_dirs = self._walk(rid, rpath)
            if self.cancel.is_set():
                break

            existing = {r["relpath"]: r for r in conn.execute(
                "SELECT id, relpath, size, mtime_ns, hash FROM files WHERE root_id = ?", (rid,))}
            unchanged, todo = [], []
            for rel, size, mtime in entries:
                row = existing.get(rel)
                if row and row["hash"] and row["size"] == size and row["mtime_ns"] == mtime:
                    unchanged.append(row["id"])
                else:
                    todo.append((rel, size, mtime, row["id"] if row else None))

            res.files_seen += len(entries)
            prog.files_total += len(entries)
            prog.bytes_total += sum(t[1] for t in todo)

            for i in range(0, len(unchanged), BATCH):          # touch last_seen, no hashing
                conn.executemany("UPDATE files SET last_seen=?, missing=0 WHERE id=?",
                                 [(scan_id, fid) for fid in unchanged[i:i + BATCH]])
            conn.commit()
            prog.files_done += len(unchanged)

            prog.phase = "hashing"
            self._hash_phase(conn, scan_id, rid, rpath, todo, prog, t0, res)

            if self.cancel.is_set():
                break
            self._mark_missing(conn, scan_id, rid, failed_dirs)   # only after a complete scan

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

    def _hash_phase(self, conn, scan_id, rid, rpath, todo, prog, t0, res) -> None:
        pending: dict = {}
        it = iter(todo)
        since_commit = 0

        def submit_more(pool):
            while len(pending) < self.workers * 2 and not self.cancel.is_set():
                item = next(it, None)
                if item is None:
                    return
                pending[pool.submit(self._job, rpath, item[0])] = item

        with ThreadPoolExecutor(self.workers) as pool:
            submit_more(pool)
            while pending:
                done, _ = wait(pending, timeout=0.25, return_when=FIRST_COMPLETED)
                for fut in done:
                    rel, size, mtime, fid = pending.pop(fut)
                    try:
                        digest = fut.result()
                    except Cancelled:
                        continue
                    except OSError as ex:
                        self._errors.append((rid, rel, str(ex)))
                        if fid:                                   # still exists: don't call it missing
                            conn.execute("UPDATE files SET last_seen=?, missing=0 WHERE id=?", (scan_id, fid))
                        prog.files_done += 1
                        continue
                    if fid:
                        conn.execute("""UPDATE files SET size=?, mtime_ns=?, hash=?, hashed_at=?,
                                        last_seen=?, missing=0 WHERE id=?""",
                                     (size, mtime, digest, _now(), scan_id, fid))
                    else:
                        conn.execute("""INSERT INTO files(root_id, relpath, size, mtime_ns, hash,
                                        hashed_at, last_seen) VALUES (?,?,?,?,?,?,?)""",
                                     (rid, rel, size, mtime, digest, _now(), scan_id))
                    res.files_hashed += 1
                    res.bytes_hashed += size
                    prog.files_done += 1
                    since_commit += 1
                    if since_commit >= BATCH:
                        conn.commit()
                        since_commit = 0
                submit_more(pool)
                self._emit(prog, t0)
        conn.commit()

    def _mark_missing(self, conn, scan_id, rid, failed_dirs) -> None:
        """Rows this scan didn't see -> missing=1, except under directories we couldn't read."""
        prefixes = tuple(d + os.sep for d in failed_dirs if d) if failed_dirs else ()
        unreadable_root = "" in failed_dirs
        if unreadable_root:
            return
        ids = [r["id"] for r in conn.execute(
            "SELECT id, relpath FROM files WHERE root_id=? AND missing=0 AND last_seen<>?",
            (rid, scan_id)) if not (prefixes and r["relpath"].startswith(prefixes))]
        for i in range(0, len(ids), BATCH):
            conn.executemany("UPDATE files SET missing=1 WHERE id=?", [(x,) for x in ids[i:i + BATCH]])
        conn.commit()
