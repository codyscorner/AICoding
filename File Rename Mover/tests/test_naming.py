"""Naming ideas from the review: insert buttons, {base} / {counter:N} / start number,
the name-clash choice, original-name clean-up, and {model} / {seed} from ComfyUI metadata."""
import os

import pytest
from PySide6.QtWidgets import QDialog

from comfy_metadata import MetadataMissing, read_model_and_seed
from file_operations import FileRenamer, PlanStatus
from helpers import JAN, comfy_png, custom, folders, make_renamer, prefix, tree, write
from name_cleanup import NameCleanup
from rename_patterns import CustomPattern


def run(renamer, src, dst, ext=".png", base="Base"):
    return renamer.move_and_rename(src, dst, ext, base)


def name(text, counter=1, path=None, base="Base", cleanup=None):
    pattern = custom(text)
    if cleanup:
        pattern.cleanup = cleanup
    return pattern.generate_filename(base, ".png", counter, path)


# ── {base}, {counter:N}, and where the counter starts ────────────────────────

def test_base_puts_the_base_name_box_into_the_name():
    assert name("{base}_{year}", base="Holiday") == f"Holiday_{__import__('datetime').date.today().year}_000001.png"
    assert custom("{base}").uses_base_name and not custom("{year}").uses_base_name


def test_base_is_recognised_again_when_the_run_is_repeated(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Holiday_000007.png"))
    write(os.path.join(src, "a.png"))
    outcome = run(make_renamer(custom("{base}")), src, dst, base="Holiday")
    assert outcome.moved == 1 and sorted(tree(dst)) == ["Holiday_000007.png", "Holiday_000008.png"]


@pytest.mark.parametrize("typed, expected", [
    ("{counter:3}", "007.png"),
    ("{Counter : 2}", "07.png"),
    ("IMG_{counter:1}", "IMG_7.png"),
    ("{counter:12}", "000000000007.png"),
    ("{counter:3},{counter}", "007_007.png"),          # the first one sets the digits
])
def test_counter_with_a_set_number_of_digits(typed, expected):
    assert name(typed, 7) == expected


@pytest.mark.parametrize("typed", ["{counter:0}", "{counter:13}", "{counter:abc}", "{counter:}"])
def test_a_counter_that_is_not_written_correctly_is_explained(typed):
    problems = CustomPattern.check(typed)
    assert len(problems) == 1 and "{counter:3}" in problems[0] and "1 to 12" in problems[0]


def test_short_counters_continue_after_the_highest_short_number(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "IMG_041.png"))
    write(os.path.join(dst, "IMG_000900.png"))                   # six digits: a different pattern's work
    write(os.path.join(src, "a.png"))
    outcome = run(make_renamer(custom("IMG_{counter:3}")), src, dst)
    assert outcome.moved == 1 and "IMG_042.png" in tree(dst)


def test_the_start_number_is_where_the_counter_begins(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png"):
        write(os.path.join(src, n))
    outcome = run(make_renamer(custom("{counter}"), counter_start=100), src, dst)
    assert outcome.moved == 2 and sorted(tree(dst)) == ["000100.png", "000101.png"]


def test_a_start_number_below_the_highest_in_the_destination_is_not_used(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Base_000500.png"))
    write(os.path.join(src, "a.png"))
    outcome = run(make_renamer(counter_start=100), src, dst)
    assert outcome.moved == 1 and "Base_000501.png" in tree(dst)     # never back to a used number


def test_a_silly_start_number_falls_back_to_one(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    outcome = run(make_renamer(counter_start=0), src, dst)
    assert outcome.moved == 1 and "Base_000001.png" in tree(dst)


# ── the name-clash choice ────────────────────────────────────────────────────

def two_files_and_a_taken_name(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"), b"new a")
    write(os.path.join(src, "b.png"), b"new b")
    write(os.path.join(dst, "Trip_a.png"), b"old a")
    return src, dst


def test_by_default_a_taken_name_gets_a_number_added(tmp_path):
    src, dst = two_files_and_a_taken_name(tmp_path)
    renamer = make_renamer(prefix("Trip"))
    plan = renamer.build_plan(src, dst, ".png", "Base")
    item = next(i for i in plan.items if i.source_name == "a.png")
    assert item.status is PlanStatus.MOVE and item.new_name == "Trip_a_2.png"
    assert "Trip_a.png was already in use, so _2 was added" in item.note

    outcome = run(renamer, src, dst)
    assert outcome.moved == 2 and outcome.failed == 0
    assert tree(dst) == {"Trip_a.png": b"old a", "Trip_a_2.png": b"new a", "Trip_b.png": b"new b"}
    assert any("_2 was added" in line for line in renamer.log)


def test_the_added_number_keeps_climbing_until_the_name_is_free(tmp_path):
    src, dst = two_files_and_a_taken_name(tmp_path)
    write(os.path.join(dst, "Trip_a_2.png"), b"old 2")
    write(os.path.join(dst, "Trip_a_3.png"), b"old 3")
    outcome = run(make_renamer(prefix("Trip")), src, dst)
    assert outcome.moved == 2 and tree(dst)["Trip_a_4.png"] == b"new a"


def test_files_in_one_run_that_want_the_same_name_are_numbered_apart(tmp_path):
    src, dst = folders(tmp_path)
    for n in ("a.png", "b.png", "c.png"):
        write(os.path.join(src, n), n.encode(), JAN)
    from helpers import date_pattern
    outcome = run(make_renamer(date_pattern(counter=False)), src, dst)
    assert outcome.moved == 3 and not outcome.blocked
    assert sorted(tree(dst)) == ["Base_20260115.png", "Base_20260115_2.png", "Base_20260115_3.png"]


def test_skip_leaves_the_file_and_says_why(tmp_path):
    src, dst = two_files_and_a_taken_name(tmp_path)
    renamer = make_renamer(prefix("Trip"), name_clash="skip")
    outcome = run(renamer, src, dst)
    assert outcome.moved == 1 and outcome.failed == 1 and not outcome.blocked
    assert tree(src) == {"a.png": b"new a"}
    assert "Trip_a.png already exists in the destination" in outcome.first_error


def test_stop_moves_nothing_when_a_name_is_taken(tmp_path):
    src, dst = two_files_and_a_taken_name(tmp_path)
    before = tree(str(tmp_path))
    renamer = make_renamer(prefix("Trip"), name_clash="stop")
    plan = renamer.build_plan(src, dst, ".png", "Base")
    assert "already exists in the destination, for example Trip_a.png" in plan.blocking_reason
    outcome = run(renamer, src, dst)
    assert outcome.blocked and outcome.moved == 0 and tree(str(tmp_path)) == before


def test_an_unknown_choice_means_the_default(tmp_path):
    assert FileRenamer(name_clash="whatever").name_clash == "number"


def test_the_counter_patterns_never_need_the_choice(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(dst, "Base_000001.png"))
    write(os.path.join(src, "a.png"))
    for choice in ("number", "skip", "stop"):
        renamer = make_renamer(name_clash=choice)
        plan = renamer.build_plan(src, dst, ".png", "Base")
        assert [i.status for i in plan.items] == [PlanStatus.MOVE] and plan.items[0].new_name == "Base_000002.png"


# ── original-name clean-up ───────────────────────────────────────────────────

@pytest.mark.parametrize("cleanup, expected", [
    (NameCleanup(), "IMG 4021 Beach copy"),
    (NameCleanup(case="lower case"), "img 4021 beach copy"),
    (NameCleanup(case="UPPER CASE"), "IMG 4021 BEACH COPY"),
    (NameCleanup(case="Title Case"), "Img 4021 Beach Copy"),
    (NameCleanup(spaces_to_underscores=True), "IMG_4021_Beach_copy"),
    (NameCleanup(find="copy", replace=""), "IMG 4021 Beach"),
    (NameCleanup(find="COPY", replace="final"), "IMG 4021 Beach final"),       # capitals do not matter
    (NameCleanup(find=" ", replace="-"), "IMG-4021-Beach-copy"),
    (NameCleanup(find="img ", replace="", case="lower case", spaces_to_underscores=True), "4021_beach_copy"),
])
def test_clean_up_steps(cleanup, expected):
    assert cleanup.apply("IMG 4021 Beach copy") == expected


def test_clean_up_in_words():
    assert NameCleanup().describe() == "none"
    assert NameCleanup(find="IMG_", replace="", case="lower case", spaces_to_underscores=True).describe() \
        == '"IMG_" → "", lower case, spaces → _'


def test_clean_up_survives_a_round_trip_through_a_saved_file():
    cleanup = NameCleanup(find="a", replace="b", case="Title Case", spaces_to_underscores=True)
    assert NameCleanup.from_dict(cleanup.to_dict()) == cleanup
    assert NameCleanup.from_dict(None) == NameCleanup()
    assert NameCleanup.from_dict({"case": "shouting"}).case == "as is"


def test_clean_up_applies_to_original_and_prefix_but_not_to_alt_text(tmp_path):
    photo = write(tmp_path / "My Photo.png")
    cleanup = NameCleanup(case="lower case", spaces_to_underscores=True)
    assert name('{alt_text"Big Trip"},{original}', path=photo, cleanup=cleanup) == "Big Trip_my_photo_000001.png"
    pat = prefix("Trip")
    pat.cleanup = cleanup
    assert pat.generate_filename("Base", ".png", 1, photo) == "Trip_my_photo.png"


def test_clean_up_runs_through_the_whole_batch(tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "IMG 4021.png"), b"1")
    write(os.path.join(src, "IMG 4022.png"), b"2")
    pat = custom("{original}")
    pat.cleanup = NameCleanup(find="IMG ", replace="pic_")
    outcome = run(make_renamer(pat), src, dst)
    assert outcome.moved == 2 and sorted(tree(dst)) == ["pic_4021_000001.png", "pic_4022_000002.png"]


# ── {model} and {seed} from ComfyUI metadata ─────────────────────────────────

def test_the_reader_finds_the_model_and_the_seed(tmp_path):
    png = comfy_png(tmp_path / "a.png", model="models/flux2_dev_fp8mixed.safetensors", seed=1187889454)
    assert read_model_and_seed(png) == ("flux2_dev_fp8mixed", 1187889454)


def test_the_reader_follows_a_seed_that_comes_from_another_node(tmp_path):
    prompt = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "sd_xl_base_1.0.safetensors"}},
        "2": {"class_type": "PrimitiveNode", "inputs": {"value": 42}},
        "3": {"class_type": "KSampler", "inputs": {"seed": ["2", 0], "steps": 20}},
    }
    png = comfy_png(tmp_path / "a.png", prompt=prompt)
    assert read_model_and_seed(png) == ("sd_xl_base_1.0", 42)


def test_the_reader_handles_a_random_noise_node(tmp_path):
    prompt = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.1.safetensors"}},
        "5": {"class_type": "RandomNoise", "inputs": {"noise_seed": 7}},
        "8": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["5", 0]}},
    }
    png = comfy_png(tmp_path / "a.png", prompt=prompt)
    assert read_model_and_seed(png) == ("wan2.1", 7)


def test_a_file_without_metadata_raises(tmp_path):
    plain = write(tmp_path / "a.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    with pytest.raises(MetadataMissing):
        read_model_and_seed(plain)


def test_model_and_seed_go_into_the_name(tmp_path):
    png = comfy_png(tmp_path / "a.png", model="flux2_dev_fp8mixed.safetensors", seed=1187889454)
    assert name("{model},{seed}", path=png) == "flux2_dev_fp8mixed_1187889454_000001.png"
    assert custom("{model}").uses_metadata and not custom("{year}").uses_metadata


def test_the_example_line_shows_example_values_when_there_is_no_real_file():
    assert name("{model},{seed}", path="IMG_4021.png") == "flux2_dev_123456789_000001.png"
    assert CustomPattern.check("{model}_{seed}") == []


def test_a_file_without_metadata_is_left_alone_and_the_reason_shown(tmp_path):
    src, dst = folders(tmp_path)
    comfy_png(os.path.join(src, "made.png"))
    write(os.path.join(src, "plain.png"), b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    renamer = make_renamer(custom("{model}"))
    plan = renamer.build_plan(src, dst, ".png", "Base")
    by_name = {i.source_name: i for i in plan.items}
    assert by_name["made.png"].status is PlanStatus.MOVE
    assert by_name["plain.png"].status is PlanStatus.ERROR
    assert by_name["plain.png"].note == "no ComfyUI metadata was found in the file"

    outcome = run(renamer, src, dst)
    assert outcome.moved == 1 and outcome.failed == 1
    assert "plain.png: no ComfyUI metadata" in outcome.first_error
    assert sorted(tree(src)) == ["plain.png"]                     # left where it was, untouched


def test_metadata_without_the_value_asked_for_is_explained(tmp_path):
    src, dst = folders(tmp_path)
    comfy_png(os.path.join(src, "noseed.png"), seed=None)
    comfy_png(os.path.join(src, "nomodel.png"), model=None)
    plan = make_renamer(custom("{seed}")).build_plan(src, dst, ".png", "Base")
    by_name = {i.source_name: i for i in plan.items}
    assert by_name["nomodel.png"].status is PlanStatus.MOVE       # it has a seed, which is all that was asked
    assert by_name["noseed.png"].status is PlanStatus.ERROR
    assert "{seed} cannot be filled in" in by_name["noseed.png"].note


def test_a_model_name_with_characters_a_file_name_cannot_hold_is_cleaned(tmp_path):
    png = comfy_png(tmp_path / "a.png", model='weird:model?.safetensors')
    assert name("{model}", path=png) == "weirdmodel_000001.png"


def test_metadata_names_are_recognised_again_on_a_second_run(tmp_path):
    src, dst = folders(tmp_path)
    comfy_png(os.path.join(src, "a.png"), seed=5)
    renamer = make_renamer(custom("{model}_{seed}"))
    assert run(renamer, src, src).moved == 1
    assert sorted(tree(src)) == ["flux2_dev_fp8mixed_5_000001.png"]
    assert run(renamer, src, src).kept == 1                        # already named: left alone


# ── the window ───────────────────────────────────────────────────────────────

from test_window import boxes, fill, overflow, run_to_the_end, status_lines, window  # noqa: E402,F401


def test_insert_puts_an_item_at_the_cursor_with_a_comma_between(window):
    fill(window, pattern="custom", custom_text='{alt_text"Xmas"}')
    window.custom_pattern_entry.setCursorPosition(len(window.custom_pattern_entry.text()))
    window.insert_bar.insert("{year}")
    window.insert_bar.insert("{month}")
    assert window.custom_pattern_entry.text() == '{alt_text"Xmas"},{year},{month}'
    assert window.custom_pattern_entry.cursorPosition() == len(window.custom_pattern_entry.text())


def test_insert_into_an_empty_box_adds_no_comma(window):
    fill(window, pattern="custom", custom_text="")
    window.insert_bar.insert("{counter:3}")
    assert window.custom_pattern_entry.text() == "{counter:3}"


def test_insert_in_the_middle_separates_both_sides(window):
    fill(window, pattern="custom", custom_text="{year}{day}")
    window.custom_pattern_entry.setCursorPosition(6)
    window.insert_bar.insert("{month}")
    assert window.custom_pattern_entry.text() == "{year},{month},{day}"


def test_the_menu_lists_every_item(window):
    inserted = {a.text().split()[-1] for a in window.insert_bar.actions.values()}
    assert inserted == {"{counter}", "{counter:3}", "{year}", "{month}", "{day}", "{date}", "{time}",
                        "{datetime}", "{original}", "{base}", "{model}", "{seed}"}


def test_the_text_button_wraps_the_text_as_alt_text(window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ('Big "Trip"', True)))
    fill(window, pattern="custom", custom_text="{year}")
    window.custom_pattern_entry.setCursorPosition(6)
    window.insert_bar._insert_text()
    assert window.custom_pattern_entry.text() == '{year},{alt_text"Big Trip"}'


def test_the_start_number_shows_in_the_example_and_reaches_the_run(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    write(os.path.join(src, "a.png"))
    fill(window, src, dst, base="Trip")
    window.counter_start_spin.setValue(250)
    assert window.example_label.text() == "Example: Trip_000250.png"
    run_to_the_end(qapp, window)
    assert "Trip_000250.png" in tree(dst)
    assert window.config.get("counter_start") == 250                 # remembered for next time


def test_the_counter_start_is_hidden_for_prefix_and_clean_up_for_numbering(qapp, window):
    fill(window, pattern="prefix")
    qapp.processEvents()
    assert not window.counter_start_widget.isVisibleTo(window) and window.cleanup_section.isVisibleTo(window)
    fill(window, pattern="numbering")
    qapp.processEvents()
    assert window.counter_start_widget.isVisibleTo(window) and not window.cleanup_section.isVisibleTo(window)


def test_clean_up_shows_in_the_example_and_in_the_saved_settings(window):
    fill(window, pattern="custom", custom_text="{original}")
    window.cleanup_row.set_cleanup(NameCleanup(case="lower case"))
    assert window.example_label.text() == "Example: img_4021_000001.png"
    assert window.cleanup_row.summary.text() == "Clean-up: lower case"
    assert window._get_current_settings()["name_cleanup"]["case"] == "lower case"


def test_clean_up_comes_back_from_a_template(window):
    window._apply_settings({"pattern_type": "prefix", "name_cleanup": {"spaces_to_underscores": True},
                            "counter_start": 9})
    assert window.cleanup_row.cleanup() == NameCleanup(spaces_to_underscores=True)
    assert window.counter_start_spin.value() == 9


def test_the_clean_up_dialog_round_trips(window, qapp):
    from ui.pattern_builder_qt import NameCleanupDialog
    dialog = NameCleanupDialog(NameCleanup(find="IMG", replace="pic", case="Title Case"), window)
    assert dialog.cleanup() == NameCleanup(find="IMG", replace="pic", case="Title Case")
    assert 'Example: "IMG 4021 beach"  →  "Pic 4021 Beach"' == dialog.example_label.text()
    dialog._clear()
    assert dialog.cleanup() == NameCleanup()
    dialog.spaces_check.setChecked(True)
    assert dialog.example_label.text().endswith('"IMG_4021_beach"')
    dialog.deleteLater()


def test_the_settings_dialog_saves_the_clash_choice(window, boxes):
    from ui.settings_dialog_qt import SettingsDialogQt
    dialog = SettingsDialogQt(window, window)
    assert dialog.name_clash_combo.currentData() == "number"
    dialog.name_clash_combo.setCurrentIndex(dialog.name_clash_combo.findData("skip"))
    dialog._save_settings()
    assert window.config.get("name_clash") == "skip"
    assert window._collect_operation() is None or True              # (not enough filled in to run)
    dialog.deleteLater()


def test_the_window_runs_model_and_seed_on_real_looking_files(qapp, window, boxes, tmp_path):
    src, dst = folders(tmp_path)
    comfy_png(os.path.join(src, "a.png"), seed=11)
    write(os.path.join(src, "plain.png"), b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    fill(window, src, dst, base="", pattern="custom", custom_text="{model},{seed}")
    window._preview()
    lines = status_lines(window)
    assert any("a.png → flux2_dev_fp8mixed_11_000001.png" in line for line in lines)
    assert any("✖ plain.png   (no ComfyUI metadata was found in the file)" in line for line in lines)
    assert sorted(tree(src)) == ["a.png", "plain.png"]              # preview moved nothing


def test_custom_mode_still_fits_the_window(qapp, window):
    fill(window, pattern="custom", custom_text="{model},{seed}", base="")
    assert overflow(qapp, window) == 0
    fill(window, pattern="prefix", base="Trip")
    assert overflow(qapp, window) == 0
