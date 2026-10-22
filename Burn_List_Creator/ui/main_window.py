"""Main window: Sources, Scan, Duplicates, Burn Set, Discs tabs + status bar."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QLabel, QMainWindow, QMessageBox, QPushButton, QTabWidget

from core import db, settings
from core.paths import bundle_dir
from .burnset_tab import BurnSetTab
from .discs_tab import DiscsTab
from .dupes_tab import DupesTab
from .scan_tab import ScanTab
from .settings_dialog import SettingsDialog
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
        self.resize(1280, 800)
        self.setMinimumSize(980, 640)

        self.sources = SourcesTab(self.conn)
        self.scan = ScanTab(self.conn, db_path, self.cfg, self.save_cfg)
        self.dupes = DupesTab(self.conn)
        self.burn = BurnSetTab(self.conn, db_path, self.cfg, self.save_cfg)
        self.discs = DiscsTab(self.conn)
        self.tabs = QTabWidget()
        for w, name in [(self.sources, "Sources"), (self.scan, "Scan"), (self.dupes, "Duplicates"),
                        (self.burn, "Burn Set"), (self.discs, "Discs")]:
            self.tabs.addTab(w, name)
        self.setCentralWidget(self.tabs)
        self.btn_settings = QPushButton("Settings…")
        self.btn_settings.clicked.connect(self.open_settings)
        self.tabs.setCornerWidget(self.btn_settings, Qt.Corner.TopRightCorner)

        self.footer = QLabel()
        self.footer.setTextFormat(self.footer.textFormat().RichText)
        self.statusBar().addPermanentWidget(self.footer)

        # sources -> scan list; scanning locks editing and planning; exporting locks scanning
        self.sources.rootsChanged.connect(self.scan.reload_roots)
        self.sources.rootsChanged.connect(self.refresh_footer)
        self.sources.rootsChanged.connect(self.scan.refresh_results)
        self.burn.discsChanged.connect(self.scan.refresh_results)       # staged/burned files drop out of "eligible"
        self.discs.discsChanged.connect(self.scan.refresh_results)
        self.scan.scanningChanged.connect(self.sources.set_busy)
        self.scan.scanningChanged.connect(self.burn.set_busy)
        self.burn.exportingChanged.connect(self.scan.set_locked)
        self.burn.exportingChanged.connect(self.sources.set_busy)
        self.scan.scanFinished.connect(self.sources.reload)
        self.scan.scanFinished.connect(self.dupes.refresh)
        self.scan.scanFinished.connect(self.refresh_footer)
        self.dupes.keepChanged.connect(self.refresh_footer)
        self.burn.discsChanged.connect(self.discs.refresh)
        self.discs.discsChanged.connect(self.burn.refresh_table)
        self.discs.discsChanged.connect(self.refresh_footer)
        self.tabs.currentChanged.connect(self._tab_shown)
        self.refresh_footer()

    def _tab_shown(self, idx: int) -> None:
        w = self.tabs.widget(idx)
        if w is self.dupes:
            self.dupes.refresh()
        elif w is self.discs:
            self.discs.refresh()

    def open_settings(self) -> None:
        if self.scan.is_running() or self.burn.is_exporting():
            QMessageBox.information(self, "Settings", "Finish or cancel the running scan/export first.")
            return
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            self.save_cfg()
            self.scan.reload_from_cfg()
            self.burn.reload_from_cfg()
            self.statusBar().showMessage("Settings saved", 4000)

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
        busy = self.scan.is_running() or self.burn.is_exporting()
        if busy:
            what = "scan" if self.scan.is_running() else "export"
            if QMessageBox.question(self, f"{what.title()} running",
                                    f"A {what} is still running. Stop it and quit?\n\nProgress is saved; "
                                    "you can resume next time.") != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.scan.shutdown()
            self.burn.shutdown()
        self.conn.close()
        event.accept()
