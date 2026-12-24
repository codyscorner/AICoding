import hashlib
import os
import threading

import pytest

from core import db
from core import scanner as scanner_mod
from core.scanner import Scanner

SETTINGS = {"workers": 2, "chunk_mb": 1, "exclusions": ["Thumbs.db", "*.tmp"]}


def write(path, data: bytes, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


@pytest.fixture
def env(tmp_path):
    dbp = tmp_path / "t.db"
    conn = db.connect(dbp)
    yield tmp_path, dbp, conn
    conn.close()


def scan(dbp, **kw):
    return Scanner(dbp, kw.pop("settings", SETTINGS), **kw).scan()


def make_two_roots(env):
    tmp, dbp, conn = env
    a, b = tmp / "master", tmp / "backup"
    write(a / "pic1.jpg", b"AAA" * 1000, 1_000_000)
    write(a / "sub" / "doc.txt", b"unique doc")
    write(b / "copy_of_pic1.jpg", b"AAA" * 1000, 2_000_000)      # duplicate of master/pic1.jpg
    write(b / "x" / "pic1.jpg", b"AAA" * 1000, 3_000_000)        # third copy
    write(b / "other.bin", b"B" * 5000)
    ra = db.add_root(conn, a, "Master", priority=10)
    rb = db.add_root(conn, b, "Backup", priority=50)
    return a, b, ra, rb


def test_hashes_and_dup_rank(env):
    tmp, dbp, conn = env
    a, b, ra, rb = make_two_roots(env)
    res = scan(dbp)
    assert res.files_seen == 5 and res.files_hashed == 5 and res.errors == 0
    want = hashlib.blake2b(b"AAA" * 1000, digest_size=32).hexdigest()
    rows = conn.execute("SELECT * FROM file_ranked WHERE hash=? ORDER BY dup_rank", (want,)).fetchall()
    assert len(rows) == 3 and all(r["copies"] == 3 for r in rows)
    assert rows[0]["root_path"].endswith("master") and rows[0]["dup_rank"] == 1   # root priority wins
    t = db.summary(conn)
    assert t["total_files"] == 5 and t["unique_hashes"] == 3 and t["duplicate_files"] == 2
    assert t["reclaimable_bytes"] == 2 * 3000
    assert [g["hash"] for g in db.duplicate_groups(conn)] == [want]


def test_rescan_hashes_nothing_then_rehashes_changed(env):
    tmp, dbp, conn = env
    a, b, *_ = make_two_roots(env)
    scan(dbp)
    res = scan(dbp)
    assert res.files_hashed == 0 and res.bytes_hashed == 0 and res.files_seen == 5
    write(a / "sub" / "doc.txt", b"changed content!!")             # new size + mtime
    res = scan(dbp)
    assert res.files_hashed == 1
    h = conn.execute("SELECT hash FROM files WHERE relpath LIKE '%doc.txt'").fetchone()["hash"]
    assert h == hashlib.blake2b(b"changed content!!", digest_size=32).hexdigest()


def test_missing_flag_and_reappear(env):
    tmp, dbp, conn = env
    a, b, *_ = make_two_roots(env)
    scan(dbp)
    gone = b / "other.bin"
    data = gone.read_bytes()
    gone.unlink()
    scan(dbp)
    assert conn.execute("SELECT missing FROM files WHERE relpath='other.bin'").fetchone()[0] == 1
    assert db.summary(conn)["total_files"] == 4                    # missing rows leave the view
    write(gone, data)
    scan(dbp)
    assert conn.execute("SELECT missing FROM files WHERE relpath='other.bin'").fetchone()[0] == 0


def test_offline_root_does_not_mark_missing(env):
    tmp, dbp, conn = env
    a, b, *_ = make_two_roots(env)
    scan(dbp)
    os.rename(b, tmp / "unplugged")
    res = scan(dbp)
    assert res.offline_roots and conn.execute("SELECT COUNT(*) FROM files WHERE missing=1").fetchone()[0] == 0


def test_unreadable_file_goes_to_scan_errors(env, monkeypatch):
    tmp, dbp, conn = env
    make_two_roots(env)
    real = scanner_mod.hash_file

    def flaky(path, **kw):
        if str(path).endswith("other.bin"):
            raise PermissionError("access denied")
        return real(path, **kw)

    monkeypatch.setattr(scanner_mod, "hash_file", flaky)
    res = scan(dbp)
    assert res.errors == 1 and res.files_hashed == 4
    err = conn.execute("SELECT relpath, message FROM scan_errors").fetchone()
    assert err["relpath"] == "other.bin" and "access denied" in err["message"]
    # pass 1 still listed it (hash NULL = pending), but it never shows up as a dupe candidate
    row = conn.execute("SELECT hash FROM files WHERE relpath='other.bin'").fetchone()
    assert row is not None and row["hash"] is None
    assert conn.execute("SELECT COUNT(*) FROM file_ranked WHERE relpath='other.bin'").fetchone()[0] == 0
    monkeypatch.setattr(scanner_mod, "hash_file", real)
    assert scan(dbp).files_hashed == 1                              # retried (and fixed) on the next scan


def test_exclusions_and_min_size(env):
    tmp, dbp, conn = env
    r = tmp / "r"
    write(r / "keep.dat", b"x" * 100)
    write(r / "Thumbs.db", b"junk")
    write(r / "a.tmp", b"junk2")
    write(r / "tiny.dat", b"z")
    db.add_root(conn, r)
    res = scan(dbp, settings={**SETTINGS, "min_size": 10})
    assert res.files_seen == 1


def test_cancel_leaves_consistent_db_and_resumes(env, monkeypatch):
    tmp, dbp, conn = env
    r = tmp / "many"
    for i in range(40):
        write(r / f"f{i}.bin", os.urandom(2000) + bytes([i]))
    db.add_root(conn, r)
    cancel = threading.Event()
    real, calls = scanner_mod.hash_file, {"n": 0}

    def cancelling(path, **kw):                    # deterministic: cancel during the 5th file
        calls["n"] += 1
        if calls["n"] == 5:
            cancel.set()
        return real(path, **kw)

    monkeypatch.setattr(scanner_mod, "hash_file", cancelling)
    res = Scanner(dbp, {**SETTINGS, "workers": 1}, cancel=cancel).scan()
    assert res.cancelled
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # pass 1 had finished: the full list is in the DB, some rows still waiting for a hash
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 40
    assert conn.execute("SELECT COUNT(*) FROM files WHERE missing=1").fetchone()[0] == 0
    hashed = conn.execute("SELECT COUNT(*) FROM files WHERE hash IS NOT NULL").fetchone()[0]
    assert 0 < hashed < 40
    monkeypatch.setattr(scanner_mod, "hash_file", real)
    res2 = scan(dbp)                                               # resumes: hashes ONLY the pending rows
    assert not res2.cancelled and res2.files_hashed == 40 - hashed
    assert conn.execute("SELECT COUNT(*) FROM files WHERE hash IS NULL").fetchone()[0] == 0


def test_junk_timestamps_do_not_crash_the_scan(env):
    """Real data: B:\\Pictures had JPGs stamped with the max Windows FILETIME (year ~30800), which overflowed
    SQLite's 64-bit integer and killed the whole scan."""
    tmp, dbp, conn = env
    r = tmp / "junk"
    write(r / "future.jpg", b"F" * 100)
    write(r / "ancient.jpg", b"A" * 100)
    write(r / "normal.jpg", b"N" * 100)
    try:
        os.utime(r / "future.jpg", ns=(0, 910_692_730_085 * 10**9))      # year ~30800
        os.utime(r / "ancient.jpg", ns=(0, -11_644_473_600 * 10**9))      # 1601-01-01
    except (OverflowError, OSError, ValueError):
        pytest.skip("this OS/Python can't set such timestamps")
    db.add_root(conn, r)
    res = scan(dbp)
    assert res.files_seen == 3 and res.files_hashed == 3 and res.errors == 0
    assert db.summary(conn)["total_files"] == 3
    # junk dates are stored as "now" (user's rule), so the copy on a disc gets a sane date, not 2262
    import time
    for row in conn.execute("SELECT mtime_ns FROM files WHERE relpath IN ('future.jpg','ancient.jpg')"):
        assert abs(row["mtime_ns"] - time.time_ns()) < 5 * 60 * 10**9
    first = {r["relpath"]: r["mtime_ns"] for r in conn.execute("SELECT relpath, mtime_ns FROM files")}
    assert scan(dbp).files_hashed == 0                                   # no endless rehash: "now" is not recomputed
    assert {r["relpath"]: r["mtime_ns"] for r in conn.execute("SELECT relpath, mtime_ns FROM files")} == first
    # a real change is still noticed: different size, date still junk
    write(r / "future.jpg", b"F" * 250)
    os.utime(r / "future.jpg", ns=(0, 910_692_730_085 * 10**9))
    assert scan(dbp).files_hashed == 1
    # and a file whose date later becomes normal (it was rewritten) is re-hashed once
    write(r / "ancient.jpg", b"A" * 100)
    assert scan(dbp).files_hashed == 1 and scan(dbp).files_hashed == 0


def test_each_path_listed_once(env):
    tmp, dbp, conn = env
    make_two_roots(env)
    scan(dbp), scan(dbp), scan(dbp)
    n = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    assert n == 5 and conn.execute("SELECT COUNT(DISTINCT root_id || '|' || relpath) FROM files").fetchone()[0] == 5


def test_scan_include_masks_and_widening(env):
    tmp, dbp, conn = env
    r = tmp / "mix"
    write(r / "a.mp4", b"v" * 50)
    write(r / "b.jpg", b"i" * 50)
    write(r / "c.txt", b"t" * 50)
    db.add_root(conn, r)
    assert scan(dbp, settings={**SETTINGS, "scan_include": ["Videos"]}).files_seen == 1
    assert scan(dbp, settings={**SETTINGS, "scan_include": ["Videos", "*.jpg"]}).files_seen == 2
    assert scan(dbp, settings={**SETTINGS, "scan_include": ["mp4"]}).files_seen == 1          # bare extension
    assert scan(dbp).files_seen == 3                                                          # no mask = all


def test_keep_override_wins_and_falls_back(env):
    tmp, dbp, conn = env
    a, b, ra, rb = make_two_roots(env)
    scan(dbp)
    h = db.duplicate_groups(conn)[0]["hash"]
    backup_copy = [m for m in db.group_members(conn, h) if m["root_path"].endswith("backup")][0]
    db.set_keep_override(conn, h, backup_copy["id"])
    assert db.group_members(conn, h)[0]["id"] == backup_copy["id"]
    conn.execute("UPDATE files SET missing=1 WHERE id=?", (backup_copy["id"],))   # override vanishes
    conn.commit()
    assert db.group_members(conn, h)[0]["root_path"].endswith("master")


def test_overlapping_roots_refused(env):
    tmp, dbp, conn = env
    (tmp / "a" / "b").mkdir(parents=True)
    db.add_root(conn, tmp / "a")
    with pytest.raises(ValueError):
        db.add_root(conn, tmp / "a" / "b")
    with pytest.raises(ValueError):
        db.add_root(conn, tmp)


def test_migration_sets_user_version(env):
    tmp, dbp, conn = env
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("SELECT value FROM meta WHERE key='hash_algo'").fetchone()[0] == "blake2b-256"
