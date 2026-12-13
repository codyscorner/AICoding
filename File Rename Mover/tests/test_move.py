"""Moving one file: a true rename on the same drive, a checked copy to another drive."""
import os
import stat
import time

import pytest

import file_dates
import file_operations
from file_operations import TEMP_PREFIX, TEMP_SUFFIX
from helpers import custom, folders, leftovers, make_renamer, numbering, tree, write


def run(renamer, src, dst, ext=".png", base="Base"):
    return renamer.move_and_rename(src, dst, ext, base)


def created(path) -> float:
    info = os.stat(path)
    return getattr(info, "st_birthtime", info.st_ctime)


def other_drive(renamer, monkeypatch):
    """Make the renamer behave as if source and destination were on different drives."""
    monkeypatch.setattr(renamer, "_try_rename", lambda source_path, dest_path: False)
    return renamer


def make_writable(root):
    for r, _dirs, files in os.walk(root):
        for f in files:
            os.chmod(os.path.join(r, f), stat.S_IWRITE | stat.S_IREAD)


# ── same drive: a true rename ────────────────────────────────────────────────

def test_same_drive_move_keeps_the_date_created(tmp_path):
    src, dst = folders(tmp_path)
    photo = write(os.path.join(src, "a.png"), b"picture")
    born = created(photo)
    outcome = run(make_renamer(numbering()), src, dst)
    assert outcome.moved == 1
    assert created(os.path.join(dst, "Base_000001.png")) == born     # a copy would be stamped "now"
    assert leftovers(str(tmp_path)) == []


def test_same_folder_rename_keeps_the_date_created(tmp_path):
    src, _dst = folders(tmp_path)
    photo = write(os.path.join(src, "a.png"), b"picture")
    born = created(photo)
    run(make_renamer(custom("{counter}")), src, src)
    assert created(os.path.join(src, "000001.png")) == born


def test_a_read_only_file_is_moved_like_any_other(tmp_path):
    src, dst = folders(tmp_path)
    photo = write(os.path.join(src, "a.png"), b"locked")
    os.chmod(photo, stat.S_IREAD)
    try:
        outcome = run(make_renamer(numbering()), src, dst)
        assert outcome.moved == 1 and outcome.failed == 0            # used to fail and leave a duplicate
        assert tree(dst) == {"Base_000001.png": b"locked"} and tree(src) == {}
    finally:
        make_writable(str(tmp_path))


def test_a_file_that_appears_after_planning_is_never_overwritten(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"mine")
    write(os.path.join(src, "b.png"), b"also mine")
    renamer = make_renamer(numbering())
    real = renamer._move_one

    def someone_else_gets_there_first(item):
        if item.new_name == "Base_000001.png":
            write(os.path.join(dst, "Base_000001.png"), b"somebody else's file")
        return real(item)

    renamer._move_one = someone_else_gets_there_first
    outcome = run(renamer, src, dst)
    assert outcome.moved == 1 and outcome.failed == 1
    assert tree(dst) == {"Base_000001.png": b"somebody else's file", "Base_000002.png": b"also mine"}
    assert tree(src) == {"a.png": b"mine"}                            # still safe in the source
    assert "already exists" in outcome.first_error


# ── another drive: copy under a temporary name, check, then name it ──────────

def test_other_drive_the_file_arrives_whole_and_the_original_goes(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"A" * 5000)
    write(os.path.join(src, "b.png"), b"B" * 7000)
    outcome = run(other_drive(make_renamer(custom("{counter}"), verify_hash=True), monkeypatch), src, dst)
    assert outcome.moved == 2 and outcome.failed == 0
    assert tree(dst) == {"000001.png": b"A" * 5000, "000002.png": b"B" * 7000}
    assert tree(src) == {} and leftovers(str(tmp_path)) == []


def test_other_drive_a_copy_that_fails_part_way_leaves_nothing_behind(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"A" * 5000)
    write(os.path.join(src, "b.png"), b"B" * 7000)
    real_copy = file_operations.shutil.copy2
    seen_temp_names = []

    def disk_fills_up_during_a(source_path, temp_path, *args, **kwargs):
        seen_temp_names.append(os.path.basename(temp_path))
        if source_path.endswith("a.png"):
            with open(temp_path, "wb") as f:
                f.write(b"A" * 400)                                   # a piece of the file reaches the disk
            raise OSError(28, "No space left on device")
        return real_copy(source_path, temp_path, *args, **kwargs)

    monkeypatch.setattr(file_operations.shutil, "copy2", disk_fills_up_during_a)
    outcome = run(other_drive(make_renamer(custom("{counter}")), monkeypatch), src, dst)

    assert outcome.moved == 1 and outcome.failed == 1
    assert tree(dst) == {"000002.png": b"B" * 7000}                   # no 400-byte "000001.png", no temp file
    assert tree(src) == {"a.png": b"A" * 5000}                        # the original is untouched
    assert leftovers(str(tmp_path)) == []
    assert all(n.startswith(TEMP_PREFIX) and n.endswith(TEMP_SUFFIX) for n in seen_temp_names)
    assert "No space left" in outcome.first_error


def test_other_drive_a_copy_of_the_wrong_size_is_thrown_away(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"A" * 5000)

    def short_copy(source_path, temp_path, *args, **kwargs):
        with open(temp_path, "wb") as f:
            f.write(b"A" * 4999)

    monkeypatch.setattr(file_operations.shutil, "copy2", short_copy)
    outcome = run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
    assert outcome.moved == 0 and outcome.failed == 1 and "size mismatch" in outcome.first_error
    assert tree(dst) == {} and tree(src) == {"a.png": b"A" * 5000}


def test_other_drive_a_copy_with_different_content_is_caught_by_the_hash_check(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"A" * 5000)

    def same_size_wrong_content(source_path, temp_path, *args, **kwargs):
        with open(temp_path, "wb") as f:
            f.write(b"A" * 2000 + b"\0" * 3000)                      # full size, but the tail never arrived

    monkeypatch.setattr(file_operations.shutil, "copy2", same_size_wrong_content)
    outcome = run(other_drive(make_renamer(numbering(), verify_hash=True), monkeypatch), src, dst)
    assert outcome.moved == 0 and "hash mismatch" in outcome.first_error
    assert tree(dst) == {} and tree(src) == {"a.png": b"A" * 5000}


def test_other_drive_never_replaces_a_file_that_turned_up_meanwhile(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"mine")
    real_copy = file_operations.shutil.copy2

    def name_gets_taken_during_the_copy(source_path, temp_path, *args, **kwargs):
        write(os.path.join(dst, "Base_000001.png"), b"somebody else's file")
        return real_copy(source_path, temp_path, *args, **kwargs)

    monkeypatch.setattr(file_operations.shutil, "copy2", name_gets_taken_during_the_copy)
    outcome = run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
    assert outcome.moved == 0 and outcome.failed == 1
    assert tree(dst) == {"Base_000001.png": b"somebody else's file"}
    assert tree(src) == {"a.png": b"mine"} and leftovers(str(tmp_path)) == []


def test_other_drive_a_read_only_original_is_removed_after_its_copy_is_safe(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    photo = write(os.path.join(src, "a.png"), b"locked")
    os.chmod(photo, stat.S_IREAD)
    try:
        outcome = run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
        assert outcome.moved == 1 and outcome.failed == 0
        assert tree(dst) == {"Base_000001.png": b"locked"} and tree(src) == {}
    finally:
        make_writable(str(tmp_path))


def test_other_drive_an_original_that_cannot_be_removed_stays_the_only_copy(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"open in another program")
    renamer = other_drive(make_renamer(numbering()), monkeypatch)

    def in_use(source_path):
        raise PermissionError(13, "The process cannot access the file", source_path)

    monkeypatch.setattr(renamer, "_remove_original", in_use)
    outcome = run(renamer, src, dst)
    assert outcome.moved == 0 and outcome.failed == 1
    assert tree(src) == {"a.png": b"open in another program"}
    assert tree(dst) == {}                                            # used to leave a second copy here
    assert "left where it was" in outcome.first_error


# ── unfinished copies from an interrupted run ────────────────────────────────

def test_an_unfinished_copy_from_an_earlier_run_is_reported_and_never_counted(tmp_path):
    src, dst = folders(tmp_path)
    stale = write(os.path.join(dst, f"{TEMP_PREFIX}0123456789ab{TEMP_SUFFIX}"), b"half a file")
    write(os.path.join(dst, "000004.png"))
    write(os.path.join(src, "a.png"))
    renamer = make_renamer(custom("{counter}"))
    outcome = run(renamer, src, dst)
    assert outcome.plan.leftover_temp_files == [stale]
    assert outcome.moved == 1 and "000005.png" in tree(dst)
    assert os.path.exists(stale)                                      # reported, never deleted for the user
    assert any("safe to delete" in line for line in renamer.log)


# ── other drive: the copy keeps the original's "date created" ────────────────

windows_only = pytest.mark.skipif(os.name != "nt", reason="'date created' can only be set on Windows")
YEAR_AGO_NS = int((time.time() - 400 * 86400) * 1e9)


def aged(path) -> str:
    """Give a file an old 'date created' and return its path."""
    assert file_dates.set_creation_time(path, YEAR_AGO_NS)
    return path


@windows_only
def test_other_drive_the_copy_keeps_the_date_created(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    photo = aged(write(os.path.join(src, "a.png"), b"picture"))
    born = file_dates.created_ns(photo)
    assert born < time.time_ns() - 300 * 86400 * 10**9               # really old, not "now"
    outcome = run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
    assert outcome.moved == 1
    arrived = os.path.join(dst, "Base_000001.png")
    assert abs(file_dates.created_ns(arrived) - born) < 10**7        # within 10 ms


@windows_only
def test_other_drive_the_modified_date_is_still_the_originals(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    photo = aged(write(os.path.join(src, "a.png"), b"picture"))
    modified = os.path.getmtime(photo)
    run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
    assert abs(os.path.getmtime(os.path.join(dst, "Base_000001.png")) - modified) < 0.01


@windows_only
def test_other_drive_a_read_only_file_keeps_its_date_created_too(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    photo = aged(write(os.path.join(src, "a.png"), b"picture"))
    born = file_dates.created_ns(photo)
    os.chmod(photo, stat.S_IREAD)
    try:
        run(other_drive(make_renamer(numbering()), monkeypatch), src, dst)
        arrived = os.path.join(dst, "Base_000001.png")
        assert abs(file_dates.created_ns(arrived) - born) < 10**7
    finally:
        make_writable(str(tmp_path))


def test_a_destination_that_will_not_take_the_date_still_gets_the_file_and_a_note(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"one")
    write(os.path.join(src, "b.png"), b"two")
    monkeypatch.setattr(file_operations, "copy_creation_date", lambda s, d: False)
    renamer = other_drive(make_renamer(numbering()), monkeypatch)
    outcome = run(renamer, src, dst)
    assert outcome.moved == 2 and outcome.failed == 0
    notes = [line for line in renamer.log if "date created" in line]
    assert len(notes) == (1 if os.name == "nt" else 0)                # said once, not for every file


def test_setting_a_date_on_a_missing_file_fails_quietly(tmp_path):
    assert file_dates.set_creation_time(str(tmp_path / "nope.png"), YEAR_AGO_NS) is False
    assert file_dates.copy_creation_date(str(tmp_path / "nope.png"), str(tmp_path / "nope2.png")) is False
