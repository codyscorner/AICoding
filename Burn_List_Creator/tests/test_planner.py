import os

import pytest

from core import db, media, planner
from core.planner import MAX_NAME, make_disc_name, save_plan
from core.scanner import Scanner

SETTINGS = {"workers": 2, "chunk_mb": 1, "exclusions": []}


# ── make_disc_name ────────────────────────────────────────────────────────────

def test_long_name_truncated_keeps_extension():
    n = make_disc_name("x" * 300 + ".jpg", set())
    assert len(n) == MAX_NAME and n.endswith(".jpg")


def test_collisions_numbered_like_windows():
    taken = set()
    assert [make_disc_name(f"d{i}/IMG_0001.jpg", taken) for i in range(3)] == \
        ["IMG_0001.jpg", "IMG_0001 (2).jpg", "IMG_0001 (3).jpg"]


def test_case_only_collision_separated():
    taken = set()
    assert make_disc_name("A.JPG", taken) == "A.JPG"
    assert make_disc_name("a.jpg", taken) == "a (2).jpg"


def test_identical_truncations_get_numbered_within_250():
    taken = set()
    a = make_disc_name("y" * 400 + "_one.png", taken)
    b = make_disc_name("y" * 400 + "_two.png", taken)
    assert a != b and b.endswith(" (2).png") and len(b) <= MAX_NAME      # same 250-char truncation -> numbered
    long1 = make_disc_name("z" * 300 + ".dat", taken)
    long2 = make_disc_name("z" * 300 + ".dat", taken)
    assert long1 != long2 and long2.endswith(" (2).dat") and len(long2) <= MAX_NAME


def test_illegal_reserved_and_trailing():
    taken = set()
    assert make_disc_name('a<b>c:d"e|f?g*.txt', taken) == "a_b_c_d_e_f_g_.txt"
    assert make_disc_name("CON.txt", taken) == "_CON.txt"
    assert make_disc_name("name. .", taken) == "name"
    assert make_disc_name("sub\\dir\\file.bin", taken) == "file.bin"


def test_utf16_length_counts_emoji_as_two():
    n = make_disc_name("😀" * 200 + ".jpg", set())
    assert planner._u16(n) <= MAX_NAME and n.endswith(".jpg")


def test_unique_case_insensitive_across_many():
    taken = set()
    names = [make_disc_name("Same.TXT" if i % 2 else "same.txt", taken) for i in range(10)]
    assert len({n.lower() for n in names}) == 10


# ── planning ──────────────────────────────────────────────────────────────────

def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


@pytest.fixture
def lib(tmp_path):
    dbp = tmp_path / "t.db"
    conn = db.connect(dbp)
    m, b = tmp_path / "master", tmp_path / "backup"
    write(m / "pics" / "a.jpg", b"A" * 3000)
    write(b / "old" / "a_copy.jpg", b"A" * 3000)                 # duplicate of a.jpg
    write(m / "pics" / "b.png", b"B" * 2000)
    write(m / "vid" / "clip.mp4", b"V" * 5000)
    write(m / "vid2" / "clip.mp4", b"W" * 4000)                  # same NAME, different content
    write(m / "notes.txt", b"N" * 100)
    db.add_root(conn, m, "Master", 10)
    db.add_root(conn, b, "Backup", 50)
    Scanner(dbp, SETTINGS).scan()
    yield conn, tmp_path
    conn.close()


def small_media(monkeypatch, usable):
    monkeypatch.setattr(media, "FIXED_RESERVE", 0)
    monkeypatch.setitem(media.PRESETS, "TINY", usable + 0)       # margin 0 -> usable == nominal


def test_every_unique_hash_once_and_dupes_skipped(lib):
    conn, _ = lib
    plan = planner.build_plan(conn, "BD-25")
    files = [f for d in plan.discs for f in d.files]
    assert len(files) == 5 and len({f.hash for f in files}) == 5
    assert plan.duplicates_skipped == 1
    kept = next(f for f in files if f.hash == next(g["hash"] for g in db.duplicate_groups(conn)))
    assert kept.root_label == "Master"                          # priority 10 beats 50
    names = [f.disc_name for f in files]
    assert "clip.mp4" in names and "clip (2).mp4" in names and all("\\" not in n for n in names)


def test_bin_packing_never_exceeds_capacity(lib, monkeypatch):
    conn, _ = lib
    small_media(monkeypatch, 12000)                  # costs: 9096, 8096, 7096, 6096, 4196 -> needs several discs
    plan = planner.build_plan(conn, "TINY", margin_pct=0)
    assert len(plan.discs) >= 2 and not plan.too_large
    for d in plan.discs:
        assert d.used <= d.capacity
        assert d.used == sum(media.file_cost(f.size) for f in d.files)
    assert len({f.hash for d in plan.discs for f in d.files}) == 5


def test_oversize_reported_not_dropped(lib, monkeypatch):
    conn, _ = lib
    small_media(monkeypatch, 9000)                               # the 5000-byte clip costs 9096: can never fit
    plan = planner.build_plan(conn, "TINY", margin_pct=0)
    assert [(os.path.basename(f.relpath), f.size) for f in plan.too_large] == [("clip.mp4", 5000)]
    assert len({f.hash for d in plan.discs for f in d.files}) + len(plan.too_large) == 5


def test_only_filters_by_type_and_kinds_do_not_clobber(lib):
    conn, _ = lib
    vids = planner.build_plan(conn, "BD-25", only=["Videos"])
    pics = planner.build_plan(conn, "BD-25", only=["Images"])
    assert vids.kind == "Videos" and pics.kind == "Images"
    assert {os.path.basename(f.relpath) for d in vids.discs for f in d.files} == {"clip.mp4"}
    assert {os.path.basename(f.relpath)[-4:] for d in pics.discs for f in d.files} == {".jpg", ".png"}
    assert vids.filtered_out == 3
    save_plan(conn, vids)
    save_plan(conn, pics)                                        # must not delete the Videos plan
    kinds = sorted(d["kind"] for d in db.list_discs(conn))
    assert kinds == ["Images", "Videos"]
    save_plan(conn, vids)                                        # re-plan same kind replaces, not stacks
    assert sorted(d["kind"] for d in db.list_discs(conn)) == ["Images", "Videos"]


def test_labels_and_replan_numbering(lib, monkeypatch):
    conn, _ = lib
    small_media(monkeypatch, 9000)
    plan = planner.build_plan(conn, "TINY", margin_pct=0)
    save_plan(conn, plan)
    labels = [d["label"] for d in db.list_discs(conn)]
    assert all(l.startswith("Archive_") for l in labels) and labels == sorted(labels)
    assert labels[0].endswith("_01")


def test_staged_reserved_and_burned_excluded(lib):
    conn, _ = lib
    plan = planner.build_plan(conn, "BD-25")
    ids = save_plan(conn, plan)
    assert planner.build_plan(conn, "BD-25").already_archived == 0       # 'planned' is replaceable
    db.set_disc_status(conn, ids[0], "staged")
    p2 = planner.build_plan(conn, "BD-25")
    assert p2.already_archived == 5 and not p2.discs                      # staged = reserved
    assert len(planner.build_plan(conn, "BD-25", reserve_staged=False).discs) == 1
    db.set_disc_status(conn, ids[0], "burned")
    assert planner.build_plan(conn, "BD-25").already_archived == 5
    assert len(planner.build_plan(conn, "BD-25", exclude_burned=False, reserve_staged=False).discs) == 1
    with pytest.raises(ValueError):
        db.delete_disc(conn, ids[0])                                      # burned = history


def test_media_capacity():
    assert media.usable_bytes("BD-25", 2) < 25_025_000_000 * 0.98
    assert media.usable_bytes("Custom", 0, 1_000_000_000) == 1_000_000_000 - media.FIXED_RESERVE
    with pytest.raises(ValueError):
        media.usable_bytes("Custom", 0, 0)


# ── eligible_summary (the Scan tab's Results section) ────────────────────────

def test_eligible_summary_matches_the_plan(lib):
    conn, _ = lib
    e = planner.eligible_summary(conn)
    assert (e.scanned_files, e.scanned_bytes) == (6, 17100)
    assert (e.duplicate_files, e.duplicate_bytes) == (1, 3000)
    assert (e.eligible_files, e.eligible_bytes, e.archived_files) == (5, 14100, 0)
    assert e.by_type == [("Videos", 2, 9000), ("Images", 2, 5000), ("Documents", 1, 100)]
    plan = planner.build_plan(conn, "BD-25")                           # the screen must agree with Build Plan
    assert sum(len(d.files) for d in plan.discs) == e.eligible_files
    assert sum(d.payload for d in plan.discs) == e.eligible_bytes
    assert plan.duplicates_skipped == e.duplicate_files
    assert set(e.discs) == set(media.PRESETS) and all(n == 1 for n, _ in e.discs.values())


def test_eligible_summary_drops_files_already_on_discs(lib):
    conn, _ = lib
    ids = save_plan(conn, planner.build_plan(conn, "BD-25", only=["Videos"]))
    e = planner.eligible_summary(conn)
    assert e.archived_files == 0 and e.eligible_files == 5               # 'planned' is not reserved yet
    db.set_disc_status(conn, ids[0], "staged")
    e = planner.eligible_summary(conn)
    assert (e.archived_files, e.archived_bytes) == (2, 9000) and e.eligible_files == 3
    assert [t[0] for t in e.by_type] == ["Images", "Documents"]
    assert planner.eligible_summary(conn, reserve_staged=False).eligible_files == 5
    db.set_disc_status(conn, ids[0], "burned")
    assert planner.eligible_summary(conn).eligible_files == 3
    assert planner.eligible_summary(conn, exclude_burned=False, reserve_staged=False).eligible_files == 5


def test_eligible_summary_custom_presets_and_empty_db(lib, tmp_path):
    conn, _ = lib
    e = planner.eligible_summary(conn, {"All Files": "*.*", "Clips": "mp4", "Pics": "*.jpg, png"})
    assert {t[0] for t in e.by_type} == {"Clips", "Pics", "Other"}
    empty = db.connect(tmp_path / "empty.db")
    e = planner.eligible_summary(empty)
    assert e.scanned_files == 0 and e.eligible_files == 0 and e.by_type == [] and e.discs == {}
    empty.close()
