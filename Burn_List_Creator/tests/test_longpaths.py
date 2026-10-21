"""Paths over Windows' 260-character limit must work end to end (scan, hash, export, verify)."""
import os
import shutil
import sys

import pytest

from core import db, exporter, hasher, planner, verifier
from core.paths import long_path
from core.scanner import Scanner

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows long-path handling")

SETTINGS = {"workers": 2, "chunk_mb": 1, "exclusions": []}


@pytest.fixture
def deep(tmp_path):
    root = tmp_path / "src"
    sub = root
    for i in range(7):
        sub = sub / (f"level{i}_" + "d" * 40)                      # ~47 chars per level -> well past 260
    long_name = "n" * 247 + ".jpg"                                # a 251-char source file name
    os.makedirs(long_path(sub))
    for name, data in [(long_name, b"X" * 5000), ("short.txt", b"S" * 50)]:
        with open(long_path(sub / name), "wb") as f:
            f.write(data)
    assert len(str(sub / long_name)) > 300
    yield tmp_path, root, long_name
    shutil.rmtree(long_path(tmp_path), ignore_errors=True)         # pytest's own cleanup can't delete these


def test_scan_export_verify_over_long_paths(deep):
    tmp, root, long_name = deep
    dbp = tmp / "t.db"
    conn = db.connect(dbp)
    db.add_root(conn, root, "Deep")
    res = Scanner(dbp, SETTINGS).scan()
    assert res.files_seen == 2 and res.files_hashed == 2 and res.errors == 0
    assert conn.execute("SELECT COUNT(*) FROM files WHERE hash IS NULL").fetchone()[0] == 0
    assert db.summary(conn)["total_files"] == 2

    plan = planner.build_plan(conn, "BD-25")
    names = sorted(f.disc_name for d in plan.discs for f in d.files)
    assert "short.txt" in names and all(len(n) <= 250 for n in names)
    assert any(n.endswith(".jpg") and len(n) == 250 for n in names)         # truncated, extension kept
    ids = planner.save_plan(conn, plan)

    out = tmp / ("out_" + "o" * 60)                                         # deep-ish output folder
    r = exporter.export_disc(conn, ids[0], out)
    assert r.ok and r.copied == 2, r.failed
    folder = r.folder
    on_disc = sorted(os.listdir(long_path(folder)))
    assert "MANIFEST.csv" in on_disc and len(on_disc) == 3
    assert any(len(n) == 250 for n in on_disc)                               # the 250-char name really exists

    expected = {x["disc_path"]: x["hash"] for x in exporter.disc_rows(conn, ids[0])}
    v = verifier.verify_folder(folder, expected)
    assert v.passed and v.ok == 2
    conn.close()


def test_long_path_helper_is_idempotent_and_leaves_short_paths(tmp_path):
    short = str(tmp_path / "a.txt")
    assert long_path(short) == short
    p = "C:\\" + "x" * 300
    lp = long_path(p)
    assert lp.startswith("\\\\?\\") and long_path(lp) == lp
    assert long_path("\\\\server\\share\\" + "y" * 300).startswith("\\\\?\\UNC\\server\\share")
    assert hasher.hash_file(__file__) == hasher.hash_file(long_path(__file__))
