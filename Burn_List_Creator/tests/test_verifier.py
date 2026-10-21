import os
import threading

import pytest

from core import db, exporter, planner, verifier
from core.scanner import Scanner

SETTINGS = {"workers": 2, "chunk_mb": 1, "exclusions": []}


@pytest.fixture
def disc(tmp_path):
    dbp = tmp_path / "t.db"
    conn = db.connect(dbp)
    m = tmp_path / "m"
    for name, data in [("a.jpg", b"A" * 3000), ("b.png", b"B" * 2000), ("c.txt", b"C" * 10)]:
        (m / "x").mkdir(parents=True, exist_ok=True)
        (m / "x" / name).write_bytes(data)
    db.add_root(conn, m, "M", 10)
    Scanner(dbp, SETTINGS).scan()
    ids = planner.save_plan(conn, planner.build_plan(conn, "BD-25"))
    res = exporter.export_disc(conn, ids[0], tmp_path / "out")
    assert res.ok
    expected = {r["disc_path"]: r["hash"] for r in exporter.disc_rows(conn, ids[0])}
    yield res, expected, conn, ids[0]
    conn.close()


def test_good_disc_passes_even_with_db_cross_check(disc):
    res, expected, _, _ = disc
    out = verifier.verify_folder(res.folder, expected)
    assert out.passed and out.ok == out.listed == 3 and not out.problems and not out.unexpected


def test_corruption_missing_and_extra_are_reported(disc):
    res, expected, _, _ = disc
    folder = res.folder
    with open(os.path.join(folder, "a.jpg"), "r+b") as f:        # flip a byte: same size, wrong hash
        f.seek(100)
        f.write(b"Z")
    os.remove(os.path.join(folder, "b.png"))
    with open(os.path.join(folder, "stray.tmp"), "wb") as f:
        f.write(b"junk")
    out = verifier.verify_folder(folder, expected)
    assert not out.passed and out.ok == 1
    assert out.missing == ["b.png"]
    assert [n for n, _ in out.mismatch] == ["a.jpg"] and "hash" in out.mismatch[0][1]
    assert out.unexpected == ["stray.tmp"]


def test_truncated_file_caught_by_size(disc):
    res, _, _, _ = disc
    with open(os.path.join(res.folder, "c.txt"), "wb") as f:
        f.write(b"short")
    out = verifier.verify_folder(res.folder)
    assert [n for n, _ in out.mismatch] == ["c.txt"] and "size" in out.mismatch[0][1]


def test_wrong_disc_does_not_pass(disc):
    res, expected, _, _ = disc
    other = dict(expected)
    other["a.jpg"] = "0" * 64                                    # DB says a different file for that name
    other["extra_in_db.bin"] = "1" * 64
    out = verifier.verify_folder(res.folder, other)
    assert not out.passed and sorted(out.not_this_disc) == ["a.jpg", "extra_in_db.bin"]


def test_no_manifest_and_bad_manifest(tmp_path, disc):
    with pytest.raises(verifier.VerifyError, match="Can't read"):
        verifier.verify_folder(tmp_path)
    res, _, _, _ = disc
    open(os.path.join(res.folder, exporter.MANIFEST_NAME), "w").write("foo,bar\n1,2\n")
    with pytest.raises(verifier.VerifyError, match="doesn't look like"):
        verifier.verify_folder(res.folder)


def test_cancel_and_progress(disc):
    res, expected, _, _ = disc
    seen = []
    out = verifier.verify_folder(res.folder, expected, progress_cb=lambda p: seen.append(p.bytes_done))
    assert seen and all(type(x) is int for x in seen) and seen[-1] == 5010
    ev = threading.Event()
    ev.set()
    assert verifier.verify_folder(res.folder, expected, cancel=ev).cancelled


def test_mark_verified_helper(disc):
    _, _, conn, did = disc
    db.set_disc_status(conn, did, "burned")
    db.mark_verified(conn, did)
    row = conn.execute("SELECT status, verified_at FROM discs WHERE id=?", (did,)).fetchone()
    assert row["status"] == "verified" and row["verified_at"]
    with pytest.raises(ValueError):
        db.mark_verified(conn, 9999)
