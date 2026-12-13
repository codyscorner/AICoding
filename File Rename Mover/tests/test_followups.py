"""Natural sort, prefix example, date-format labels, Base Name, default folders,
damaged settings files, the template list and the arrow image."""
import json
import os
import re
from datetime import datetime

import pytest
from PySide6.QtWidgets import QFileDialog

from config import ConfigManager
from file_operations import FileRenamer
from helpers import JAN, folders, make_renamer, numbering, tree, write
from rename_patterns import CustomPattern, DateTimeFormat, DateTimePattern, PrefixPattern, datetime_label
from sorting import FileSorter, SortBy, SortOrder, natural_key
from templates import TemplateManager

from test_window import boxes, fill, run_to_the_end, window  # noqa: F401  (fixtures)


# ── 9: natural sort ──────────────────────────────────────────────────────────

def test_numbers_inside_names_sort_as_numbers():
    names = ["cami1.png", "cami10.png", "cami11.png", "cami2.png", "cami3.png"]
    assert sorted(names, key=natural_key) == ["cami1.png", "cami2.png", "cami3.png", "cami10.png", "cami11.png"]


def test_natural_order_copes_with_any_mix_of_names():
    names = ["a", "A", "a1", "a01", "1", "10", "2", "", "b-2x", "b-10x", "b-2"]
    ordered = sorted(names, key=natural_key)          # must not raise
    assert ordered == sorted(ordered, key=natural_key)
    assert ordered.index("2") < ordered.index("10")
    assert ordered.index("b-2x") < ordered.index("b-10x")


def test_sorting_by_name_is_natural_in_both_directions(tmp_path):
    names = ["cami1.png", "cami10.png", "cami2.png"]
    up = FileSorter.sort_files(str(tmp_path), names, SortBy.NAME, SortOrder.ASCENDING)
    down = FileSorter.sort_files(str(tmp_path), names, SortBy.NAME, SortOrder.DESCENDING)
    assert up == ["cami1.png", "cami2.png", "cami10.png"]
    assert down == list(reversed(up))


def test_files_with_the_same_date_come_out_in_natural_name_order(tmp_path):
    for name in ("cami10.png", "cami2.png", "cami1.png"):
        write(tmp_path / name, mtime=JAN)
    got = FileSorter.sort_files(str(tmp_path), ["cami10.png", "cami2.png", "cami1.png"], SortBy.DATE_MODIFIED)
    assert got == ["cami1.png", "cami2.png", "cami10.png"]


def test_a_run_numbers_the_files_in_natural_order(tmp_path):
    src, dst = folders(tmp_path)
    for name in ("cami1.png", "cami10.png", "cami2.png"):
        write(os.path.join(src, name), name.encode())
    outcome = make_renamer(numbering()).move_and_rename(src, dst, ".png", "Base")
    assert outcome.moved == 3
    got = tree(dst)
    assert got["Base_000002.png"] == b"cami2.png"
    assert got["Base_000003.png"] == b"cami10.png"


# ── 10: prefix has no "keep original name" switch ────────────────────────────

def test_prefix_always_keeps_the_original_name():
    pattern = PrefixPattern(prefix="Vacation")
    assert pattern.generate_filename("x", ".jpg", 1, "C:/pics/IMG_4021.jpg") == "Vacation_IMG_4021.jpg"
    assert not pattern.has_counter
    with pytest.raises(TypeError):
        PrefixPattern(prefix="Vacation", keep_original_name=False)


def test_the_prefix_example_shows_what_the_result_really_is(window):
    fill(window, base="Vacation", ext=".jpg", pattern="prefix")
    assert window.example_label.text() == "Example: Vacation_IMG_4021.jpg"


# ── 12: date format labels say what comes out ────────────────────────────────

def _shape_of(label: str) -> str:
    """Regex for what a label promises: YYYY, MM, DD, HH, SS are digits, the rest is literal."""
    out, i = "", 0
    while i < len(label):
        for token, digits in (("YYYY", 4), ("MM", 2), ("DD", 2), ("HH", 2), ("SS", 2)):
            if label.startswith(token, i):
                out += rf"\d{{{digits}}}"
                i += len(token)
                break
        else:
            out += re.escape(label[i])
            i += 1
    return out


@pytest.mark.parametrize("fmt", list(DateTimeFormat))
def test_every_label_matches_the_name_it_produces(fmt, tmp_path):
    path = write(tmp_path / "f.png", mtime=JAN)
    pattern = DateTimePattern(datetime_format=fmt, include_counter=False, use_file_date=True)
    name = pattern.generate_filename("Base", ".png", 1, path)
    assert re.fullmatch(rf"Base_{_shape_of(fmt.label)}\.png", name), (fmt.label, name)


def test_the_dash_formats_are_labelled_with_dashes():
    assert DateTimeFormat.YYYY_MM_DD.label == "YYYY-MM-DD"
    assert DateTimeFormat.YYYY_MM_DD_HH_MM_SS.label == "YYYY-MM-DD_HH-MM-SS"
    assert DateTimeFormat.YYYYMMDD.label == "YYYYMMDD"


@pytest.mark.parametrize("text", ["YYYY_MM_DD", "YYYY-MM-DD", " YYYY-MM-DD "])
def test_old_and_new_spellings_find_the_same_format(text):
    assert DateTimeFormat.from_label(text) is DateTimeFormat.YYYY_MM_DD
    assert datetime_label(text) == "YYYY-MM-DD"


def test_an_unknown_format_is_left_alone_not_guessed():
    assert datetime_label("nonsense") == "nonsense"
    with pytest.raises(KeyError):
        DateTimeFormat.from_label("nonsense")


def test_the_drop_down_shows_the_labels_and_old_saved_names_still_select(window):
    shown = [window.datetime_format_combo.itemText(i) for i in range(window.datetime_format_combo.count())]
    assert shown == [fmt.label for fmt in DateTimeFormat]
    window._apply_settings({"datetime_format": "YYYY_MM_DD_HH_MM_SS"})      # as an older version saved it
    assert window.datetime_format_combo.currentText() == "YYYY-MM-DD_HH-MM-SS"


def test_a_run_with_a_dash_format_still_writes_dashes(window, tmp_path, qapp):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), mtime=JAN)
    fill(window, src, dst, pattern="datetime")
    window.datetime_format_combo.setCurrentText("YYYY-MM-DD")
    run_to_the_end(qapp, window)
    assert list(tree(dst)) == ["Base_2026-01-15_000001.png"]


# ── 14: Base Name only when it is used; default folders stay put ─────────────

def test_a_custom_pattern_that_never_uses_the_base_name_can_leave_it_empty(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    write(os.path.join(src, "b.png"))
    outcome = make_renamer(CustomPattern('{alt_text"Trip"},{year}')).move_and_rename(src, dst, ".png", "")
    assert outcome.moved == 2 and not outcome.blocked
    assert sorted(tree(dst)) == ["Trip_2026_000001.png", "Trip_2026_000002.png"]


@pytest.mark.parametrize("pattern", [numbering(), PrefixPattern(prefix="Trip")])
def test_every_other_pattern_still_needs_the_base_name(pattern, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    with pytest.raises(ValueError):
        FileRenamer(rename_pattern=pattern).build_plan(src, dst, ".png", "")


def test_the_base_name_folder_option_needs_the_base_name_even_for_custom(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    with pytest.raises(ValueError):
        FileRenamer(rename_pattern=CustomPattern("{counter}"), base_name_folder=True).build_plan(src, dst, ".png", "")


def test_a_base_name_that_is_typed_is_checked_even_when_not_needed(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    with pytest.raises(ValueError):
        FileRenamer(rename_pattern=CustomPattern("{counter}")).build_plan(src, dst, ".png", "a/b")


def test_the_window_runs_a_custom_pattern_without_a_base_name(window, tmp_path, qapp, boxes):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    fill(window, src, dst, base="", pattern="custom", custom_text='{alt_text"Trip"},{original}')
    assert window.example_label.text() == "Example: Trip_IMG_4021_000001.png"
    run_to_the_end(qapp, window)
    assert list(tree(dst)) == ["Trip_a_000001.png"]
    assert boxes.last[1] == "Success"


def test_the_window_still_asks_for_a_base_name_where_it_is_used(window, tmp_path, boxes):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    fill(window, src, dst, base="", pattern="numbering")
    window._move_and_rename()
    assert boxes.last[:2] == ("critical", "Error") and "base name" in boxes.last[2]
    assert tree(dst) == {}


def test_the_window_asks_for_a_base_name_when_a_folder_is_named_after_it(window, tmp_path, boxes):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    fill(window, src, dst, base="", pattern="custom", custom_text="{counter}")
    window.base_name_folder_check.setChecked(True)
    window._move_and_rename()
    assert "base name" in boxes.last[2]


def _window_with(tmp_path, config=None, templates=None):
    from ui.main_window_qt import MainWindowQt
    settings = tmp_path / "settings"
    settings.mkdir(exist_ok=True)
    if config is not None:
        (settings / "config.json").write_text(json.dumps(config))
    if templates is not None:
        (settings / "templates.json").write_text(json.dumps(templates))
    win = MainWindowQt(ConfigManager(settings / "config.json"), "test", TemplateManager(settings / "templates.json"))
    win.show()
    return win, settings


def test_browsing_dropping_and_closing_leave_the_default_folders_alone(qapp, tmp_path, boxes, monkeypatch):
    win, settings = _window_with(tmp_path, {"default_source_folder": "D:/Chosen/From",
                                            "default_destination_folder": "D:/Chosen/To"})
    try:
        assert win.source_entry.text() == "D:/Chosen/From"
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: "D:/Browsed"))
        win._browse_source()
        win._on_dest_dropped("D:/Dropped")
        win.dest_entry.setText("D:/Dropped")
        win.close()
    finally:
        win.deleteLater()
    saved = json.loads((settings / "config.json").read_text())
    assert saved["default_source_folder"] == "D:/Chosen/From"
    assert saved["default_destination_folder"] == "D:/Chosen/To"
    assert saved["last_source_folder"] == "D:/Browsed"
    assert saved["last_destination_folder"] == "D:/Dropped"


def test_the_form_starts_with_the_default_folder_or_else_the_last_one(qapp, tmp_path, boxes):
    win, _ = _window_with(tmp_path, {"default_source_folder": "D:/Default", "last_source_folder": "D:/Last",
                                     "last_destination_folder": "D:/LastTo"})
    try:
        assert win.source_entry.text() == "D:/Default"
        assert win.dest_entry.text() == "D:/LastTo"
    finally:
        win.deleteLater()


def test_a_window_without_defaults_remembers_the_folders_from_last_time(qapp, tmp_path, boxes):
    first, settings = _window_with(tmp_path)
    first.source_entry.setText("D:/One")
    first.dest_entry.setText("D:/Two")
    first.close()
    first.deleteLater()
    second, _ = _window_with(tmp_path)
    try:
        assert (second.source_entry.text(), second.dest_entry.text()) == ("D:/One", "D:/Two")
    finally:
        second.deleteLater()


# ── 16: a damaged settings or templates file ─────────────────────────────────

def _kept(folder, name):
    return [p for p in os.listdir(folder) if p.startswith(name + ".damaged_")]


@pytest.mark.parametrize("junk", ["{not json", "", "[1, 2]", "\"text\"", "\u00ff\u00fe"])
def test_a_damaged_settings_file_is_kept_and_the_user_is_told(tmp_path, junk):
    path = tmp_path / "config.json"
    path.write_bytes(junk.encode("latin-1"))
    config = ConfigManager(path)
    assert config.get("pattern_type") == "numbering"                     # defaults
    assert "settings" in config.load_warning and "default settings" in config.load_warning
    kept = _kept(tmp_path, "config.json")
    assert len(kept) == 1 and (tmp_path / kept[0]).read_bytes() == junk.encode("latin-1")
    assert json.loads(path.read_text())["pattern_type"] == "numbering"    # a fresh, valid file


def test_a_good_settings_file_and_a_missing_one_give_no_warning(tmp_path):
    assert ConfigManager(tmp_path / "missing.json").load_warning is None
    (tmp_path / "good.json").write_text(json.dumps({"sort_by": "size"}))
    good = ConfigManager(tmp_path / "good.json")
    assert good.load_warning is None and good.get("sort_by") == "size"
    assert _kept(tmp_path, "good.json") == []


def test_saving_settings_leaves_no_half_written_file(tmp_path):
    config = ConfigManager(tmp_path / "config.json")
    config.set("sort_by", "size")
    assert config.save()
    assert sorted(os.listdir(tmp_path)) == ["config.json"]
    assert json.loads((tmp_path / "config.json").read_text())["sort_by"] == "size"


def test_a_damaged_templates_file_is_kept_and_not_wiped_by_the_next_save(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{ damaged")
    templates = TemplateManager(path)
    assert templates.get_template_names() == []
    assert "templates" in templates.load_warning
    kept = _kept(tmp_path, "templates.json")
    assert len(kept) == 1 and (tmp_path / kept[0]).read_text() == "{ damaged"
    assert templates.save_template("New", {"pattern_type": "numbering"})
    assert TemplateManager(path).get_template_names() == ["New"]
    assert (tmp_path / kept[0]).read_text() == "{ damaged"               # still there, untouched


def test_templates_that_are_not_valid_are_left_out_and_the_rest_load(tmp_path):
    path = tmp_path / "templates.json"
    original = {"Good": {"pattern_type": "prefix"}, "Bad": "not a template", "Worse": [1]}
    path.write_text(json.dumps(original))
    templates = TemplateManager(path)
    assert templates.get_template_names() == ["Good"]
    assert "2 template(s)" in templates.load_warning
    kept = _kept(tmp_path, "templates.json")
    assert len(kept) == 1 and json.loads((tmp_path / kept[0]).read_text()) == original
    assert path.exists()                                                 # a copy was kept, the file stays


def test_the_window_tells_the_user_once(qapp, tmp_path, boxes):
    settings = tmp_path / "settings"
    settings.mkdir()
    (settings / "config.json").write_text("{ damaged")
    (settings / "templates.json").write_text("[]")
    from ui.main_window_qt import MainWindowQt
    win = MainWindowQt(ConfigManager(settings / "config.json"), "test", TemplateManager(settings / "templates.json"))
    win.show()
    try:
        for _ in range(5):
            qapp.processEvents()
        warnings = [t for kind, title, t in boxes.shown if kind == "warning" and title == "A saved file was damaged"]
        assert len(warnings) == 2
        assert "settings" in warnings[0] and "templates" in warnings[1]
        assert all(".damaged_" in w for w in warnings)
        win._show_load_warnings()                                        # nothing is said twice
        assert len([1 for kind, *_ in boxes.shown if kind == "warning"]) == 2
    finally:
        win.deleteLater()


def test_a_healthy_start_says_nothing(qapp, tmp_path, boxes):
    win, _ = _window_with(tmp_path)
    try:
        for _ in range(5):
            qapp.processEvents()
        assert boxes.shown == []
    finally:
        win.deleteLater()


# ── 17: managing templates must not re-apply one over the form ───────────────

def _two_templates(tmp_path):
    return {
        "Alpha": {"pattern_type": "numbering", "last_rename_to": "AlphaBase"},
        "Beta": {"pattern_type": "prefix", "last_rename_to": "BetaBase"},
    }


def test_refreshing_the_template_list_leaves_the_form_alone(qapp, tmp_path, boxes):
    win, _ = _window_with(tmp_path, templates=_two_templates(tmp_path))
    try:
        win.template_combo.blockSignals(True)
        win.template_combo.setCurrentText("Beta")                        # the second one: the case that used to re-apply
        win.template_combo.blockSignals(False)
        win.rename_entry.setText("Unsaved edit")
        win.pattern_type_combo.setCurrentText("custom")

        win._refresh_template_list()

        assert win.template_combo.currentText() == "Beta"
        assert win.rename_entry.text() == "Unsaved edit"
        assert win.pattern_type_combo.currentText() == "custom"
    finally:
        win.deleteLater()


def test_editing_renaming_duplicating_and_deleting_keep_the_form(qapp, tmp_path, boxes):
    win, _ = _window_with(tmp_path, templates=_two_templates(tmp_path))
    try:
        win.template_combo.blockSignals(True)
        win.template_combo.setCurrentText("Beta")
        win.template_combo.blockSignals(False)
        win.rename_entry.setText("Unsaved edit")
        manager = win.template_manager

        manager.save_template("Beta", {"pattern_type": "prefix", "last_rename_to": "Edited"})
        win._refresh_template_list()
        assert manager.rename_template("Beta", "Gamma")
        win._refresh_template_list("Gamma")                              # what the dialog does after a rename
        assert win.template_combo.currentText() == "Gamma"
        assert manager.duplicate_template("Gamma", "Gamma copy")
        win._refresh_template_list()
        assert manager.delete_template("Alpha")
        win._refresh_template_list()

        assert win.template_combo.currentText() == "Gamma"
        assert win.rename_entry.text() == "Unsaved edit"
        assert [win.template_combo.itemText(i) for i in range(win.template_combo.count())] == \
            ["Gamma", "Gamma copy"]
    finally:
        win.deleteLater()


def test_choosing_a_template_in_the_list_still_loads_it(qapp, tmp_path, boxes):
    win, _ = _window_with(tmp_path, templates=_two_templates(tmp_path))
    try:
        win.template_combo.setCurrentText("Beta")
        assert win.rename_entry.text() == "BetaBase"
        assert win.pattern_type_combo.currentText() == "prefix"
    finally:
        win.deleteLater()


def test_the_template_dialog_keeps_the_form_when_renaming(qapp, tmp_path, boxes, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from ui.manage_templates_dialog_qt import ManageTemplatesDialogQt
    win, _ = _window_with(tmp_path, templates=_two_templates(tmp_path))
    try:
        win.template_combo.blockSignals(True)
        win.template_combo.setCurrentText("Beta")
        win.template_combo.blockSignals(False)
        win.rename_entry.setText("Unsaved edit")
        dialog = ManageTemplatesDialogQt(win, win)
        dialog.template_listbox.setCurrentRow(1)                         # Beta
        monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Renamed", True)))
        dialog._rename_template()
        assert win.template_manager.template_exists("Renamed")
        assert win.template_combo.currentText() == "Renamed"
        assert win.rename_entry.text() == "Unsaved edit"
        dialog.deleteLater()
    finally:
        win.deleteLater()


# ── 21: the arrow image ──────────────────────────────────────────────────────

def test_the_arrow_is_kept_in_the_app_folder_and_drawn_once(qapp, tmp_path, monkeypatch):
    from ui import styles_qt
    monkeypatch.setattr(styles_qt, "_app_folder", lambda: str(tmp_path))
    monkeypatch.setattr(styles_qt, "_arrow_paths", {})
    drawn = []
    real = styles_qt._draw_arrow
    monkeypatch.setattr(styles_qt, "_draw_arrow", lambda color, path: drawn.append(path) or real(color, path))

    first = styles_qt.make_arrow_icon("#ff4444")
    for _ in range(5):                                                   # five more dialogs opening
        assert styles_qt.make_arrow_icon("#ff4444") == first
    assert drawn == [os.path.join(str(tmp_path), "combo_arrow_ff4444.png")]
    assert first == drawn[0].replace("\\", "/") and os.path.exists(first)


def test_an_arrow_already_on_disk_is_used_not_redrawn(qapp, tmp_path, monkeypatch):
    from ui import styles_qt
    monkeypatch.setattr(styles_qt, "_app_folder", lambda: str(tmp_path))
    monkeypatch.setattr(styles_qt, "_arrow_paths", {})
    styles_qt.make_arrow_icon("#ff4444")
    monkeypatch.setattr(styles_qt, "_arrow_paths", {})                   # a new start of the app
    monkeypatch.setattr(styles_qt, "_draw_arrow", lambda *a: pytest.fail("drawn again"))
    assert styles_qt.make_arrow_icon("#ff4444").endswith("combo_arrow_ff4444.png")


def test_the_temp_folder_is_only_a_fallback(qapp, tmp_path, monkeypatch):
    from ui import styles_qt
    monkeypatch.setattr(styles_qt, "_app_folder", lambda: str(tmp_path / "no such folder"))
    monkeypatch.setattr(styles_qt, "_arrow_paths", {})
    monkeypatch.setattr(styles_qt.tempfile, "gettempdir", lambda: str(tmp_path))
    path = styles_qt.make_arrow_icon("#ff4444")
    assert path.startswith(str(tmp_path).replace("\\", "/")) and os.path.exists(path)


def test_no_arrow_when_nothing_can_be_written(qapp, tmp_path, monkeypatch):
    from ui import styles_qt
    monkeypatch.setattr(styles_qt, "_app_folder", lambda: str(tmp_path / "no such folder"))
    monkeypatch.setattr(styles_qt, "_arrow_paths", {})
    monkeypatch.setattr(styles_qt.tempfile, "gettempdir", lambda: str(tmp_path / "also missing"))
    assert styles_qt.make_arrow_icon("#ff4444") == ""
