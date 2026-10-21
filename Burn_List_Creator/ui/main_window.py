"""Main window: tabs + status bar. Phase 3 ships Sources and Scan; Phase 4 adds the rest."""
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QLabel, QMainWindow, QMessageBox, QTabWidget

from core import db, settings
from core.paths import bundle_dir
from .scan_tab import ScanTab
from .sources_tab import SourcesTab
from .theme import dot
from .widgets import human_bytes


class MainWindow(QMainWindow):
    def __init__(self, db_path, settings_path, version: str):
        super().__init__()
        self.db_path, self.settings_path = db_path, settings_path
        self.cfg = settings.load(settings_path)
        self.conn = db.connect(db_path)

        self.setWindowTitle(f"Burn List Creator v{version}")
        icon = bundle_dir() / "app_icon.ico"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.resize(1180, 760)
        self.setMinimumSize(900, 600)

        self.sources = SourcesTab(self.conn)
        self.scan = ScanTab(self.conn, db_path, self.cfg, self.save_cfg)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.sources, "Sources")
        self.tabs.addTab(self.scan, "Scan")
        self.setCentralWidget(self.tabs)

        self.footer = QLabel()
        self.footer.setTextFormat(self.footer.textFormat().RichText)
        self.statusBar().addPermanentWidget(self.footer)

        self.sources.rootsChanged.connect(self.scan.reload_roots)
        self.sources.rootsChanged.connect(self.refresh_footer)
        self.scan.scanningChanged.connect(self.sources.set_busy)
        self.scan.scanFinished.connect(self.sources.reload)
        self.scan.scanFinished.connect(self.refresh_footer)
        self.refresh_footer()

    def save_cfg(self) -> None:
        try:
            settings.save(self.settings_path, self.cfg)
        except OSError as ex:
            self.statusBar().showMessage(f"Couldn't save settings: {ex}", 6000)

    def refresh_footer(self) -> None:
        stats = db.root_stats(self.conn)
        files = sum(s[0] for s in stats.values())
        pending = sum(s[1] for s in stats.values())
        size = sum(s[2] for s in stats.values())
        t = db.summary(self.conn)
        text = (f"{len(stats)} source(s) · {files:,} files ({human_bytes(size)}) · "
                f"{t['unique_hashes']:,} unique · {t['duplicate_files']:,} duplicates")
        self.footer.setText(dot("warn", f"{pending:,} file(s) waiting to be hashed · " + text) if pending
                            else dot("ok", text))

    def closeEvent(self, event):                      # noqa: N802
        if self.scan.is_running():
            if QMessageBox.question(self, "Scan running",
                                    "A scan is still running. Stop it and quit?\n\nProgress is saved; "
                                    "the next scan resumes.") != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.scan.shutdown()
        self.conn.close()
        event.accept()
