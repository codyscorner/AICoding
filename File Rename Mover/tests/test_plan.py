"""The plan: every new name is decided for the whole batch before any file moves."""
import os
from datetime import datetime

import pytest

from file_operations import PlanStatus
from folder_organization import FolderStructure
from helpers import (
    DAY, EXAMPLE, FEB, JAN, custom, date_pattern, folders, make_renamer, negative_dates_fail,
    numbering, prefix, tree, write,
)
from sorting import SortBy


def statuses(plan) -> dict:
    return {item.source_name: item.status for item in plan.items}


def new_names(plan) -> dict:
    return {item.source_name: item.new_name for item in plan.moves}


def run(renamer, src, dst, ext=".png", base="Base"):
    return renamer.move_and_rename(src, dst, ext, base)


# ── one plan for Preview and for the run ─────────────────────────────────────

def test_building_a_plan_touches_nothing(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png"):
        write(os.path.join(src, n))
    before = tree(str(tmp_path))
    plan = make_renamer(numbering()).build_plan(src, dst, ".png", "Base")
    assert [i.new_name for i in plan.moves] == ["Base_000001.png", "Base_000002.png"]
    assert tree(str(tmp_path)) == before
    assert not os.path.exists(dst)                           # not even the destination folder is made


def test_the_run_does_exactly_what_the_plan_says(tmp_path):
    src, dst = folders(tmp_path)
    for i, n in enumerate(("c.png", "a.png", "b.png")):
        write(os.path.join(src, n), n.encode(), JAN + i * DAY)
    renamer = make_renamer(custom(EXAMPLE), sort_by=SortBy.NAME)
    planned = new_names(renamer.build_plan(src, dst, ".png", "Base"))
    outcome = run(renamer, src, dst)
    assert outcome.moved == 3 and outcome.failed == 0
    assert tree(dst) == {planned[n]: n.encode() for n in planned}
    assert tree(src) == {}


def test_no_matching_files(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "notes.txt"))
    outcome = run(make_renamer(numbering()), src, dst)
    assert outcome.found == 0 and outcome.moved == 0 and not outcome.blocked
    assert not os.path.exists(dst)


def test_a_folder_named_like_a_file_is_not_a_file_to_rename(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    write(os.path.join(src, "album.png", "inside.txt"))      # a FOLDER called album.png
    outcome = run(make_renamer(numbering()), src, src)
    assert outcome.found == 1 and outcome.moved == 1
    assert os.path.isdir(os.path.join(src, "album.png"))     # still a folder, still called album.png


# ── item 1: a name Windows cannot use never reaches the disk ─────────────────

@pytest.mark.parametrize("typed", ["Xmas:{counter}", "Xmas/{counter}", "Xmas\\{counter}", "a*{counter}"])
def test_an_unusable_pattern_moves_nothing_at_all(typed, tmp_path):
    src, dst = folders(tmp_path)
    os.makedirs(os.path.join(dst, "Xmas"))                   # the folder a slash would have dropped files into
    for n in ("a.png", "b.png"):
        write(os.path.join(src, n), n.encode())
    before = tree(str(tmp_path))

    renamer = make_renamer(custom(typed))                    # as if it had slipped past the box (old template)
    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert set(statuses(plan).values()) == {PlanStatus.INVALID}

    outcome = run(renamer, src, dst)
    assert outcome.blocked and "Windows cannot use" in outcome.blocked
    assert outcome.moved == 0 and outcome.results == []
    assert tree(str(tmp_path)) == before                     # nothing moved, nothing created
    assert os.listdir(dst) == ["Xmas"] and os.listdir(os.path.join(dst, "Xmas")) == []


def test_an_original_name_cannot_smuggle_in_a_reserved_name(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    plan = make_renamer(custom('{alt_text"NUL"}.{counter}')).build_plan(src, dst, ".png", "Base")
    assert plan.invalid and "reserves" in plan.blocking_reason


# ── item 2: two files must never get one name ────────────────────────────────

def test_a_custom_pattern_without_a_counter_still_gives_every_file_its_own_name(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), n.encode(), JAN)         # same month: the names used to collide
    outcome = run(make_renamer(custom(EXAMPLE)), src, dst)
    assert outcome.moved == 3 and outcome.failed == 0 and not outcome.blocked
    assert sorted(tree(dst)) == [f"Christmas_2026_01_MMH3_00000{i}.png" for i in (1, 2, 3)]


def test_one_name_for_several_files_stops_the_whole_run(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), n.encode(), JAN)
    write(os.path.join(src, "d.png"), b"d", FEB)             # this one would have been fine on its own
    before = tree(str(tmp_path))

    renamer = make_renamer(date_pattern(counter=False), name_clash="stop")
    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert [s for s in statuses(plan).values()].count(PlanStatus.CLASH) == 3
    assert "3 files would all be named Base_20260115.png" in plan.blocking_reason

    outcome = run(renamer, src, dst)
    assert outcome.blocked and outcome.moved == 0
    assert tree(str(tmp_path)) == before                     # not even the file with a free name moved
    assert not os.path.exists(dst)


def test_the_same_pattern_with_its_counter_on_runs_fine(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), mtime=JAN)
    outcome = run(make_renamer(date_pattern(counter=True)), src, dst)
    assert outcome.moved == 3 and sorted(tree(dst)) == [f"Base_20260115_00000{i}.png" for i in (1, 2, 3)]


def test_a_name_that_already_exists_in_the_destination_is_skipped_and_reported(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"new a")
    write(os.path.join(src, "b.png"), b"new b")
    write(os.path.join(dst, "Trip_a.png"), b"old a")
    renamer = make_renamer(prefix("Trip"), name_clash="skip")
    outcome = run(renamer, src, dst)
    assert outcome.moved == 1 and outcome.failed == 1 and not outcome.blocked
    assert tree(dst) == {"Trip_a.png": b"old a", "Trip_b.png": b"new b"}     # nothing overwritten
    assert tree(src) == {"a.png": b"new a"}                                  # the skipped file stays put
    assert "Trip_a.png already exists" in outcome.first_error
    assert any("Skipped: a.png" in line for line in renamer.log)


# ── item 3: numbering continues for every pattern ────────────────────────────

@pytest.mark.parametrize("pattern, fourth", [
    (numbering(), "Base_000004.png"),
    (custom("{counter}"), "000004.png"),
    (custom(EXAMPLE), "Christmas_2026_01_MMH3_000004.png"),
    (custom("{original},{counter}"), "d_000004.png"),
    (date_pattern(counter=True), "Base_20260115_000004.png"),
], ids=["numbering", "custom counter", "custom example", "custom original", "datetime"])
def test_a_second_run_continues_after_the_first(pattern, fourth, tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), mtime=JAN)
    first = run(make_renamer(pattern), src, dst)
    assert first.moved == 3 and first.failed == 0

    for n in ("d.png", "e.png"):
        write(os.path.join(src, n), mtime=JAN)
    renamer = make_renamer(pattern)
    second = run(renamer, src, dst)
    assert second.moved == 2 and second.failed == 0          # used to be 0 moved, 2 "already exists"
    assert len(tree(dst)) == 5 and fourth in tree(dst)
    assert second.plan.highest_existing == 3
    assert any("Continuing at 4" in line for line in renamer.log)


def test_numbering_continues_across_date_folders(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "2025", "Base_000041.png"))
    write(os.path.join(src, "a.png"), mtime=JAN)
    outcome = run(make_renamer(numbering(), folder_structure=FolderStructure.BY_YEAR), src, dst)
    assert outcome.moved == 1 and os.path.exists(os.path.join(dst, "2026", "Base_000042.png"))


def test_a_date_in_a_name_is_not_taken_for_the_highest_number(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Base_000007.png"))
    write(os.path.join(dst, "Base_20260115.png"))            # used to make the next file Base_20260116.png
    write(os.path.join(src, "a.png"))
    outcome = run(make_renamer(numbering()), src, dst)
    assert outcome.moved == 1 and "Base_000008.png" in tree(dst)


def test_a_taken_number_is_skipped_instead_of_failing(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "000002.png"))
    os.makedirs(os.path.join(dst, "000003.png"))             # a folder is in the way of number 3
    for n in ("a.png", "b.png"):
        write(os.path.join(src, n))
    outcome = run(make_renamer(custom("{counter}")), src, dst)
    assert outcome.moved == 2 and outcome.failed == 0
    assert {"000004.png", "000005.png"} <= set(os.listdir(dst))


def test_one_failed_file_does_not_block_the_files_after_it(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), n.encode())
    renamer = make_renamer(custom("{counter}"))
    real = renamer._try_rename

    def stuck_on_a(source_path, dest_path):
        if source_path.endswith("a.png"):
            raise PermissionError(13, "The process cannot access the file", source_path)
        return real(source_path, dest_path)

    monkeypatch.setattr(renamer, "_try_rename", stuck_on_a)
    outcome = run(renamer, src, dst)
    assert outcome.moved == 2 and outcome.failed == 1        # used to be 0 moved, 3 errors
    assert tree(dst) == {"000002.png": b"b.png", "000003.png": b"c.png"}     # each kept its planned number
    assert tree(src) == {"a.png": b"a.png"}
    assert "a.png" in outcome.first_error


# ── same folder: files that already fit the pattern are left alone ───────────

def in_place(tmp_path, names, **mtimes):
    folder = os.path.join(str(tmp_path), "Pictures")
    for n in names:
        write(os.path.join(folder, n), n.encode(), mtimes.get(n, JAN))
    return folder


def test_in_place_only_new_arrivals_get_numbers(tmp_path):
    folder = in_place(tmp_path, ["000001.png", "000002.png", "000003.png", "new one.png", "new two.png"])
    renamer = make_renamer(custom("{counter}"))
    outcome = run(renamer, folder, folder)
    assert outcome.kept == 3 and outcome.moved == 2 and outcome.failed == 0
    assert tree(folder) == {
        "000001.png": b"000001.png", "000002.png": b"000002.png", "000003.png": b"000003.png",
        "000004.png": b"new one.png", "000005.png": b"new two.png",
    }
    assert any("3 file(s) already fit the pattern" in line for line in renamer.log)


def test_in_place_a_gap_is_not_closed_and_nothing_is_renumbered(tmp_path):
    folder = in_place(tmp_path, ["000001.png", "000003.png", "000004.png", "new.png"])   # 000002 was deleted
    outcome = run(make_renamer(custom("{counter}")), folder, folder)
    assert outcome.kept == 3 and outcome.moved == 1
    assert sorted(tree(folder)) == ["000001.png", "000003.png", "000004.png", "000005.png"]
    assert tree(folder)["000003.png"] == b"000003.png"       # used to become 000002.png


def test_in_place_an_older_new_file_gets_the_next_number(tmp_path):
    folder = in_place(tmp_path, ["000001.png", "000002.png", "found later.png"],
                      **{"found later.png": JAN - 400 * DAY})                # sorts FIRST by date
    outcome = run(make_renamer(custom("{counter}"), sort_by=SortBy.DATE_MODIFIED), folder, folder)
    assert outcome.moved == 1 and outcome.failed == 0        # used to fail "already exists: 000001.png" forever
    assert sorted(tree(folder)) == ["000001.png", "000002.png", "000003.png"]
    assert tree(folder)["000003.png"] == b"found later.png"


def test_in_place_numbering_pattern_no_longer_renumbers_everything(tmp_path):
    folder = in_place(tmp_path, ["Base_000001.png", "Base_000002.png"])
    before = tree(folder)
    outcome = run(make_renamer(numbering()), folder, folder)
    assert outcome.kept == 2 and outcome.moved == 0          # used to become Base_000003 / Base_000004
    assert tree(folder) == before


def test_in_place_a_prefix_is_not_added_twice(tmp_path):
    folder = in_place(tmp_path, ["Trip_a.png", "b.png"])
    outcome = run(make_renamer(prefix("Trip")), folder, folder)
    assert outcome.kept == 1 and outcome.moved == 1
    assert sorted(tree(folder)) == ["Trip_a.png", "Trip_b.png"]


@pytest.mark.parametrize("pattern", [custom("{counter}"), custom(EXAMPLE), custom('{alt_text"X"},{original}'),
                                     numbering(), date_pattern(True), prefix("Trip")],
                         ids=["counter", "example", "original", "numbering", "datetime", "prefix"])
def test_running_twice_in_place_changes_nothing_the_second_time(pattern, tmp_path):
    folder = in_place(tmp_path, ["a.png", "b.png", "c.png"])
    first = run(make_renamer(pattern), folder, folder)
    assert first.moved == 3
    after_first = tree(folder)
    second = run(make_renamer(pattern), folder, folder)
    assert second.moved == 0 and second.kept == 3 and second.failed == 0
    assert tree(folder) == after_first


def test_moving_to_another_folder_takes_every_file_even_one_that_fits_the_pattern(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "000001.png"), b"looks numbered")
    write(os.path.join(dst, "000001.png"), b"already there")
    outcome = run(make_renamer(custom("{counter}")), src, dst)
    assert outcome.moved == 1 and outcome.kept == 0
    assert tree(dst) == {"000001.png": b"already there", "000002.png": b"looks numbered"}
    assert tree(src) == {}


def test_date_folders_inside_the_source_folder_still_move_the_files(tmp_path):
    folder = in_place(tmp_path, ["Base_000001.png"])
    outcome = run(make_renamer(numbering(), folder_structure=FolderStructure.BY_YEAR), folder, folder)
    assert outcome.moved == 1                                # it is not in its year folder yet, so it moves
    assert os.path.exists(os.path.join(folder, "2026", "Base_000002.png"))


# ── item 5: one bad date never stops the batch ───────────────────────────────

@pytest.mark.skipif(not negative_dates_fail(), reason="this platform can read pre-1970 file dates")
@pytest.mark.parametrize("structure", [FolderStructure.BY_YEAR, FolderStructure.BY_YEAR_MONTH_DAY, FolderStructure.FLAT])
def test_a_file_with_an_unreadable_date_does_not_stop_the_others(structure, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), mtime=JAN)
    write(os.path.join(src, "b.png"), mtime=-DAY)            # 1969: Windows cannot turn this into a date
    write(os.path.join(src, "c.png"), mtime=JAN)
    renamer = make_renamer(date_pattern(counter=True), folder_structure=structure)
    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert all(s is PlanStatus.MOVE for s in statuses(plan).values())
    assert "today's date" in next(i for i in plan.items if i.source_name == "b.png").note

    outcome = run(renamer, src, dst)
    assert outcome.moved == 3 and outcome.failed == 0 and not outcome.stopped     # used to stop after a.png
    this_year = datetime.now().strftime("%Y")
    assert any(f"Base_{this_year}" in rel for rel in tree(dst))                   # b.png got today's date
    assert any("b.png" in line and "today's date" in line for line in renamer.log)
    assert tree(src) == {}


@pytest.mark.skipif(not negative_dates_fail(), reason="this platform can read pre-1970 file dates")
def test_a_bad_date_is_not_mentioned_when_no_date_is_used(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "b.png"), mtime=-DAY)
    plan = make_renamer(numbering()).build_plan(src, dst, ".png", "Base")
    assert plan.items[0].status is PlanStatus.MOVE and plan.items[0].note == ""


def test_a_file_that_cannot_be_planned_is_recorded_and_the_rest_carry_on(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n))
    pattern = custom("{counter}")
    real = pattern.generate_filename

    def breaks_on_b(base_name, extension, counter, file_path=None):
        if file_path and file_path.endswith("b.png"):
            raise OSError("cannot read this file")
        return real(base_name, extension, counter, file_path)

    monkeypatch.setattr(pattern, "generate_filename", breaks_on_b)
    renamer = make_renamer(pattern)
    outcome = run(renamer, src, dst)
    assert outcome.moved == 2 and outcome.failed == 1 and not outcome.stopped
    assert statuses(outcome.plan)["b.png"] is PlanStatus.ERROR
    assert "cannot read this file" in outcome.first_error
    assert tree(src) == {"b.png": b"x"}


def test_an_unexpected_error_is_reported_instead_of_raised(tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    renamer = make_renamer(numbering())
    monkeypatch.setattr(renamer.scanner, "get_files_with_extension",
                        lambda *a: (_ for _ in ()).throw(PermissionError("source folder is not readable")))
    outcome = run(renamer, src, dst)
    assert outcome.stopped == "source folder is not readable" and outcome.moved == 0


def test_a_bad_input_is_reported_as_blocked(tmp_path):
    src, dst = folders(tmp_path)
    outcome = run(make_renamer(numbering()), os.path.join(src, "missing"), dst)
    assert outcome.blocked and "does not exist" in outcome.blocked


# ── cancel ───────────────────────────────────────────────────────────────────

def test_cancel_stops_between_files_and_leaves_the_rest_untouched(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png", "d.png"):
        write(os.path.join(src, n), n.encode())
    seen = []
    renamer = make_renamer(custom("{counter}"), progress_callback=lambda c, t, f: seen.append(f),
                           cancel_check=lambda: len(seen) >= 2)
    outcome = run(renamer, src, dst)
    assert outcome.cancelled and outcome.moved == 2
    assert sorted(tree(dst)) == ["000001.png", "000002.png"]
    assert sorted(tree(src)) == ["c.png", "d.png"]
