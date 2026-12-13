"""Reading and writing the app's own JSON files (settings and templates) safely"""

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Tuple


def damaged_copy_path(path: Path) -> Path:
    """A name next to ``path`` for a damaged file, one that is not taken yet"""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = path.with_name(f"{path.name}.damaged_{stamp}")
    number = 2
    while candidate.exists():
        candidate = path.with_name(f"{path.name}.damaged_{stamp}_{number}")
        number += 1
    return candidate


def set_aside(path: Path, copy: bool = False) -> Optional[Path]:
    """
    Keep a damaged file under a new name instead of letting it be overwritten.

    Args:
        path: The damaged file
        copy: Copy it (the original stays in place) instead of moving it

    Returns:
        The new path, or None when the file could not be kept
    """
    target = damaged_copy_path(path)
    try:
        if copy:
            shutil.copy2(path, target)
        else:
            os.replace(path, target)
    except OSError:
        return None
    return target


def read_json_object(path: Path) -> Tuple[Optional[dict], Optional[Path], bool]:
    """
    Read a JSON file that must hold an object.

    A file that is missing is not a problem. A file that cannot be read, is not
    valid JSON or does not hold an object is damaged: it is moved aside, never
    deleted, so nothing the user had in it is lost.

    Returns:
        (data, kept_as, damaged). ``data`` is None when there is nothing usable.
        ``kept_as`` is where the damaged file was kept (None if that failed).
    """
    if not path.exists():
        return None, None, False
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data, None, False
    except (OSError, ValueError):  # ValueError covers JSONDecodeError and bad UTF-8
        pass
    return None, set_aside(path), True


def write_json_atomic(path: Path, data: Any) -> bool:
    """
    Write JSON so the file is either the old one or the new one, never half of one.

    Returns:
        True if the file was written
    """
    temp = path.with_name(path.name + ".tmp")
    try:
        with open(temp, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
        return True
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return False


def damaged_message(what: str, path: Path, kept_as: Optional[Path], consequence: str) -> str:
    """Plain-language text for a damaged file"""
    if kept_as is not None:
        kept = f"The damaged file was kept as:\n{kept_as}"
    else:
        kept = f"The damaged file could not be kept aside and may be overwritten:\n{path}"
    return f"The {what} file could not be read.\n\n{consequence}\n\n{kept}"
