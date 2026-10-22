"""Phase 4 acceptance: scan -> review dupes -> plan -> export -> mark burned -> next plan skips those files."""
import csv
import os

import pytest
from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtWidgets import QMessageBox

from core import db
from ui.main_window import MainWindow


@pytest.fixture
def wf(app, tmp_path, monkeypatch):
    master, backup = tmp_path / "master", tmp_path / "backup"
    for p, data in [(master / "pics" / "a.jpg", b"A" * 3000), (backup / "old" / "a_copy.jpg", b"A" * 3000),
                    (master / "pics" / "b.png", b"B" * 2000), (master / "clip.mp4", b"V" * 5000),
                    (backup / "clip2.mp4", b"V" * 5000), (master / "notes.txt", b"N" * 100)]:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    w = MainWindow(tmp_path / "t.db", tmp_path / "settings.json", "test")
    w.master, w.backup, w.out = master, backup, tmp_path / "out"
    w.show()
    yield w
    w.scan.shutdown()
    w.burn.shutdown()
    w.conn.close()
    w.deleteLater()


def wait(signal, until=lambda *a: True, ms=20000):
    loop = QEventLoop()
    signal.connect(lambda *a: loop.quit() if until(*a) else None)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def scan_all(w):
    w.sources._add(str(w.master))
    w.sources._add(str(w.backup))
    w.sources.model.item(0, 1).setText("10")           # master first = preferred kept copy
    w.sources.model.item(1, 1).setText("50")
    w.scan.start()
    wait(w.scan.scanFinished)


def test_full_workflow_from_the_ui(wf):
    scan_all(wf)
    # ── Duplicates tab
    d = wf.dupes
    d.refresh()
    assert d.tiles["total"].value.text() == "6" and d.tiles["unique"].value.text() == "4"
    assert d.tiles["dupes"].value.text() == "2"
    assert d.tree.topLevelItemCount() == 2
    top = d.tree.topLevelItem(0)
    d.tree.expandItem(top)
    kids = [top.child(i) for i in range(top.childCount())]
    assert len(kids) == 2 and kids[0].text(6) == "KEPT" and kids[1].text(6) == ""
    assert kids[0].text(5) == "master"                                           # lower priority number wins
    # right-click action: make the BACKUP copy the kept one
    _, hash_, file_id, path, _ = kids[1].data(0, Qt.ItemDataRole.UserRole)
    d._set_keep(hash_, file_id, top)
    kids = [top.child(i) for i in range(top.childCount())]
    assert kids[0].text(5) == "backup" and kids[0].text(6) == "KEPT (you chose)"
    d.filter.setText("a_copy")
    d.refresh()
    assert d.tree.topLevelItemCount() == 1
    d.filter.setText("")
    d.refresh()
    d._set_keep(hash_, None, d.tree.topLevelItem(0))                            # back to automatic

    # ── Burn Set tab: build a Videos plan only
    b = wf.burn
    b.mask.setText("Videos")
    b.out.setText(str(wf.out))
    b.build()
    assert b.plan.kind == "Videos" and len(b.plan.discs) == 1 and b.disc_model.rowCount() == 1
    assert [r[0] for r in b.file_model.rows] == ["clip.mp4"]
    assert b.plan.filtered_out == 3 and "Videos" in b.summary.text()
    b.export(selected_only=True)
    assert b.is_exporting() and not b.btn_build.isEnabled() and not wf.scan.btn_start.isEnabled()
    wait(b.exportingChanged, lambda on: on is False)
    assert not b.is_exporting() and wf.scan.btn_start.isEnabled()
    label = b.disc_model.rows[0][0]
    assert b.disc_model.rows[0][4] == "staged"
    folder = wf.out / label
    assert sorted(p.name for p in folder.iterdir()) == ["MANIFEST.csv", "clip.mp4"]
    assert (wf.out / f"{label}_manifest.csv").exists()

    # ── Discs tab: mark burned
    ds = wf.discs
    ds.refresh()
    ds.view.selectRow(0)
    assert ds.btn_burned.isEnabled() and ds.btn_open.isEnabled() and ds.files.rowCount() == 1
    ds.mark_burned()
    assert db.list_discs(wf.conn)[0]["status"] == "burned"
    assert not ds.btn_delete.isEnabled()                                         # burned = permanent history

    # ── the next plan (everything) leaves the burned video out
    b.mask.setText("")
    b.build()
    names = sorted(r[0] for r in b.file_model.rows)
    assert names == ["a.jpg", "b.png", "notes.txt"] and b.plan.already_archived == 1
    # a second type-set keeps the first one's history untouched
    kinds = [x["kind"] for x in db.list_discs(wf.conn)]
    assert sorted(kinds) == ["Archive", "Videos"]


def test_planned_disc_can_be_deleted_and_files_are_released(wf):
    scan_all(wf)
    wf.burn.build()
    assert wf.burn.disc_model.rowCount() == 1
    wf.discs.refresh()
    wf.discs.view.selectRow(0)
    assert wf.discs.btn_delete.isEnabled() and not wf.discs.btn_burned.isEnabled()   # planned can't be 'burned'
    wf.discs.delete()
    assert db.list_discs(wf.conn) == [] and wf.burn.disc_model.rowCount() == 0


def test_export_failure_is_reported_and_disc_stays_planned(wf):
    scan_all(wf)
    wf.burn.out.setText(str(wf.out))
    wf.burn.build()
    os.remove(wf.master / "notes.txt")                                           # vanishes between plan and export
    wf.burn.export(selected_only=False)
    wait(wf.burn.exportingChanged, lambda on: on is False)
    assert wf.burn.disc_model.rows[0][4] == "planned"
    assert "need attention" in wf.burn.summary.text()


def test_scan_blocks_planning_and_cancel_export(wf):
    scan_all(wf)
    wf.burn.set_busy(True)
    assert not wf.burn.btn_build.isEnabled()
    wf.burn.set_busy(False)
    assert wf.burn.btn_build.isEnabled() and not wf.burn.btn_export.isEnabled()     # nothing planned yet


def test_scan_tab_results_section(wf, app):
    s = wf.scan
    app.processEvents()                                         # the deferred startup refresh
    assert s.res["scanned"].text() == "–" and "Nothing scanned" in s.res_note.text()
    scan_all(wf)
    assert "6 files" in s.res["scanned"].text()
    assert "2 extra copies" in s.res["dupes"].text()
    assert s.res["archived"].text() == "none"
    assert "4 files" in s.res["eligible"].text() and "10.10 KB" in s.res["eligible"].text()
    assert "1 × BD-25 (0% full)" in s.res["discs"].text() and "1 × DVD-5" in s.res["discs"].text()
    assert {r[0] for r in s.type_model.rows} == {"Images", "Videos", "Documents"}
    assert "files listed" in s.last.text() and "hashed" in s.last.text()       # last-scan line moved into Results

    # staging the Videos set reserves it at once; marking it burned keeps it out
    b = wf.burn
    b.mask.setText("Videos")
    b.out.setText(str(wf.out))
    b.build()
    assert "4 files" in s.res["eligible"].text()                                # planned only: nothing reserved yet
    b.export(selected_only=False)
    wait(b.exportingChanged, lambda on: on is False)
    assert "1 file " in s.res["archived"].text() and "3 files" in s.res["eligible"].text()
    wf.discs.refresh()
    wf.discs.view.selectRow(0)
    wf.discs.mark_burned()
    assert "1 file " in s.res["archived"].text() and "3 files" in s.res["eligible"].text()
    assert {r[0] for r in s.type_model.rows} == {"Images", "Documents"}

    # disabling the sources empties the numbers (sources edit -> results refresh)
    wf.sources.model.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    wf.sources.model.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert s.res["scanned"].text() == "–"
