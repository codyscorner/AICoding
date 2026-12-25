"""
ComfyUI Video Creator Multi

Single-shot ComfyUI API workflow runner: pick an image (tab 1) or just write
a prompt (tab 2, text → video), pick a workflow JSON, run it on local ComfyUI or RunPod, and download the finished
video to a local folder.
"""

import sys
import time
import traceback
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from config import CONFIG_NAME, ConfigManager, app_dir
from ui.main_window import MainWindow

VERSION = "0.2.1"
ERROR_LOG = "video_creator_errors.log"

# Own taskbar identity when run from source (python.exe would lend it Python's
# icon). The EXE keeps Windows' default identity, its own path: an explicit ID
# that no shortcut carries makes the taskbar show a generic icon. Must run
# before QApplication is created.
if not getattr(sys, "frozen", False):
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ComfyUI.VideoCreatorMulti.1")
    except Exception:
        pass


def _force_foreground(window):
    """raise_()/activateWindow() alone often get silently ignored - Windows
    blocks a background process from stealing focus unless it looks like the
    user just pressed a key. A harmless Alt tap satisfies that check so a
    Stream-Deck-launched (or otherwise unfocused-parent) start actually comes
    to the front instead of just flashing in the taskbar."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(window.winId())
        user32.keybd_event(0x12, 0, 0, 0)   # VK_MENU (Alt) down
        user32.keybd_event(0x12, 0, 2, 0)   # VK_MENU up (KEYEVENTF_KEYUP)
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    window.raise_()
    window.activateWindow()


def _find_icon() -> Path | None:
    candidate = app_dir() / "app_icon.ico"
    if candidate.exists():
        return candidate
    if getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / "app_icon.ico"
        if bundled.exists():
            return bundled
    return None


def _force_taskbar_icon(window, icon_path: Path):
    """Hand the .ico to the window directly (WM_SETICON big + small). Qt's
    QIcon route alone sometimes leaves the taskbar button on the generic
    default icon even though the title-bar/thumbnail icon is right."""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        hwnd = int(window.winId())
        WM_SETICON, ICON_SMALL, ICON_BIG = 0x0080, 0, 1
        IMAGE_ICON, LR_LOADFROMFILE = 1, 0x0010
        for kind, size in ((ICON_SMALL, 16), (ICON_BIG, 32)):
            hicon = user32.LoadImageW(None, str(icon_path), IMAGE_ICON,
                                      size, size, LR_LOADFROMFILE)
            if hicon:
                user32.SendMessageW(hwnd, WM_SETICON, kind, ctypes.c_void_p(hicon))
    except Exception:
        pass


def _survive_errors(window, base: Path):
    """Without this, PyQt ends the program at the first error in any button or
    timer handler, and the pods would go on billing with nothing watching
    them. Write it down, say so in the log, and carry on."""
    def hook(kind, error, trace):
        text = "".join(traceback.format_exception(kind, error, trace))
        try:
            with open(base / ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}\n")
            window.report_error(f"{kind.__name__}: {error}  (details in {ERROR_LOG})")
        except Exception:  # noqa: BLE001 — this is the last resort, it must not fail itself
            pass
    sys.excepthook = hook


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ComfyUI Video Creator Multi")

    icon = _find_icon()
    if icon:
        app.setWindowIcon(QIcon(str(icon)))

    base = app_dir()
    config = ConfigManager(base / CONFIG_NAME)
    config.set("_base_dir", str(base))

    window = MainWindow(config, VERSION)
    _survive_errors(window, base)
    window.show()
    if icon:
        _force_taskbar_icon(window, icon)
    _force_foreground(window)
    QTimer.singleShot(200, lambda: _force_foreground(window))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
