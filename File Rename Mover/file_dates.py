"""Reading a file's date without letting one odd file stop a whole batch"""

import os
from datetime import datetime
from typing import Optional, Tuple


def read_file_datetime(file_path: Optional[str]) -> Tuple[datetime, bool]:
    """
    Date to use for a file's name items and date folders.

    Returns ``(date, readable)``. ``readable`` is False when the file's modified
    date could not be turned into a calendar date; today's date is returned in
    that case. Windows refuses timestamps before 1970 and far in the future
    (``OSError: [Errno 22]``), which a damaged or badly restored file can carry.

    Args:
        file_path: Path to the file, or None (today's date is used)

    Returns:
        Tuple of (datetime to use, whether it is the file's own date)
    """
    if file_path:
        try:
            return datetime.fromtimestamp(os.path.getmtime(file_path)), True
        except (OSError, OverflowError, ValueError):
            pass
    return datetime.now(), False


# ── "date created" ───────────────────────────────────────────────────────────
#
# A move within one drive is a rename and keeps the file's "date created". A
# copy to another drive makes a new file, which Windows stamps with the time of
# the copy. These two functions put the original's date back on the copy.

_FILETIME_UNIX_EPOCH = 116444736000000000  # 1601-01-01 to 1970-01-01, in 100 ns steps


def created_ns(path: str) -> Optional[int]:
    """The file's "date created" as nanoseconds since 1970, or None if it has none (not Windows)"""
    if os.name != 'nt':
        return None
    try:
        return os.stat(path).st_ctime_ns  # on Windows this is the creation time
    except OSError:
        return None


def set_creation_time(path: str, created: int) -> bool:
    """
    Give a file a "date created" (Windows only). The modified date is not touched.

    Args:
        path: The file
        created: Nanoseconds since 1970

    Returns:
        True if it worked; False if it could not be done (never raises)
    """
    if os.name != 'nt':
        return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.CreateFileW.restype = wintypes.HANDLE
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        kernel32.SetFileTime.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME), wintypes.LPVOID, wintypes.LPVOID,
        ]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        FILE_WRITE_ATTRIBUTES = 0x100
        SHARE_ALL = 0x7                      # read | write | delete
        OPEN_EXISTING = 3
        FILE_ATTRIBUTE_NORMAL = 0x80
        handle = kernel32.CreateFileW(
            path, FILE_WRITE_ATTRIBUTES, SHARE_ALL, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None
        )
        if handle in (None, wintypes.HANDLE(-1).value):
            return False
        try:
            ticks = created // 100 + _FILETIME_UNIX_EPOCH
            filetime = wintypes.FILETIME(ticks & 0xFFFFFFFF, ticks >> 32)
            return bool(kernel32.SetFileTime(handle, ctypes.byref(filetime), None, None))
        finally:
            kernel32.CloseHandle(handle)
    except (OSError, ValueError, OverflowError, AttributeError):
        return False


def copy_creation_date(source_path: str, dest_path: str) -> bool:
    """
    Give ``dest_path`` the "date created" of ``source_path``.

    Returns:
        True if the copy now has the original's date; False if it could not be done
    """
    created = created_ns(source_path)
    return created is not None and set_creation_time(dest_path, created)
