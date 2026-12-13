"""Shared helpers for the naming / planning / moving tests."""
import os
from datetime import datetime

from file_operations import FileRenamer, TEMP_SUFFIX
from rename_patterns import CustomPattern, DateTimeFormat, DateTimePattern, NumberingPattern, PrefixPattern

# Local noon, mid-month: the year and month are the same in any time zone.
JAN = datetime(2026, 1, 15, 12, 0, 0).timestamp()
FEB = datetime(2026, 2, 15, 12, 0, 0).timestamp()
DAY = 86400

# The pattern this feature was built for; it has no {counter} of its own.
EXAMPLE = '{alt_text"Christmas"},{year},{month},{alt_text"MMH3"}'


def negative_dates_fail() -> bool:
    """True on platforms (Windows) where a pre-1970 file date cannot be read."""
    try:
        datetime.fromtimestamp(-DAY)
        return False
    except (OSError, OverflowError, ValueError):
        return True


def write(path, content: bytes = b"x", mtime: float = JAN) -> str:
    path = os.fspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    os.utime(path, (mtime, mtime))
    return path


def folders(tmp_path):
    """(source, destination) as strings; only the source is created."""
    src = os.path.join(str(tmp_path), "From")
    os.makedirs(src, exist_ok=True)
    return src, os.path.join(str(tmp_path), "To")


def tree(root) -> dict:
    """{relative path: file bytes} for everything under root ({} if it does not exist)."""
    out = {}
    for r, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(r, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def leftovers(root) -> list:
    """Temp files a run should never leave behind."""
    return [os.path.join(r, f) for r, _d, files in os.walk(root) for f in files if f.endswith(TEMP_SUFFIX)]


def make_renamer(pattern=None, **kw):
    """A FileRenamer that records its status lines in ``.log``."""
    log = []
    renamer = FileRenamer(status_callback=log.append, rename_pattern=pattern, **kw)
    renamer.log = log
    return renamer


def custom(text: str) -> CustomPattern:
    return CustomPattern(text)


def numbering() -> NumberingPattern:
    return NumberingPattern()


def date_pattern(counter: bool = True, fmt: DateTimeFormat = DateTimeFormat.YYYYMMDD) -> DateTimePattern:
    return DateTimePattern(datetime_format=fmt, include_counter=counter, use_file_date=True)


def prefix(text: str = "Trip") -> PrefixPattern:
    return PrefixPattern(prefix=text)


def comfy_png(path, model="flux2_dev_fp8mixed.safetensors", seed=1187889454, mtime: float = JAN,
              prompt=None) -> str:
    """
    A tiny real PNG carrying a ComfyUI ``prompt`` text chunk, as ComfyUI saves it.

    ``prompt`` replaces the whole API JSON when given; otherwise a loader node
    with ``model`` and a KSampler with ``seed`` are written (None leaves one out).
    """
    import json
    import struct
    import zlib

    if prompt is None:
        prompt = {}
        if model is not None:
            prompt["1"] = {"class_type": "UNETLoader", "inputs": {"unet_name": model, "weight_dtype": "default"}}
        if seed is not None:
            prompt["3"] = {"class_type": "KSampler", "inputs": {"seed": seed, "steps": 20, "model": ["1", 0]}}
        prompt["9"] = {"class_type": "SaveImage", "inputs": {"images": ["3", 0]}}

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\x00\x00\x00")
    text = b"prompt\x00" + json.dumps(prompt).encode("latin-1", errors="replace")
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"tEXt", text)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    return write(path, data, mtime)
