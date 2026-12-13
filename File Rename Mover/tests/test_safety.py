"""Safety ideas from the review: Preview table with Run, Undo last run, free-space check."""
import json
import os

import pytest
from PySide6.QtWidgets import QMessageBox

import file_operations
from file_operations import FileRenamer, PlanStatus, human_size
from folder_organization import FolderStructure
from helpers import FEB, JAN, folders, make_renamer, numbering, tree, write
from undo_log import UndoLog


def run(renamer, src, dst, ext=".png", base="Base"):
    return renamer.move_and_rename(src, dst, ext, base)


@pytest.fixture
def log(tmp_path):
    return UndoLog(tmp_path / "settings" / "Filemove_last_run.json")


@pytest.fixture
def other_drive(monkeypatch):
    """Pretend the destination is on another drive with a settable amount of room."""
    room = {"free": 10 ** 12}
    monkeypatch.setattr(FileRenamer, "_same_drive", staticmethod(lambda a, b: False))
    monkeypatch.setattr(FileRenamer, "_free_space", staticmethod(lambda folder: room["free"]))
    return room


# ── sizes in words ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("size, words", [
    (0, "0 bytes"), (512, "512 bytes"), (1536, "1.5 KB"), (3 * 1024 * 1024, "3.0 MB"),
    (250 * 1024 * 1024, "250 MB"), (int(1.08 * 1024 ** 3), "1.08 GB"), (2 * 1024 ** 4, "2.00 TB"),
])
def test_sizes_are_shown_in_plain_words(size, words):
    assert human_size(size) == words


# ── free-space check ─────────────────────────────────────────────────────────

def test_a_move_to_another_drive_that_does_not_fit_moves_nothing(other_drive, tmp_path):
    src, dst = folders(tmp_path)
    for i in range(3):
        write(os.path.join(src, f"p{i}.png"), b"x" * 1000)
    other_drive["free"] = 2500
    renamer = make_renamer(numbering())

    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert plan.cross_drive and plan.space_needed == 3000 and plan.space_free == 2500
    assert "need 2.9 KB" in plan.blocking_reason and "only 2.4 KB free" in plan.blocking_reason

    outcome = run(renamer, src, dst)
    assert outcome.blocked == plan.blocking_reason and outcome.moved == 0
    assert len(tree(src)) == 3 and not os.path.exists(dst)
    assert any("Nothing was moved" in line for line in renamer.log)


def test_a_move_to_another_drive_that_fits_runs_and_says_how_much_room_there_is(other_drive, tmp_path):
    src, dst = folders(tmp_path)
    for i in range(3):
        write(os.path.join(src, f"p{i}.png"), b"x" * 1000)
    other_drive["free"] = 3000                                 # exactly enough is enough
    renamer = make_renamer(numbering())

    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert plan.blocking_reason is None
    assert plan.space_line == "Moving to another drive: the files need 2.9 KB; 2.9 KB free on " + plan.dest_drive

    outcome = run(renamer, src, dst)
    assert outcome.moved == 3
    assert plan.space_line in renamer.log


def test_only_the_files_that_will_move_are_counted(other_drive, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "new.png"), b"x" * 100)
    write(os.path.join(src, "Base_000001.png"), b"x" * 5000)   # already named: stays, costs nothing
    os.makedirs(dst)
    renamer = make_renamer(numbering())
    plan = renamer.build_plan(src, src, ".png", "Base")        # in place, but "another drive" by the fixture
    assert plan.space_needed == 100


def test_the_same_drive_needs_no_room_check(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"x" * 1000)
    plan = make_renamer(numbering()).build_plan(src, dst, ".png", "Base")
    assert plan.cross_drive is False and plan.space_short is None and plan.space_line is None


def test_unknown_free_space_does_not_block(other_drive, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"x" * 1000)
    other_drive["free"] = None
    plan = make_renamer(numbering()).build_plan(src, dst, ".png", "Base")
    assert plan.blocking_reason is None and "unknown free" in plan.space_line


def test_the_real_drive_check_sees_a_temp_folder_as_one_drive(tmp_path):
    src, dst = folders(tmp_path)
    assert FileRenamer._same_drive(src, dst)                   # dst does not exist yet
    assert FileRenamer._free_space(dst) is not None and FileRenamer._free_space(dst) > 0


# ── running the plan that was shown ──────────────────────────────────────────

def test_run_plan_does_what_the_plan_says_even_if_the_folder_has_changed(tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), name.encode())
    renamer = make_renamer(numbering())
    plan = renamer.build_plan(src, dst, ".png", "Base")

    write(os.path.join(src, "c.png"), b"late")                 # arrives after the Preview
    outcome = renamer.run_plan(plan)
    assert outcome.moved == 2 and outcome.failed == 0
    assert tree(dst) == {"Base_000001.png": b"a.png", "Base_000002.png": b"b.png"}
    assert tree(src) == {"c.png": b"late"}


def test_run_plan_reports_a_file_that_went_missing_and_carries_on(tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), name.encode())
    renamer = make_renamer(numbering())
    plan = renamer.build_plan(src, dst, ".png", "Base")
    os.remove(os.path.join(src, "a.png"))

    outcome = renamer.run_plan(plan)
    assert outcome.moved == 1 and outcome.failed == 1
    assert outcome.first_error.startswith("a.png:")
    assert tree(dst) == {"Base_000002.png": b"b.png"}


# ── undo last run ────────────────────────────────────────────────────────────

def test_every_move_is_written_down_as_it_happens(log, tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, name), name.encode())
    renamer = make_renamer(numbering(), undo_log=log)

    real = FileRenamer._move_file
    seen = []

    def spy(self, source_path, dest_path):
        seen.append(json.loads(log.path.read_text(encoding="utf-8"))["moves"])
        if source_path.endswith("c.png"):
            raise OSError("the disk went away")
        return real(self, source_path, dest_path)

    monkeypatch.setattr(FileRenamer, "_move_file", spy)
    outcome = run(renamer, src, dst)
    assert outcome.moved == 2 and outcome.failed == 1

    assert [len(m) for m in seen] == [0, 1, 2]                 # written before the next file starts
    on_disk = json.loads(log.path.read_text(encoding="utf-8"))
    assert [os.path.basename(m["to"]) for m in on_disk["moves"]] == ["Base_000001.png", "Base_000002.png"]
    assert on_disk["source_folder"] == src and on_disk["dest_folder"] == dst
    assert on_disk["created_dirs"] == [os.path.abspath(dst)]


def test_undo_puts_every_file_back_and_removes_the_folders_the_run_made(log, tmp_path):
    src, dst = folders(tmp_path)
    originals = {name: name.encode() for name in ("a.png", "b.png")}
    for name, content in originals.items():
        write(os.path.join(src, name), content, mtime=JAN)
    renamer = make_renamer(numbering(), folder_structure=FolderStructure.BY_YEAR_MONTH, undo_log=log)
    assert run(renamer, src, dst).moved == 2
    assert tree(src) == {} and set(tree(dst)) == {os.path.join("2026", "01", "Base_000001.png"),
                                                  os.path.join("2026", "01", "Base_000002.png")}
    assert len(UndoLog(log.path)) == 2                          # what a fresh app start would read

    undo = make_renamer(numbering())
    outcome = undo.undo(UndoLog(log.path))
    assert outcome.put_back == 2 and outcome.failed == 0 and outcome.remaining == []
    assert tree(src) == originals
    assert not os.path.exists(dst)                              # To, To/2026 and To/2026/01 all made by the run
    assert sorted(outcome.removed_dirs, key=len) == [os.path.abspath(dst), os.path.join(os.path.abspath(dst), "2026"),
                                                     os.path.join(os.path.abspath(dst), "2026", "01")]
    assert not log.path.exists()
    assert "Put back: Base_000002.png → b.png" in undo.log


def test_undo_goes_back_through_the_moves_last_first(log, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, name))
    renamer = make_renamer(numbering(), undo_log=log)
    run(renamer, src, dst)
    undo = make_renamer(numbering())
    undo.undo(UndoLog(log.path))
    order = [line.split(": ")[1].split(" →")[0] for line in undo.log if line.startswith("Put back: ")]
    assert order == ["Base_000003.png", "Base_000002.png", "Base_000001.png"]


def test_undo_never_replaces_a_file_that_has_taken_the_old_name(log, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), name.encode())
    run(make_renamer(numbering(), undo_log=log), src, dst)
    write(os.path.join(src, "a.png"), b"a newcomer")             # the old name is in use again

    undo = make_renamer(numbering())
    outcome = undo.undo(UndoLog(log.path))
    assert outcome.put_back == 1 and outcome.failed == 1
    assert "Base_000001.png: Destination already exists: a.png" in outcome.first_error
    assert tree(src) == {"a.png": b"a newcomer", "b.png": b"b.png"}
    assert tree(dst) == {"Base_000001.png": b"a.png"}             # left where it was, untouched

    left = UndoLog(log.path)                                      # still on record, so it can be tried again
    assert [os.path.basename(t) for _f, t in left.moves] == ["Base_000001.png"]
    assert os.path.isdir(dst)                                     # not empty, so not removed

    os.remove(os.path.join(src, "a.png"))
    outcome = make_renamer(numbering()).undo(UndoLog(log.path))
    assert outcome.put_back == 1 and tree(src) == {"a.png": b"a.png", "b.png": b"b.png"}
    assert not os.path.exists(dst) and not log.path.exists()


def test_undo_reports_a_moved_file_that_is_no_longer_there(log, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    run(make_renamer(numbering(), undo_log=log), src, dst)
    os.remove(os.path.join(dst, "Base_000001.png"))

    outcome = make_renamer(numbering()).undo(UndoLog(log.path))
    assert outcome.put_back == 0 and outcome.failed == 1
    assert outcome.first_error == "Base_000001.png: it is no longer there"
    assert len(UndoLog(log.path)) == 1


def test_undo_can_be_cancelled_and_keeps_what_is_left(log, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, name))
    run(make_renamer(numbering(), undo_log=log), src, dst)

    calls = {"n": 0}

    def cancel_after_one():
        calls["n"] += 1
        return calls["n"] > 1

    undo = FileRenamer(cancel_check=cancel_after_one)
    outcome = undo.undo(UndoLog(log.path))
    assert outcome.cancelled and outcome.put_back == 1
    assert set(tree(src)) == {"c.png"}
    assert [os.path.basename(t) for _f, t in outcome.remaining] == ["Base_000001.png", "Base_000002.png"]
    assert [os.path.basename(t) for _f, t in UndoLog(log.path).moves] == ["Base_000001.png", "Base_000002.png"]


def test_a_new_run_replaces_the_record_of_the_one_before(log, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    run(make_renamer(numbering(), undo_log=log), src, dst)
    write(os.path.join(src, "b.png"))
    run(make_renamer(numbering(), undo_log=log), src, dst)
    assert [os.path.basename(t) for _f, t in UndoLog(log.path).moves] == ["Base_000002.png"]


def test_a_run_that_moves_nothing_leaves_the_old_record_alone(log, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    run(make_renamer(numbering(), undo_log=log), src, dst)
    run(make_renamer(numbering(), undo_log=log), src, dst)       # nothing left to move
    assert len(UndoLog(log.path)) == 1


def test_a_damaged_record_means_nothing_to_undo_and_says_so(tmp_path):
    path = tmp_path / "Filemove_last_run.json"
    path.write_text("{not json", encoding="utf-8")
    log = UndoLog(path)
    assert not log and "could not be read" in log.load_warning
    assert log.describe() == "There is no run to undo."


def test_the_record_describes_itself(log, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name))
    run(make_renamer(numbering(), undo_log=log), src, dst)
    words = UndoLog(log.path).describe()
    assert words.startswith("Put back 2 files moved on 20") and words.endswith(f"from {src} to {dst}.")


# ── the window ───────────────────────────────────────────────────────────────

from test_window import Boxes, boxes, fill, run_to_the_end, status_lines, wait_until, window  # noqa: E402,F401


def test_the_preview_is_a_table_whose_run_button_does_what_it_shows(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Base_20260115.png"), b"earlier")
    write(os.path.join(src, "stuck.png"), b"stuck", mtime=JAN)   # its new name is taken in the destination
    write(os.path.join(src, "new.png"), b"new", mtime=FEB)
    window.config.set("name_clash", "skip")
    fill(window, src, dst, pattern="datetime", counter=False)

    window._preview()
    dialog = window._preview_dialog
    assert dialog is not None and dialog.isVisible()
    rows = dialog.row_texts()
    assert rows[0][:2] == ("stuck.png", "Base_20260115.png")
    assert rows[0][2] == "Skipped: this name already exists in the destination"
    assert rows[1] == ("new.png", "Base_20260215.png", "Will be moved")
    assert dialog.run_button.isEnabled()
    assert "1 of 2 file(s) would be moved" in dialog.summary_label.text()
    assert "1 file(s) would be skipped" in dialog.detail_label.text()
    assert tree(src) == {"stuck.png": b"stuck", "new.png": b"new"}   # nothing moved yet

    dialog.run_button.click()
    assert wait_until(qapp, lambda: window._worker is None)
    assert window._preview_dialog is None
    assert tree(dst) == {"Base_20260115.png": b"earlier", "Base_20260215.png": b"new"}
    assert tree(src) == {"stuck.png": b"stuck"}
    assert boxes.last[1] == "Completed with errors"               # the skipped file is reported as before


def test_a_blocked_preview_shows_the_reason_and_cannot_run(window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name))
    window.config.set("name_clash", "stop")
    fill(window, src, dst, pattern="datetime", counter=False)
    window._preview()
    dialog = window._preview_dialog
    assert not dialog.run_button.isEnabled()
    assert dialog.reason_label.isVisible() and "would all be named" in dialog.reason_label.text()
    assert all(row[2].startswith("Clash:") for row in dialog.row_texts())
    assert dialog.summary_label.text().startswith("Nothing would be moved.")
    dialog.close_button.click()
    assert window._preview_dialog is None


def test_files_left_alone_are_in_the_table_too(window, boxes, tmp_path):
    src, _dst = folders(tmp_path)
    write(os.path.join(src, "Base_000001.png"))
    write(os.path.join(src, "new.png"))
    fill(window, src, src)
    window._preview()
    rows = window._preview_dialog.row_texts()
    assert rows == [("new.png", "Base_000002.png", "Will be renamed"),
                    ("Base_000001.png", "", "Already named, left alone")]
    window._preview_dialog.reject()


def test_the_free_space_check_reaches_the_preview_and_the_run(qapp, window, boxes, other_drive, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"x" * 4000)
    other_drive["free"] = 1000
    fill(window, src, dst)

    window._preview()
    dialog = window._preview_dialog
    assert not dialog.run_button.isEnabled() and "need 3.9 KB" in dialog.reason_label.text()
    assert boxes.last[1] == "Nothing would be moved" and "only 1000 bytes free" in boxes.last[2]
    dialog.reject()

    run_to_the_end(qapp, window)
    assert boxes.last[1] == "Nothing was moved" and "only 1000 bytes free" in boxes.last[2]
    assert len(tree(src)) == 1 and not os.path.exists(dst)


def test_the_undo_button_follows_the_record_and_puts_the_files_back(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    originals = {"a.png": b"a", "b.png": b"b"}
    for name, content in originals.items():
        write(os.path.join(src, name), content)
    fill(window, src, dst)
    assert not window.undo_button.isEnabled() and window.undo_button.toolTip() == "There is no run to undo"

    run_to_the_end(qapp, window)
    assert window.undo_button.isEnabled() and window.undo_button.toolTip().startswith("Put back 2 files")
    assert window.undo_log.path.parent == window.config.config_path.parent

    boxes.answer = QMessageBox.No
    window._undo_last_run()
    assert window._undo_worker is None and tree(src) == {}       # No means no

    boxes.answer = QMessageBox.Yes
    window._undo_last_run()
    assert wait_until(qapp, lambda: window._undo_worker is None)
    assert tree(src) == originals and not os.path.exists(dst)
    assert boxes.last[:2] == ("information", "Undo complete") and "Put back: 2" in boxes.last[2]
    assert "Empty folders removed: 1" in boxes.last[2]
    assert not window.undo_button.isEnabled()
    assert any(line.startswith("Undo completed: 2 file(s) put back") for line in status_lines(window))
    assert window.move_button.isEnabled() and window.preview_button.isEnabled()


def test_undo_with_a_problem_keeps_the_rest_on_record(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), name.encode())
    fill(window, src, dst)
    run_to_the_end(qapp, window)
    write(os.path.join(src, "b.png"), b"back already")

    boxes.answer = QMessageBox.Yes
    window._undo_last_run()
    assert wait_until(qapp, lambda: window._undo_worker is None)
    assert boxes.last[:2] == ("warning", "Undo completed with errors")
    assert "Not put back: 1" in boxes.last[2] and "can be tried again" in boxes.last[2]
    assert window.undo_button.isEnabled() and window.undo_button.toolTip().startswith("Put back 1 file ")
    assert tree(src) == {"a.png": b"a.png", "b.png": b"back already"}
