"""Phase 5 UI: Verify Disc flow on the Discs tab, and the Settings dialog."""
import os

import pytest
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from core import db
from core.filetypes import PRESETS
from ui import settings_dialog as sd
from ui import verify_dialog
from ui.main_window import MainWindow
from ui.settings_dialog import SettingsDialog, presets_to_text, text_to_presets


@pytest.fixture
def wf(app, tmp_path, monkeypatch):
    src = tmp_path / "src"
    for name, data in [("a.jpg", b"A" * 3000), ("b.png", b"B" * 2000), ("c.txt", b"C" * 40)]:
        (src / "sub").mkdir(parents=True, exist_ok=True)
        (src / "sub" / name).write_bytes(data)
    infos, warns = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a[2]))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warns.append(a[2]))
    w = MainWindow(tmp_path / "t.db", tmp_path / "settings.json", "test")
    w.infos, w.warns, w.src, w.out = infos, warns, src, tmp_path / "out"
    w.show()
    yield w
    w.scan.shutdown()
    w.burn.shutdown()
    w.conn.close()
    w.deleteLater()


def wait(signal, ms=20000):
    loop = QEventLoop()
    signal.connect(loop.quit)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def staged_disc(w):
    w.sources._add(str(w.src))
    w.scan.start()
    wait(w.scan.scanFinished)
    w.burn.out.setText(str(w.out))
    w.burn.build()
    w.burn.export(selected_only=False)
    loop = QEventLoop()
    w.burn.exportingChanged.connect(lambda on: loop.quit() if not on else None)
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    w.discs.refresh()
    w.discs.view.selectRow(0)
    return db.list_discs(w.conn)[0]


def run_verify(w, monkeypatch, folder):
    """Point the folder picker at `folder` and make the modal dialog run to completion without blocking."""
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(folder)))
    seen = {}

    def fake_exec(self):
        seen["dlg"] = self
        loop = QEventLoop()
        self.worker.done.connect(loop.quit)                   # finished with a result...
        self.worker.failed.connect(loop.quit)                 # ...or could not run (e.g. no manifest)
        QTimer.singleShot(20000, loop.quit)
        self.worker.start()
        loop.exec()
        self.worker.wait(5000)
        return 1

    monkeypatch.setattr(verify_dialog.VerifyDialog, "exec", fake_exec)
    w.discs.verify()
    return seen["dlg"]


def test_staged_folder_check_does_not_change_status(wf, monkeypatch):
    disc = staged_disc(wf)
    assert disc["status"] == "staged" and wf.discs.btn_verify.isEnabled()
    dlg = run_verify(wf, monkeypatch, disc["folder"])
    assert dlg.result_obj.passed and dlg.result_obj.ok == 3
    assert db.list_discs(wf.conn)[0]["status"] == "staged"            # pre-burn check: no status change
    assert wf.infos and "after you burn" in wf.infos[-1]


def test_burned_disc_verified_and_damage_detected(wf, monkeypatch):
    disc = staged_disc(wf)
    wf.discs.mark_burned()
    wf.discs.view.selectRow(0)
    dlg = run_verify(wf, monkeypatch, disc["folder"])
    assert dlg.result_obj.passed
    row = db.list_discs(wf.conn)[0]
    assert row["status"] == "verified" and row["verified_at"]
    assert not wf.discs.btn_delete.isEnabled()                         # verified = permanent history

    # a damaged copy of the disc must NOT stay verified-clean: status unchanged, problem listed
    with open(os.path.join(disc["folder"], "a.jpg"), "r+b") as f:
        f.seek(10)
        f.write(b"X")
    db.set_disc_status(wf.conn, disc["id"], "burned")
    wf.discs.refresh()
    wf.discs.view.selectRow(0)
    dlg = run_verify(wf, monkeypatch, disc["folder"])
    assert not dlg.result_obj.passed and [n for n, _ in dlg.result_obj.mismatch] == ["a.jpg"]
    assert db.list_discs(wf.conn)[0]["status"] == "burned"
    assert dlg.table.rowCount() == 1 and dlg.table.item(0, 0).text() == "DAMAGED"


def test_verify_wrong_disc_does_not_verify(wf, monkeypatch, tmp_path):
    disc = staged_disc(wf)
    wf.discs.mark_burned()
    wf.discs.view.selectRow(0)
    other = tmp_path / "other_disc"
    other.mkdir()
    (other / "x.bin").write_bytes(b"x" * 10)
    import csv
    with open(other / "MANIFEST.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["hash", "size", "disc_path", "original_name", "source_path"])
        import core.hasher as h
        w.writerow([h.hash_file(other / "x.bin"), 10, "x.bin", "x.bin", "z"])
    dlg = run_verify(wf, monkeypatch, other)
    assert not dlg.result_obj.passed and dlg.result_obj.not_this_disc
    assert db.list_discs(wf.conn)[0]["status"] == "burned"


def test_verify_folder_without_manifest_shows_the_reason(wf, monkeypatch, tmp_path):
    staged_disc(wf)
    empty = tmp_path / "blank_disc"
    empty.mkdir()
    dlg = run_verify(wf, monkeypatch, empty)
    assert dlg.result_obj is None and "MANIFEST.csv" in dlg.status.text()


# ── settings ─────────────────────────────────────────────────────────────────

def test_presets_text_round_trip_and_validation():
    assert text_to_presets(presets_to_text(PRESETS))["Videos"] == ", ".join(
        x.strip() for x in PRESETS["Videos"].split(","))
    assert text_to_presets("Mine = mp4, .mov")["Mine"] == "*.mp4, *.mov" and "All Files" in text_to_presets("")
    for bad in ("no equals sign", " = *.x", "Other = *.x", "Name =  "):
        with pytest.raises(ValueError):
            text_to_presets(bad)


def test_settings_dialog_saves_values(app, tmp_path, monkeypatch):
    cfg = {"workers": 4, "chunk_mb": 4, "exclusions": ["*.tmp"], "min_size": 0, "max_size": 0, "margin_pct": 2.0,
           "media": "BD-25", "output_dir": "", "exclude_burned": True, "presets": dict(PRESETS)}
    d = SettingsDialog(cfg)
    d.workers.setValue(2)
    d.min_mb.setValue(0.5)
    d.excl.setPlainText("Thumbs.db\n\n  *.bak  \n")
    d.media.setCurrentIndex(d.media.findData("DVD-9"))
    d.margin.setValue(3.5)
    d.chk_burned.setChecked(False)
    d.presets.setPlainText("Raw = *.cr2, *.nef")
    d._save()
    assert cfg["workers"] == 2 and cfg["min_size"] == 500_000 and cfg["max_size"] == 0
    assert cfg["exclusions"] == ["Thumbs.db", "*.bak"] and cfg["media"] == "DVD-9" and cfg["margin_pct"] == 3.5
    assert cfg["exclude_burned"] is False and set(cfg["presets"]) == {"All Files", "Raw"}

    warns = []
    monkeypatch.setattr(sd.QMessageBox, "warning", lambda *a, **k: warns.append(a[2]))
    d2 = SettingsDialog(cfg)
    d2.presets.setPlainText("oops")
    d2.min_mb.setValue(10)
    d2.max_mb.setValue(5)
    before = dict(cfg)
    d2._save()
    assert warns and "Name = " in warns[0] and cfg == before                 # rejected: cfg untouched
    d2.presets.setPlainText("Raw = *.cr2")
    d2._save()
    assert len(warns) == 2 and "smaller" in warns[1] and cfg == before


def test_settings_reach_the_tabs(wf, monkeypatch):
    def fake_exec(self):
        self.workers.setValue(7)
        self.margin.setValue(4.0)
        self.presets.setPlainText("Raw = *.cr2, *.nef")
        self._save()
        return 1

    monkeypatch.setattr(sd.SettingsDialog, "exec", fake_exec)
    wf.open_settings()
    assert wf.scan.workers.value() == 7 and wf.burn.margin.value() == 4.0
    for picker in (wf.scan.mask, wf.burn.mask):
        names = [picker.preset.itemText(i) for i in range(picker.preset.count())]
        assert "Raw" in names and "Videos" not in names
    wf.scan.mask._chosen(wf.scan.mask.preset.findText("Raw"))
    assert wf.scan.mask.text() == "*.cr2, *.nef"
    assert (wf.src.parent / "settings.json").exists()                          # persisted next to the DB
