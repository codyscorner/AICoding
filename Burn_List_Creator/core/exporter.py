"""Stage a planned disc: copy (hashing as it goes), write lists + manifests, mark it staged."""
import csv
import os
import shutil
import threading
import time
from dataclasses import dataclass, field

from .hasher import Cancelled, copy_and_hash, hash_file
from .paths import long_path

MANIFEST_NAME = "MANIFEST.csv"
MANIFEST_COLS = ["hash", "size", "disc_path", "original_name", "source_path"]


class ExportError(Exception):
    pass


@dataclass
class ExportProgress:
    disc: str = ""
    files_total: int = 0
    files_done: int = 0
    bytes_total: int = 0
    bytes_done: int = 0          # plain int: use pyqtSignal(object), never int
    mbps: float = 0.0
    eta_s: float = 0.0
    current: str = ""


@dataclass
class ExportResult:
    disc_id: int
    label: str
    folder: str = ""
    copied: int = 0
    resumed: int = 0             # already in the folder with the right hash
    bytes: int = 0
    failed: list = field(default_factory=list)      # [(disc_path, reason)]
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return not self.failed and not self.cancelled


def _write_csv(path, header, rows) -> None:
    with open(long_path(path), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def disc_rows(conn, disc_id):
    return conn.execute("""
        SELECT df.hash, df.size, df.disc_path, df.file_id, f.relpath, f.mtime_ns, r.path AS root_path
        FROM disc_files df JOIN files f ON f.id = df.file_id JOIN roots r ON r.id = f.root_id
        WHERE df.disc_id = ? ORDER BY lower(df.disc_path)""", (disc_id,)).fetchall()


def export_disc(conn, disc_id, out_dir, cancel: threading.Event | None = None, progress_cb=None,
                chunk=4 * 1024 * 1024) -> ExportResult:
    disc = conn.execute("SELECT * FROM discs WHERE id = ?", (disc_id,)).fetchone()
    if disc is None:
        raise ExportError(f"no disc {disc_id}")
    if disc["status"] in ("burned", "verified"):
        raise ExportError(f"disc {disc['label']} is already {disc['status']}")
    rows = disc_rows(conn, disc_id)
    if not rows:
        raise ExportError(f"disc {disc['label']} has no files")

    total = sum(r["size"] for r in rows)
    os.makedirs(long_path(out_dir), exist_ok=True)
    free = shutil.disk_usage(out_dir).free
    if free < total + 64 * 1024 * 1024:
        raise ExportError(f"not enough space on {os.path.splitdrive(str(out_dir))[0] or out_dir}: "
                          f"need {total / 1e9:.2f} GB, {free / 1e9:.2f} GB free")

    label = disc["label"]
    folder = os.path.join(out_dir, label)
    os.makedirs(long_path(folder), exist_ok=True)
    res = ExportResult(disc_id, label, folder)
    conn.execute("UPDATE discs SET folder=? WHERE id=?", (folder, disc_id))
    conn.commit()
    cancel = cancel or threading.Event()

    prog = ExportProgress(label, len(rows), 0, total)
    t0, state = time.monotonic(), {"last": 0.0}

    def emit(force=False):
        now = time.monotonic()
        if progress_cb is None or (not force and now - state["last"] < 0.2):
            return
        state["last"] = now
        el = max(now - t0, 1e-6)
        prog.mbps = prog.bytes_done / el / 1e6
        prog.eta_s = (total - prog.bytes_done) / (prog.bytes_done / el) if prog.bytes_done else 0.0
        progress_cb(prog)

    def on_bytes(n):
        prog.bytes_done += n
        emit()

    good = []
    for r in rows:
        if cancel.is_set():
            res.cancelled = True
            break
        prog.current = r["disc_path"]
        src = os.path.join(r["root_path"], r["relpath"])
        dst = os.path.join(folder, r["disc_path"])
        try:
            if os.path.exists(long_path(dst)) and os.path.getsize(long_path(dst)) == r["size"] \
                    and hash_file(dst, chunk, cancel) == r["hash"]:
                res.resumed += 1                                    # re-export after an interruption
                prog.bytes_done += r["size"]
                good.append(r)
            elif copy_and_hash(src, dst, chunk, cancel, on_bytes) == r["hash"]:
                os.utime(long_path(dst), ns=(r["mtime_ns"], r["mtime_ns"]))
                res.copied += 1
                good.append(r)
            else:
                os.remove(long_path(dst))
                res.failed.append((r["disc_path"], "source changed since the scan - rescan, then re-plan"))
        except Cancelled:
            res.cancelled = True
            break
        except FileNotFoundError:
            res.failed.append((r["disc_path"], "source file is missing"))
        except OSError as ex:
            res.failed.append((r["disc_path"], str(ex)))
        prog.files_done += 1
        emit()
    emit(force=True)
    res.bytes = sum(r["size"] for r in good)

    # lists + manifests describe exactly what made it into the folder
    manifest = [(r["hash"], r["size"], r["disc_path"], os.path.basename(r["relpath"]),
                 os.path.join(r["root_path"], r["relpath"])) for r in good]
    stem = os.path.join(out_dir, label)
    _write_csv(os.path.join(folder, MANIFEST_NAME), MANIFEST_COLS, manifest)        # on the disc itself
    _write_csv(stem + "_manifest.csv", MANIFEST_COLS, manifest)
    with open(long_path(stem + "_files.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(m[4] for m in manifest) + "\n")
    on_disc = {r["disc_path"] for r in good}
    skipped = conn.execute("""
        SELECT df.disc_path, fr.hash, fr.size, fr.root_path, fr.relpath
        FROM disc_files df JOIN file_ranked fr ON fr.hash = df.hash AND fr.id <> df.file_id
        WHERE df.disc_id = ? ORDER BY lower(df.disc_path), fr.root_path, fr.relpath""", (disc_id,)).fetchall()
    _write_csv(stem + "_skipped_duplicates.csv", ["kept_disc_path", "hash", "size", "duplicate_source_path"],
               [(s["disc_path"], s["hash"], s["size"], os.path.join(s["root_path"], s["relpath"]))
                for s in skipped if s["disc_path"] in on_disc])

    if res.ok:
        conn.execute("UPDATE discs SET status='staged' WHERE id=?", (disc_id,))
        conn.commit()
    return res
