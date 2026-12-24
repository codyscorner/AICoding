"""Verify a mounted disc (or any staging folder) against its MANIFEST.csv - and optionally the database."""
import csv
import os
import threading
import time
from dataclasses import dataclass, field

from .exporter import MANIFEST_NAME
from .hasher import Cancelled, hash_file
from .paths import long_path


class VerifyError(Exception):
    """Not a verification result - the check could not run (no manifest, unreadable manifest...)."""


@dataclass
class VerifyProgress:
    files_total: int = 0
    files_done: int = 0
    bytes_total: int = 0
    bytes_done: int = 0          # plain int: use pyqtSignal(object), never int
    mbps: float = 0.0
    eta_s: float = 0.0
    current: str = ""


@dataclass
class VerifyResult:
    folder: str = ""
    listed: int = 0                                    # files named in MANIFEST.csv
    ok: int = 0
    missing: list = field(default_factory=list)       # [disc_path]
    mismatch: list = field(default_factory=list)      # [(disc_path, reason)]  hash/size differs, or unreadable
    unexpected: list = field(default_factory=list)    # on the disc but not in the manifest
    not_this_disc: list = field(default_factory=list)  # manifest disagrees with the database (wrong disc?)
    cancelled: bool = False

    @property
    def passed(self) -> bool:
        return (not self.cancelled and self.listed > 0 and self.ok == self.listed
                and not self.missing and not self.mismatch and not self.not_this_disc)

    @property
    def problems(self) -> int:
        return len(self.missing) + len(self.mismatch) + len(self.not_this_disc)


def read_manifest(folder) -> list:
    path = os.path.join(folder, MANIFEST_NAME)
    try:
        with open(long_path(path), newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
    except OSError as ex:
        raise VerifyError(f"Can't read {MANIFEST_NAME} in {folder}: {ex.strerror or ex}") from ex
    if rows and not {"hash", "size", "disc_path"} <= set(rows[0]):
        raise VerifyError(f"{MANIFEST_NAME} doesn't look like one of this app's manifests")
    return rows


def verify_folder(folder, expected=None, cancel: threading.Event | None = None, progress_cb=None,
                  chunk=4 * 1024 * 1024) -> VerifyResult:
    """Re-hash every file listed in the folder's MANIFEST.csv and compare.
    `expected` = {disc_path: hash} from the database: when given, a manifest that disagrees with it
    (different files or hashes) is reported as `not_this_disc` so the wrong disc can't pass."""
    rows = read_manifest(folder)
    if not rows:
        raise VerifyError(f"{MANIFEST_NAME} lists no files")
    cancel = cancel or threading.Event()
    res = VerifyResult(folder=str(folder), listed=len(rows))

    if expected is not None:
        listed = {r["disc_path"]: r["hash"] for r in rows}
        for name, h in expected.items():
            if listed.get(name) != h:
                res.not_this_disc.append(name)
        res.not_this_disc += [n for n in listed if n not in expected]

    on_disc = {n for n in os.listdir(long_path(folder)) if n != MANIFEST_NAME}
    res.unexpected = sorted(on_disc - {r["disc_path"] for r in rows})

    prog = VerifyProgress(files_total=len(rows), bytes_total=sum(int(r["size"]) for r in rows))
    t0, last = time.monotonic(), [0.0]

    def emit(force=False):
        now = time.monotonic()
        if progress_cb is None or (not force and now - last[0] < 0.2):
            return
        last[0] = now
        el = max(now - t0, 1e-6)
        prog.mbps = prog.bytes_done / el / 1e6
        prog.eta_s = (prog.bytes_total - prog.bytes_done) / (prog.bytes_done / el) if prog.bytes_done else 0.0
        progress_cb(prog)

    def on_bytes(n):
        prog.bytes_done += n
        emit()

    for r in rows:
        if cancel.is_set():
            res.cancelled = True
            break
        name = r["disc_path"]
        prog.current = name
        path = os.path.join(folder, name)
        try:
            size = os.path.getsize(long_path(path))
            if size != int(r["size"]):
                res.mismatch.append((name, f"size {size:,} B, expected {int(r['size']):,} B"))
                prog.bytes_done += size
            elif hash_file(path, chunk, cancel, on_bytes) != r["hash"]:
                res.mismatch.append((name, "contents differ (hash mismatch)"))
            else:
                res.ok += 1
        except FileNotFoundError:
            res.missing.append(name)
        except Cancelled:
            res.cancelled = True
            break
        except OSError as ex:                          # a bad disc sector shows up as a read error
            res.mismatch.append((name, f"unreadable: {ex.strerror or ex}"))
        prog.files_done += 1
        emit()
    emit(force=True)
    return res
