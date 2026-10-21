"""BLAKE2b-256 file hashing with a reusable read buffer."""
import hashlib

from .paths import long_path

ALGO = "blake2b-256"
CHUNK = 4 * 1024 * 1024


class Cancelled(Exception):
    """Raised inside a hash when the cancel event is set."""


def hash_file(path, chunk=CHUNK, cancel=None, on_bytes=None) -> str:
    """Hex digest of a file. `cancel` is a threading.Event checked once per chunk (so a
    cancel lands within one 4 MB read); `on_bytes(n)` is called per chunk for progress."""
    h = hashlib.blake2b(digest_size=32)
    buf = bytearray(chunk)
    view = memoryview(buf)
    with open(long_path(path), "rb", buffering=0) as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled
            n = f.readinto(view)
            if not n:
                break
            h.update(view[:n])
            if on_bytes is not None:
                on_bytes(n)
    return h.hexdigest()
