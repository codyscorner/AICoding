"""What Windows accepts as a file name

One place for the rules. The Custom Pattern checker uses them while the user
types, and the planner applies them to every name it generates as a last line
of defence (a template or settings file edited by hand never passes the box).
"""

from typing import Optional

# Illegal in Windows file names. / and \ would also start a new folder level,
# and a : makes Windows write the data into a hidden stream of another file.
INVALID_FILENAME_CHARS = '<>:"/\\|?*'

RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)

MAX_NAME_LENGTH = 255


def invalid_filename_reason(name: str) -> Optional[str]:
    """
    Explain why Windows cannot use ``name`` as a file name

    Args:
        name: File name including its extension (no folder part)

    Returns:
        A short reason that reads on after "because", or None when the name is fine
    """
    if not name or not name.strip(" ."):
        return "the name is empty"

    bad = sorted({ch for ch in name if ch in INVALID_FILENAME_CHARS})
    if bad:
        return "it contains " + " ".join(bad)

    if any(ord(ch) < 32 for ch in name):
        return "it contains a control character"

    if name.endswith((" ", ".")):
        return "it ends with a space or a dot"

    device = name.split(".")[0].strip()
    if device.upper() in RESERVED_NAMES:
        return f"{device} is a name Windows reserves for devices"

    if len(name) > MAX_NAME_LENGTH:
        return f"it is longer than {MAX_NAME_LENGTH} characters"

    return None
