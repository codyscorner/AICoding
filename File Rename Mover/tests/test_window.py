"""The window: what the user is told, and what happens when it is closed mid-run."""
import os
import re
import time

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox, QScrollArea

import file_operations
from helpers import EXAMPLE, FEB, JAN, folders, leftovers, tree, write
from rename_patterns import CustomPattern


# ── fixtures and helpers ─────────────────────────────────────────────────────

class Boxes:
    """Records the message boxes the window shows instead of putting them on screen."""

    def __init__(self):
        self.shown = []                      # (kind, title, text)
        self.answer = QMessageBox.No         # reply given to every question

    @property
    def last(self):
        return self.shown[-1]


@pytest.fixture
def boxes(monkeypatch):
    record = Boxes()

    def fake(kind):
        def show(parent, title, text, *args, **kwargs):
            record.shown.append((kind, title, text))
            return record.answer if kind == "question" else QMessageBox.Ok
        return show

    for kind in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, kind, fake(kind))
    return record


def wait_until(qapp, condition, timeout: float = 15.0) -> bool:
    """Keep the event loop turning until ``condition()`` is true."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if condition():
            return True
        time.sleep(0.002)
    return False


@pytest.fixture
def window(qapp, tmp_path, boxes):
    from config import ConfigManager
    from templates import TemplateManager
    from ui.main_window_qt import MainWindowQt

    settings = tmp_path / "settings"         # never the real config next to the app
    settings.mkdir()
    win = MainWindowQt(
        ConfigManager(settings / "config.json"), "test", TemplateManager(settings / "templates.json")
    )
    win.show()
    yield win

    if win._worker is not None:              # a failed test must not leave a thread running
        win._worker.cancel()
        wait_until(qapp, lambda: win._worker is None)
    win._close_when_done = False
    win.close()
    win.deleteLater()
    qapp.processEvents()


def fill(win, src="", dst="", ext=".png", base="Base", pattern="numbering", custom_text=None, counter=True):
    win.source_entry.setText(src)
    win.dest_entry.setText(dst)
    win.ext_entry.setText(ext)
    win.rename_entry.setText(base)
    win.pattern_type_combo.setCurrentText(pattern)
    if custom_text is not None:
        win.custom_pattern_entry.setText(custom_text)
    win.include_counter_check.setChecked(counter)


def run_to_the_end(qapp, win):
    win._move_and_rename()
    assert wait_until(qapp, lambda: win._worker is None), "the run never finished"


def status_lines(win) -> list:
    return [win.status_listbox.item(i).text() for i in range(win.status_listbox.count())]


def after(win, ms: int, action) -> None:
    """Run ``action`` once, ``ms`` from now (the timer dies with the window)."""
    timer = QTimer(win)
    timer.setSingleShot(True)
    timer.timeout.connect(action)
    timer.start(ms)


def answer_close_question(win, button, tries: int = 300) -> None:
    """Press a button of the real "stop and close?" box once it is on screen."""
    def press(left=tries):
        box = win._close_question
        if box is not None:
            box.button(button).click()
        elif left > 0:
            after(win, 10, lambda: press(left - 1))
    after(win, 40, press)


@pytest.fixture
def slow_moves(monkeypatch):
    """Every file takes a moment, as big files going to another drive do."""
    real = file_operations.FileRenamer._try_rename

    def slow(source_path, dest_path):
        time.sleep(0.02)
        return real(source_path, dest_path)

    monkeypatch.setattr(file_operations.FileRenamer, "_try_rename", staticmethod(slow))


def photos(src, count):
    """``count`` source files with different content; returns {name: content}."""
    originals = {f"photo{i:03}.png": f"picture {i} ".encode() * 40 for i in range(count)}
    for name, content in originals.items():
        write(os.path.join(src, name), content)
    return originals


# ── the Custom Pattern box ───────────────────────────────────────────────────

def test_the_hint_names_the_problem_while_typing_and_comes_back(window):
    fill(window, pattern="custom", custom_text="{counter}")
    assert window.custom_hint_label.text() == CustomPattern.HINT

    window.custom_pattern_entry.setText("Xmas:{counter}")
    assert "A file name cannot contain :" in window.custom_hint_label.text()
    assert window.example_label.text() == "Example: (fix the Custom Pattern first)"

    window.custom_pattern_entry.setText("{yeer},{counter}")
    assert "{yeer} is not an item" in window.custom_hint_label.text()

    window.custom_pattern_entry.setText(EXAMPLE)
    assert window.custom_hint_label.text() == CustomPattern.HINT
    assert re.fullmatch(r"Example: Christmas_\d{4}_\d{2}_MMH3_000001\.png", window.example_label.text())


def test_item_names_can_be_typed_in_any_case(window):
    fill(window, pattern="custom", custom_text="{YEAR}-{Month}-{day},{Counter}")
    assert window.custom_hint_label.text() == CustomPattern.HINT
    assert re.fullmatch(r"Example: \d{4}-\d{2}-\d{2}_000001\.png", window.example_label.text())


def test_several_problems_show_the_first_and_count_the_rest(window):
    fill(window, pattern="custom", custom_text="{yeer}:{counter}")
    text = window.custom_hint_label.text()
    assert "{yeer} is not an item" in text and "(+1 more)" in text


@pytest.mark.parametrize("typed, said", [
    ("Xmas:{counter}", "A file name cannot contain :"),
    ("Xmas/{counter}", "A file name cannot contain /"),
    ("", "The Custom Pattern box is empty."),
    ("   ", "The Custom Pattern box is empty."),
    ("{yeer}", "{yeer} is not an item"),
    ("{alt_text'Xmas'}", "is not written correctly"),
    ("NUL.{counter}", "Windows reserves"),
], ids=["colon", "slash", "empty", "spaces", "unknown item", "wrong quotes", "reserved name"])
@pytest.mark.parametrize("button", ["_move_and_rename", "_preview"])
def test_a_bad_custom_pattern_is_refused_before_anything_runs(button, typed, said, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 2)
    before = tree(src)
    fill(window, src, dst, pattern="custom", custom_text=typed)

    getattr(window, button)()

    assert window._worker is None                            # no run was started
    kind, title, text = boxes.last
    assert (kind, title) == ("critical", "Custom Pattern")
    assert said in text and "Nothing has been moved." in text
    assert tree(src) == before and not os.path.exists(dst)


def test_a_bad_custom_pattern_is_ignored_when_another_pattern_type_is_chosen(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"a")
    fill(window, src, dst, pattern="custom", custom_text="left over:{counter}")
    window.pattern_type_combo.setCurrentText("numbering")
    run_to_the_end(qapp, window)
    assert tree(dst) == {"Base_000001.png": b"a"}
    assert boxes.last[:2] == ("information", "Success")


def test_an_old_template_with_a_bad_pattern_is_caught_when_it_is_loaded(window):
    window._apply_settings({"pattern_type": "custom", "custom_pattern": "Trip:{counter}"})
    assert "A file name cannot contain :" in window.custom_hint_label.text()


# ── every run ends with a message ────────────────────────────────────────────

def test_a_normal_run_reports_how_many_files_were_moved(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 3)
    fill(window, src, dst, pattern="custom", custom_text=EXAMPLE)
    run_to_the_end(qapp, window)
    assert boxes.last == ("information", "Success", "Moved and renamed: 3")
    assert sorted(tree(dst)) == [f"Christmas_2026_01_MMH3_00000{i}.png" for i in (1, 2, 3)]
    assert window.move_button.isEnabled() and not window.cancel_button.isEnabled()
    assert not window.progress_bar.isVisible()


def test_a_second_run_continues_the_numbers(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 3)
    fill(window, src, dst, pattern="custom", custom_text=EXAMPLE)
    run_to_the_end(qapp, window)
    write(os.path.join(src, "later.png"), b"later")
    run_to_the_end(qapp, window)
    assert boxes.last == ("information", "Success", "Moved and renamed: 1")
    assert tree(dst)["Christmas_2026_01_MMH3_000004.png"] == b"later"


def test_a_run_where_every_file_fails_still_ends_with_a_message(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), b"new")
        write(os.path.join(dst, f"Trip_{name}"), b"old")     # every new name is already taken
    window.config.set("name_clash", "skip")
    fill(window, src, dst, base="Trip", pattern="prefix")
    run_to_the_end(qapp, window)

    kind, title, text = boxes.last                           # used to end without a word
    assert (kind, title) == ("critical", "No files were moved")
    assert "Moved and renamed: 0" in text and "Not moved: 2" in text
    assert "a.png: the name Trip_a.png already exists in the destination" in text
    assert tree(dst) == {"Trip_a.png": b"old", "Trip_b.png": b"old"}
    assert sorted(tree(src)) == ["a.png", "b.png"]


def test_some_failures_are_counted_apart_from_the_files_that_moved(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"new a")
    write(os.path.join(src, "b.png"), b"new b")
    write(os.path.join(dst, "Trip_a.png"), b"old a")
    window.config.set("name_clash", "skip")
    fill(window, src, dst, base="Trip", pattern="prefix")
    run_to_the_end(qapp, window)

    kind, title, text = boxes.last
    assert (kind, title) == ("warning", "Completed with errors")
    assert "Moved and renamed: 1" in text and "Not moved: 1" in text
    assert "a.png: the name Trip_a.png already exists in the destination" in text     # which file, and why
    assert tree(dst) == {"Trip_a.png": b"old a", "Trip_b.png": b"new b"}


def test_no_matching_files_says_so(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "notes.txt"))
    fill(window, src, dst, ext=".png")
    run_to_the_end(qapp, window)
    assert boxes.last == ("information", "No Files", "No '.png' files were found in the source folder.")


def test_running_again_in_the_same_folder_has_nothing_to_do(qapp, window, boxes, tmp_path):
    src, _dst = folders(tmp_path)
    photos(src, 3)
    fill(window, src, src, pattern="custom", custom_text="{counter}")
    run_to_the_end(qapp, window)
    assert boxes.last == ("information", "Success", "Moved and renamed: 3")
    after_first = tree(src)

    run_to_the_end(qapp, window)
    kind, title, text = boxes.last                           # used to say 3 files were moved and renamed
    assert (kind, title) == ("information", "Nothing to do") and "All 3 file(s) already fit the pattern" in text
    assert tree(src) == after_first


def test_one_name_for_several_files_offers_the_counter(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, name), name.encode(), JAN)
    write(os.path.join(src, "d.png"), b"d", FEB)
    before = tree(src)
    window.config.set("name_clash", "stop")
    fill(window, src, dst, pattern="datetime", counter=False)

    boxes.answer = QMessageBox.No
    run_to_the_end(qapp, window)
    kind, title, text = boxes.last
    assert (kind, title) == ("question", "Nothing was moved")
    assert "3 files would all be named Base_20260115.png" in text and "Include counter" in text
    assert tree(src) == before and not os.path.exists(dst)   # not one file moved
    assert not window.include_counter_check.isChecked()      # No leaves the box alone

    boxes.answer = QMessageBox.Yes
    run_to_the_end(qapp, window)
    assert window.include_counter_check.isChecked()          # Yes ticks it; nothing has run yet
    assert tree(src) == before

    run_to_the_end(qapp, window)
    assert boxes.last == ("information", "Success", "Moved and renamed: 4")
    assert len(tree(dst)) == 4 and tree(src) == {}


def test_an_error_inside_the_run_is_reported_not_swallowed(qapp, window, boxes, tmp_path, monkeypatch):
    src, dst = folders(tmp_path)
    photos(src, 2)

    def broken(self, *args):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(file_operations.FileRenamer, "move_and_rename", broken)
    fill(window, src, dst)
    run_to_the_end(qapp, window)
    kind, title, text = boxes.last
    assert (kind, title) == ("critical", "The run stopped early") and "the disk went away" in text
    assert window.move_button.isEnabled()


def test_the_settings_of_a_run_are_remembered(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 1)
    fill(window, src, dst, base="Holiday", pattern="custom", custom_text=EXAMPLE)
    run_to_the_end(qapp, window)
    assert window.config.get("custom_pattern") == EXAMPLE
    assert window.config.get("pattern_type") == "custom"
    assert window.config.get("last_rename_to") == "Holiday"
    assert (tmp_path / "settings" / "config.json").exists()


# ── Preview shows the very plan the run carries out ──────────────────────────

def test_preview_lists_the_plan_and_moves_nothing(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Base_000007.png"), b"earlier")
    for name in ("a.png", "b.png"):
        write(os.path.join(src, name), name.encode())
    before_src, before_dst = tree(src), tree(dst)
    fill(window, src, dst)

    window._preview()
    lines = status_lines(window)
    assert lines[0] == f"Preview: 2 of 2 file(s) would be moved to {dst}"
    assert any("Numbering continues at 8" in line for line in lines)
    assert "  a.png → Base_000008.png" in lines and "  b.png → Base_000009.png" in lines
    assert lines[-1] == "Preview only — nothing has been moved."
    assert tree(src) == before_src and tree(dst) == before_dst
    assert boxes.shown == []

    run_to_the_end(qapp, window)                             # and the run does exactly that
    assert tree(dst) == {"Base_000007.png": b"earlier", "Base_000008.png": b"a.png", "Base_000009.png": b"b.png"}


def test_preview_in_the_same_folder_says_renamed_and_counts_the_files_left_alone(window, boxes, tmp_path):
    src, _dst = folders(tmp_path)
    for name in ("000001.png", "000002.png", "new.png"):
        write(os.path.join(src, name))
    fill(window, src, src, pattern="custom", custom_text="{counter}")
    window._preview()
    lines = status_lines(window)
    assert lines[0] == f"Preview: 1 of 3 file(s) would be renamed in {src}"
    assert any("2 file(s) already fit the pattern and would be left alone" in line for line in lines)
    assert "  new.png → 000003.png" in lines


def test_preview_shows_when_nothing_could_be_moved(window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    for name in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, name), mtime=JAN)
    write(os.path.join(src, "d.png"), mtime=FEB)
    window.config.set("name_clash", "stop")
    fill(window, src, dst, pattern="datetime", counter=False)

    window._preview()
    lines = status_lines(window)
    assert lines[0].startswith("Preview: nothing would be moved. 3 of 4 file(s) have a problem")
    assert sum("another file in this run gets this same name" in line for line in lines) == 3
    kind, title, text = boxes.last
    assert (kind, title) == ("question", "Nothing would be moved")
    assert "3 files would all be named Base_20260115.png" in text
    assert not os.path.exists(dst)


# ── closing the window while files are moving ────────────────────────────────

def test_closing_mid_run_finishes_the_current_file_then_closes(qapp, window, boxes, slow_moves, tmp_path,
                                                                monkeypatch):
    src, dst = folders(tmp_path)
    originals = photos(src, 60)
    fill(window, src, dst, pattern="custom", custom_text="{counter}")
    asked = []
    ask = window._ask_stop_and_close
    monkeypatch.setattr(window, "_ask_stop_and_close", lambda: asked.append(1) or ask())

    window._move_and_rename()
    assert wait_until(qapp, lambda: window.progress_bar.value() >= 3)
    answer_close_question(window, QMessageBox.Yes)
    window.close()                                           # the X button

    assert window.isVisible() and window._close_when_done    # waiting for the file in hand
    window.close()                                           # an impatient second click
    assert len(asked) == 1 and window.isVisible()            # is not asked twice

    assert wait_until(qapp, lambda: not window.isVisible())  # then it closes by itself
    assert window._worker is None

    moved, left = tree(dst), tree(src)
    assert 0 < len(moved) < 60                               # it really stopped part-way
    assert sorted(list(moved.values()) + list(left.values())) == sorted(originals.values())   # each file once, whole
    assert leftovers(str(tmp_path)) == []
    assert boxes.last[:2] == ("information", "Stopped")
    assert f"Moved and renamed: {len(moved)}" in boxes.last[2]


def test_answering_no_keeps_the_window_open_and_the_run_going(qapp, window, boxes, slow_moves, tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 30)
    fill(window, src, dst, pattern="custom", custom_text="{counter}")

    window._move_and_rename()
    assert wait_until(qapp, lambda: window.progress_bar.value() >= 3)
    answer_close_question(window, QMessageBox.No)
    window.close()

    assert window.isVisible() and not window._close_when_done
    assert wait_until(qapp, lambda: window._worker is None)
    assert window.isVisible()                                # still open once the run is over
    assert len(tree(dst)) == 30 and tree(src) == {}
    assert boxes.last == ("information", "Success", "Moved and renamed: 30")


def test_a_run_that_ends_while_the_question_is_open_takes_the_question_away(qapp, window, boxes, slow_moves,
                                                                             tmp_path):
    src, dst = folders(tmp_path)
    photos(src, 12)
    fill(window, src, dst, pattern="custom", custom_text="{counter}")
    stuck = []

    def give_up():                                           # only if the question is never taken away
        if window._close_question is not None:
            stuck.append(True)
            window._close_question.reject()

    window._move_and_rename()
    assert wait_until(qapp, lambda: window.progress_bar.value() >= 1)
    after(window, 8000, give_up)
    window.close()                                           # nobody answers; the run ends meanwhile

    assert not stuck
    assert window._worker is None and window._close_question is None
    assert window.isVisible() and not window._close_when_done           # an unanswered question is a No
    assert len(tree(dst)) == 12 and tree(src) == {}
    assert boxes.last == ("information", "Success", "Moved and renamed: 12")

    window.close()                                           # with nothing running the X just closes
    assert not window.isVisible()


def test_closing_with_nothing_running_saves_the_form(qapp, window, tmp_path):
    fill(window, pattern="custom", custom_text=EXAMPLE, base="Holiday")
    window.close()
    assert not window.isVisible()
    assert window.config.get("custom_pattern") == EXAMPLE and window.config.get("last_rename_to") == "Holiday"


# ── templates ────────────────────────────────────────────────────────────────

def test_a_template_is_not_saved_with_a_pattern_that_cannot_run(window, boxes):
    from ui.save_template_dialog_qt import SaveTemplateDialogQt

    fill(window, pattern="custom", custom_text="Xmas:{counter}")
    dialog = SaveTemplateDialogQt(window, window)
    dialog.name_entry.setText("Holiday")
    dialog._save_template()
    kind, title, text = boxes.last
    assert (kind, title) == ("warning", "Custom Pattern") and "The template has not been saved." in text
    assert not window.template_manager.template_exists("Holiday")

    window.custom_pattern_entry.setText(EXAMPLE)
    dialog._save_template()
    assert window.template_manager.get_template("Holiday")["custom_pattern"] == EXAMPLE


def test_editing_a_template_refuses_a_pattern_that_cannot_run(window, boxes):
    from ui.edit_template_dialog_qt import EditTemplateDialogQt

    window.template_manager.save_template("Holiday", {"pattern_type": "custom", "custom_pattern": "{counter}"})
    dialog = EditTemplateDialogQt(window, window, "Holiday", window.template_manager.get_template("Holiday"))
    dialog.custom_pattern_entry.setText("a/b")
    dialog._save_template()
    assert boxes.last[:2] == ("warning", "Custom Pattern")
    assert window.template_manager.get_template("Holiday")["custom_pattern"] == "{counter}"

    dialog.custom_pattern_entry.setText("{YEAR},{counter}")
    dialog._save_template()
    assert window.template_manager.get_template("Holiday")["custom_pattern"] == "{YEAR},{counter}"


# ── the form still fits its window ───────────────────────────────────────────

def overflow(qapp, window) -> int:
    """How many pixels of the form do not fit the window at its smallest size."""
    window.resize(1000, 870)
    for _ in range(5):                                       # scroll bars settle over a few rounds
        qapp.processEvents()
    return window.findChild(QScrollArea).verticalScrollBar().maximum()


@pytest.mark.parametrize("typed", [EXAMPLE, "Xmas:{counter}", "{alt_text'Xmas'}:{yeer}"],
                         ids=["hint", "one problem", "long problem"])
def test_the_custom_pattern_form_fits_the_window_without_scrolling(typed, qapp, window):
    fill(window, pattern="custom", custom_text=typed, base="Holiday")
    assert overflow(qapp, window) == 0
    assert window.status_listbox.height() >= 150             # and the status list keeps its room


@pytest.mark.parametrize("pattern", ["numbering", "datetime", "prefix"])
def test_every_other_pattern_type_fits_the_window_too(pattern, qapp, window):
    fill(window, pattern=pattern, base="Holiday")
    assert overflow(qapp, window) == 0
