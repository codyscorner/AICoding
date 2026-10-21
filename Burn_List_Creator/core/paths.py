"""Exe-relative paths and Windows long-path helpers."""
import os
import sys
from pathlib import Path

LONG_PREFIX = "\\\\?\\"


def app_dir() -> Path:
    """Folder that holds settings.json / burnlist.db: next to the EXE when frozen,
    the project folder in dev. (Never %APPDATA% - the app is portable.)"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_dir() -> Path:
    """Where bundled read-only resources (icon) live: PyInstaller's temp dir when frozen."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", app_dir()))
    return app_dir()


def long_path(p) -> str:
    """Add the \\\\?\\ prefix to long absolute paths so Win32 APIs accept > 260 chars."""
    s = os.fspath(p)
    if os.name != "nt" or s.startswith(LONG_PREFIX) or len(s) < 240:
        return s
    s = os.path.abspath(s)
    if s.startswith("\\\\"):                      # UNC share
        return LONG_PREFIX + "UNC\\" + s[2:]
    return LONG_PREFIX + s
