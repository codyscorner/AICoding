"""GUI entry: Qt app, theme, taskbar icon identity, single instance."""
import ctypes
import sys

from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from core.paths import app_dir, bundle_dir
from . import theme
from .main_window import MainWindow

APP_ID = "AICoded.BurnListCreator"


def _already_running() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(APP_ID)
    if sock.waitForConnected(250):
        sock.write(b"show")
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def run_gui(version: str) -> int:
    # Own taskbar identity ONLY when run from source (python.exe would otherwise group the window
    # under Python's icon). The frozen EXE keeps Windows' default identity (its own path), so the
    # taskbar uses the icon embedded in BurnListCreator.exe and groups with its shortcuts/pins.
    # An explicit ID that no shortcut carries made the taskbar show a generic tile (v1.0.3 fix).
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("Burn List Creator")
    icon = bundle_dir() / "app_icon.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    if _already_running():
        return 0
    theme.apply(app)

    win = MainWindow(app_dir() / "burnlist.db", app_dir() / "settings.json", version)
    server = QLocalServer()
    QLocalServer.removeServer(APP_ID)
    server.listen(APP_ID)

    def raise_window():
        server.nextPendingConnection()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    server.newConnection.connect(raise_window)
    win.show()
    return app.exec()
