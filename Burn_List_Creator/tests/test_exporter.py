import csv
import os
import threading
from collections import namedtuple

import pytest

from core import db, exporter, hasher, planner
from core.scanner import Scanner

SETTINGS = {"workers": 2, "chunk_mb": 1, "exclusions": []}


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def read_csv(p):
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def staged(tmp_path):
    dbp = tmp_path / "t.db"
    conn = db.connect(dbp)
    m, b = tmp_path / "master", tmp_path / "backup"
    write(m / "pics" / "a.jpg", b"A" * 3000)
    write(b / "old" / "a_copy.jpg", b"A" * 3000)                 # duplicate -> skipped_duplicates.csv
    write(m / "vid" / "clip.mp4", b"V" * 5000)
    write(m / "vid2" / "clip.mp4", b"W" * 4000)                  # name collision -> "clip (2).mp4"
    write(m / "unicode_é.txt", b"U" * 10)
    db.add_root(conn, m, "Master", 10)
    db.add_root(conn, b, "Backup", 50)
    Scanner(dbp, SETTINGS).scan()
    ids = planner.save_plan(conn, planner.build_plan(conn, "BD-25"))
    yield namedtuple("S", "conn tmp ids m b")(conn, tmp_path, ids, m, b)
    conn.close()


def test_export_round_trip(staged):
    conn, out = staged.conn, staged.tmp / "out"
    res = exporter.export_disc(conn, staged.ids[0], out)
    assert res.ok and res.copied == 4 and not res.failed
    folder = out / res.label
    assert sorted(p.name for p in folder.iterdir()) == ["MANIFEST.csv", "a.jpg", "clip (2).mp4", "clip.mp4", "unicode_é.txt"]
    assert not any(p.is_dir() for p in folder.iterdir())                       # flat
    rows = read_csv(out / f"{res.label}_manifest.csv")
    assert (folder / "MANIFEST.csv").read_bytes() == (out / f"{res.label}_manifest.csv").read_bytes()
    assert {r["disc_path"] for r in rows} == {"a.jpg", "clip.mp4", "clip (2).mp4", "unicode_é.txt"}
    for r in rows:                                                              # manifest round-trips
        assert hasher.hash_file(folder / r["disc_path"]) == r["hash"]
        assert int(r["size"]) == (folder / r["disc_path"]).stat().st_size
        assert r["original_name"] == os.path.basename(r["source_path"]) and os.path.exists(r["source_path"])
    files_txt = (out / f"{res.label}_files.txt").read_text(encoding="utf-8").split("\n")
    assert len([l for l in files_txt if l]) == 4
    skipped = read_csv(out / f"{res.label}_skipped_duplicates.csv")
    assert len(skipped) == 1 and skipped[0]["kept_disc_path"] == "a.jpg"
    assert skipped[0]["duplicate_source_path"].endswith("a_copy.jpg")
    assert conn.execute("SELECT status FROM discs WHERE id=?", (staged.ids[0],)).fetchone()[0] == "staged"
    # mtime preserved for the archive
    src = staged.m / "pics" / "a.jpg"
    assert (folder / "a.jpg").stat().st_mtime_ns == src.stat().st_mtime_ns


def test_reexport_resumes_without_recopy(staged):
    out = staged.tmp / "out"
    exporter.export_disc(staged.conn, staged.ids[0], out)
    res = exporter.export_disc(staged.conn, staged.ids[0], out)                # staged discs may be re-exported
    assert res.ok and res.copied == 0 and res.resumed == 4


def test_source_changed_since_scan_is_flagged_not_shipped(staged):
    write(staged.m / "pics" / "a.jpg", b"Z" * 3000)                            # same size, new content
    res = exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out")
    assert not res.ok and [f[0] for f in res.failed] == ["a.jpg"] and "changed" in res.failed[0][1]
    assert not (staged.tmp / "out" / res.label / "a.jpg").exists()
    assert staged.conn.execute("SELECT status FROM discs WHERE id=?", (staged.ids[0],)).fetchone()[0] == "planned"
    assert "a.jpg" not in (staged.tmp / "out" / f"{res.label}_manifest.csv").read_text(encoding="utf-8-sig")


def test_missing_source_is_reported(staged):
    os.remove(staged.m / "vid" / "clip.mp4")
    res = exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out")
    assert not res.ok and any("missing" in why for _, why in res.failed)


def test_cancel_stops_and_does_not_stage(staged):
    cancel = threading.Event()
    cancel.set()
    res = exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out", cancel=cancel)
    assert res.cancelled and not res.ok
    assert staged.conn.execute("SELECT status FROM discs WHERE id=?", (staged.ids[0],)).fetchone()[0] == "planned"


def test_burned_disc_refused_and_low_space_refused(staged, monkeypatch):
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(exporter.shutil, "disk_usage", lambda p: Usage(10, 10, 100))
    with pytest.raises(exporter.ExportError, match="not enough space"):
        exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out")
    db.set_disc_status(staged.conn, staged.ids[0], "burned")
    with pytest.raises(exporter.ExportError, match="already burned"):
        exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out")


def test_progress_reports_plain_ints(staged):
    seen = []
    exporter.export_disc(staged.conn, staged.ids[0], staged.tmp / "out", progress_cb=lambda p: seen.append(p.bytes_done))
    assert seen and all(type(x) is int for x in seen) and seen[-1] == 12010
