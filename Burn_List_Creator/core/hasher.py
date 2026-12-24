"""BLAKE2b-256 file hashing with a reusable read buffer."""
import hashlib
import os

from .paths import long_path

ALGO = "blake2b-256"
CHUNK = 4 * 1024 * 1024


class Cancelled(Exception):
    """Raised inside a hash when the cancel event is set."""


def copy_and_hash(src, dst, chunk=CHUNK, cancel=None, on_bytes=None) -> str:
    """Copy src -> dst in ONE read pass and return the BLAKE2b hex of what was read.
    A partial dst is removed on cancel or error."""
    h = hashlib.blake2b(digest_size=32)
    view = memoryview(bytearray(chunk))
    try:
        with open(long_path(src), "rb", buffering=0) as fi, open(long_path(dst), "wb") as fo:
            while True:
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                n = fi.readinto(view)
                if not n:
                    break
                h.update(view[:n])
                fo.write(view[:n])
                if on_bytes is not None:
                    on_bytes(n)
    except BaseException:
        try:
            os.remove(long_path(dst))
        except OSError:
            pass
        raise
    return h.hexdigest()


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
