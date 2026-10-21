"""Offscreen GUI smoke tests: window builds, a scan runs on its worker thread, cancel works."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

from core import db
from ui import theme
from ui.main_window import MainWindow
from ui.sources_tab import ID


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    theme.apply(a)
    return a


@pytest.fixture
def win(app, tmp_path):
    src = tmp_path / "src"
    for i in range(30):
        (src / f"d{i % 3}").mkdir(parents=True, exist_ok=True)
        (src / f"d{i % 3}" / f"f{i}.bin").write_bytes(os.urandom(4000) + bytes([i]))
    (src / "vid.mp4").write_bytes(b"v" * 100)
    w = MainWindow(tmp_path / "t.db", tmp_path / "settings.json", "test")
    w.src_path = src
    w.show()
    yield w
    w.scan.shutdown()
    w.conn.close()
    w.deleteLater()


def wait_for_scan(win, timeout_ms=20000):
    loop = QEventLoop()
    win.scan.scanFinished.connect(loop.quit)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    win.scan.scanFinished.disconnect(loop.quit)


def test_window_builds_with_two_tabs(win):
    assert win.tabs.count() == 2 and win.tabs.tabText(0) == "Sources" and win.windowTitle().endswith("vtest")
    assert win.scan.btn_start.isEnabled() and not win.scan.btn_cancel.isEnabled()


def test_add_source_scan_and_results(win):
    win.sources._add(str(win.src_path))
    assert win.sources.model.rowCount() == 1 and win.scan.root_combo.count() == 2
    win.scan.start()
    assert win.scan.is_running() and win.scan.btn_cancel.isEnabled() and not win.sources.btn_add.isEnabled()
    wait_for_scan(win)
    assert not win.scan.is_running() and win.scan.btn_start.isEnabled() and win.sources.btn_add.isEnabled()
    assert db.summary(win.conn)["total_files"] == 31
    assert win.sources.model.item(0, 4).text() == "31"
    assert win.scan.bar.value() == 1000
    assert "Scan complete" in win.scan.status.text()


def test_file_mask_limits_scan_and_is_remembered(win):
    win.sources._add(str(win.src_path))
    win.scan.mask.setText("mp4")
    win.scan.start()
    wait_for_scan(win)
    assert db.summary(win.conn)["total_files"] == 1
    assert win.cfg["scan_mask"] == "mp4" and (win.src_path.parent / "settings.json").exists()
    win.scan._preset_chosen(win.scan.preset.findText("Videos"))
    assert "*.mp4" in win.scan.mask.text() and win.scan.preset.currentIndex() == 0


def test_cancel_stops_cleanly(win, monkeypatch):
    from core import scanner as sm
    win.sources._add(str(win.src_path))
    real = sm.hash_file

    def slow(path, **kw):                              # keep the scan alive long enough to cancel it
        import time
        time.sleep(0.05)
        return real(path, **kw)

    monkeypatch.setattr(sm, "hash_file", slow)
    win.scan.start()
    QTimer.singleShot(150, win.scan.cancel)
    wait_for_scan(win)
    assert "Cancelled" in win.scan.status.text()
    # list is complete, some rows still waiting: the Unhashed column shows it
    assert win.sources.model.item(0, 4).text() == "31"
    n_pending = db.root_stats(win.conn)[1][1]
    assert 0 < n_pending < 31
    monkeypatch.setattr(sm, "hash_file", real)
    win.scan.start()
    wait_for_scan(win)
    assert db.root_stats(win.conn)[1][1] == 0


def test_overlap_and_priority_editing(win, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    win.sources._add(str(win.src_path))
    win.sources._add(str(win.src_path / "d0"))            # nested -> refused with a message
    assert win.sources.model.rowCount() == 1 and shown and "overlaps" in shown[0]
    item = win.sources.model.item(0, 1)
    item.setText("7")                                      # edit priority in place
    assert db.list_roots(win.conn)[0]["priority"] == 7
    win.sources.model.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert db.list_roots(win.conn)[0]["enabled"] == 0
    rid = win.sources.model.item(0, 0).data(ID)
    assert rid == db.list_roots(win.conn)[0]["id"]


def test_no_enabled_sources_warns_instead_of_scanning(win):
    win.scan.start()
    assert not win.scan.is_running() and "add" in win.scan.status.text().lower()
