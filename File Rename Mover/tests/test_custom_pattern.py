"""Custom Pattern: items, alt text, the automatic counter, and the check before a run."""
import os
import re
from datetime import datetime

import pytest

from filename_rules import invalid_filename_reason
from helpers import DAY, EXAMPLE, JAN, comfy_png, custom, date_pattern, negative_dates_fail, numbering, prefix, write
from rename_patterns import CustomPattern, DateTimeFormat


def name(text, counter=1, path=None, ext=".png"):
    return custom(text).generate_filename("Base", ext, counter, path)


# ── items ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("typed", ["{Year}", "{YEAR}", "{yEaR}", "{ year }", "{ Year}"])
def test_item_names_are_not_case_sensitive(typed, tmp_path):
    photo = write(tmp_path / "photo1.png")
    assert name(typed, path=photo) == name("{year}", path=photo) == "2026_000001.png"


@pytest.mark.parametrize("item", CustomPattern.ITEM_NAMES)
def test_every_item_works_in_capitals(item, tmp_path):
    photo = comfy_png(tmp_path / "photo1.png")
    lower = name("{" + item + "}", 3, photo)
    assert name("{" + item.upper() + "}", 3, photo) == lower
    assert "{" not in lower                                  # really replaced, not left as text


def test_only_the_item_name_is_lower_cased_never_the_text_around_it(tmp_path):
    photo = write(tmp_path / "Photo One.png")
    assert name('IMG_{ALT_TEXT"MiXeD Case"}_{Original}', path=photo) == "IMG_MiXeD Case_Photo One_000001.png"


def test_the_example_this_was_built_for(tmp_path):
    photo = write(tmp_path / "photo1.png", mtime=JAN)
    assert name(EXAMPLE, path=photo) == "Christmas_2026_01_MMH3_000001.png"


def test_date_items_come_from_the_files_modified_date(tmp_path):
    photo = write(tmp_path / "a.png", mtime=datetime(2025, 3, 9, 14, 30, 5).timestamp())
    assert name("{date}_{time}_{counter}", path=photo) == "20250309_143005_000001.png"
    assert name("{datetime}_{counter}", path=photo) == "20250309_143005_000001.png"
    assert name("{year}-{month}-{day}_{counter}", path=photo) == "2025-03-09_000001.png"


# ── the counter is always there ──────────────────────────────────────────────

@pytest.mark.parametrize("typed, expected", [
    (EXAMPLE, "Christmas_2026_01_MMH3_000007.png"),
    ("{original}", "photo1_000007.png"),
    ("{year}{month}", "202601_000007.png"),
    ("Trip", "Trip_000007.png"),
    ("Trip_", "Trip_000007.png"),              # no doubled underscore
    ("Trip-", "Trip-000007.png"),
    ("{year},", "2026_000007.png"),            # the trailing comma is already the separator
    ("", "000007.png"),                        # nothing typed: the counter alone, never ".png"
    ("   ", "000007.png"),
])
def test_a_counter_is_added_when_the_pattern_has_none(typed, expected, tmp_path):
    photo = write(tmp_path / "photo1.png", mtime=JAN)
    assert name(typed, 7, photo) == expected


@pytest.mark.parametrize("typed, expected", [
    ("{counter}", "000007.png"),
    ("{Counter}", "000007.png"),
    ("{COUNTER},{year}", "000007_2026.png"),
    ("IMG_{counter}_{date}", "IMG_000007_20260115.png"),
    (EXAMPLE + ",{counter}", "Christmas_2026_01_MMH3_000007.png"),
])
def test_a_counter_the_user_placed_is_used_where_it_is_and_not_added_again(typed, expected, tmp_path):
    photo = write(tmp_path / "photo1.png", mtime=JAN)
    assert name(typed, 7, photo) == expected


def test_every_custom_pattern_has_a_counter():
    for typed in ("", "{original}", EXAMPLE, "{date}", "plain text", "{counter}"):
        assert custom(typed).has_counter


def test_two_files_never_get_the_same_name_from_one_pattern(tmp_path):
    a = write(tmp_path / "a.png", mtime=JAN)
    b = write(tmp_path / "b.png", mtime=JAN)
    assert name(EXAMPLE, 1, a) != name(EXAMPLE, 2, b)


# ── commas and alt text ──────────────────────────────────────────────────────

def test_a_comma_between_items_becomes_an_underscore(tmp_path):
    photo = write(tmp_path / "a.png", mtime=JAN)
    assert name("{year}, {month} ,{day},{counter}", path=photo) == "2026_01_15_000001.png"


def test_alt_text_is_inserted_as_typed_and_never_scanned(tmp_path):
    photo = write(tmp_path / "a.png", mtime=JAN)
    assert name('{alt_text"A, B {year}"},{counter}', path=photo) == "A, B {year}_000001.png"


@pytest.mark.parametrize("typed, kept", [
    ("Christmas", "Christmas"),
    ("a/b\\c", "abc"),                       # would add folder levels
    ("C:evil", "Cevil"),                     # a colon would hide the file in a data stream
    ('q"u<o>t|e?*', "quote"),
    ("..\\..\\evil", "evil"),
    ("  padded.  ", "padded"),
    ("tab\there", "tabhere"),
    ("???", ""),
])
def test_alt_text_is_cleaned_for_use_in_a_file_name(typed, kept):
    assert CustomPattern.sanitize_alt_text(typed) == kept


def test_text_from_the_original_name_is_never_read_as_an_item_or_a_comma(tmp_path):
    odd = write(tmp_path / "{year},{counter} a,b.png", mtime=JAN)
    assert name("{original}", 5, odd) == "{year},{counter} a,b_000005.png"


def test_something_in_braces_that_is_not_an_item_is_left_as_typed():
    assert name("{nope}_{counter}") == "{nope}_000001.png"      # the check refuses it before a run


# ── the check before a run ───────────────────────────────────────────────────

@pytest.mark.parametrize("typed", [
    "{counter}", EXAMPLE, EXAMPLE + ",{counter}", "{Year}_{Counter}", "{ year }", "IMG_{counter}_{datetime}",
    '{alt_text"A, B"},{counter}', '{ALT_TEXT"Xmas"}', "{original}", "Trip (2026) {counter}", "  {counter}  ",
    '{alt_text"a/b:c"}',                      # illegal characters inside alt text are simply removed
])
def test_check_accepts(typed):
    assert CustomPattern.check(typed) == []


@pytest.mark.parametrize("typed, says", [
    ("", "empty"),
    ("   ", "empty"),
    ("Xmas:{counter}", "cannot contain :"),
    ("Xmas/{counter}", "cannot contain /"),
    ("Xmas\\{counter}", "cannot contain \\"),
    ("what?{counter}", "cannot contain ?"),
    ("a*b", "cannot contain *"),
    ('"quoted"{counter}', 'cannot contain "'),
    ("{count}", "{count} is not an item"),
    ("{counter", "{ or }"),
    ("counter}", "{ or }"),
    ("{{year}}", "{ or }"),
    ("{alt_text'Xmas'},{counter}", "straight double quotes"),
    ("{alt_text“Xmas”}", "straight double quotes"),
    ('{alt_text"Xmas},{counter}', "straight double quotes"),
    ('{alt_text"a"b"}', "straight double quotes"),
    ("{alt_text}", "straight double quotes"),
    ('{alt text"Xmas"}', "straight double quotes"),
    ('{alt_text"???"}', "nothing left"),
    ('{alt_text"CON"}.{counter}', "reserves"),
])
def test_check_refuses_and_says_why(typed, says):
    problems = CustomPattern.check(typed)
    assert problems, f"{typed!r} was accepted"
    assert says in " ".join(problems)


def test_check_never_changes_what_was_typed():
    typed = "Xmas:{Year}"
    CustomPattern.check(typed)
    assert typed == "Xmas:{Year}"


def test_a_long_unknown_item_is_shortened_in_the_message():
    problems = CustomPattern.check("{" + "x" * 80 + "}")
    assert len(problems[0]) < 200 and "..." in problems[0]


# ── recognising names a pattern has already made ─────────────────────────────

PATTERNS = [
    custom("{counter}"), custom(EXAMPLE), custom("{original},{counter}"), custom("{counter},{original}"),
    custom("{date}_{time}_{counter}"), custom('{alt_text"A.B (1)"},{original}'), custom("IMG_{counter}_{datetime}"),
    numbering(), date_pattern(True), date_pattern(True, DateTimeFormat.YYYY_MM_DD_HH_MM_SS),
    date_pattern(True, DateTimeFormat.MMDDYYYY),
]


@pytest.mark.parametrize("pattern", PATTERNS, ids=lambda p: getattr(p, "pattern_string", type(p).__name__))
def test_a_pattern_recognises_every_name_it_makes(pattern, tmp_path):
    rx = pattern.name_regex("Base", ".png")
    for counter, (stem, when) in enumerate([("a", JAN), ("b b", JAN + 40 * DAY), ("c_000123", JAN - 300 * DAY)], 1):
        made = pattern.generate_filename("Base", ".png", counter * 37, write(tmp_path / f"{stem}.png", mtime=when))
        match = rx.match(made)
        assert match, f"{made} is not recognised"
        assert int(match.group("n")) == counter * 37
        assert rx.match(made.upper())                       # Windows names are not case sensitive


@pytest.mark.parametrize("fmt", list(DateTimeFormat))
def test_date_pattern_without_counter_recognises_its_names(fmt, tmp_path):
    pattern = date_pattern(False, fmt)
    made = pattern.generate_filename("Base", ".png", 1, write(tmp_path / "a.png"))
    assert pattern.name_regex("Base", ".png").match(made)
    assert not pattern.has_counter


def test_a_date_is_not_read_as_a_file_number():
    rx = numbering().name_regex("Base", ".png")
    assert rx.match("Base_000007.png")
    assert not rx.match("Base_20260115.png")                # eight digits: a date, not number 20,260,115
    assert not rx.match("Base_12.png")
    assert not rx.match("Other_000007.png")
    assert not rx.match("Base_000007.jpg")


def test_custom_counter_pattern_ignores_names_that_only_look_similar():
    rx = custom("{counter}").name_regex("Base", ".png")
    assert rx.match("000123.png")
    for other in ("1234567.png", "12345.png", "IMG_000123.png", "000123_a.png", "000123.jpg"):
        assert not rx.match(other)


def test_prefix_pattern_recognises_a_file_that_already_has_the_prefix():
    rx = prefix("Trip").name_regex("Base", ".jpg")
    assert rx.match("Trip_IMG_4021.jpg")
    assert not rx.match("IMG_4021.jpg")
    assert not rx.match("Trip_.jpg")
    assert not prefix("Trip").has_counter


def test_text_with_regex_characters_is_matched_literally():
    rx = custom('{alt_text"A.B (1)+"},{counter}').name_regex("Base", ".png")
    assert rx.match("A.B (1)+_000001.png")
    assert not rx.match("AxB (1)+_000001.png")


# ── a date that cannot be read ───────────────────────────────────────────────

@pytest.mark.skipif(not negative_dates_fail(), reason="this platform can read pre-1970 file dates")
def test_an_unreadable_file_date_becomes_todays_date_instead_of_an_error(tmp_path):
    photo = write(tmp_path / "old.png", mtime=-DAY)
    this_year = datetime.now().strftime("%Y")
    assert name("{year}", path=photo) == f"{this_year}_000001.png"
    assert date_pattern(True).generate_filename("Base", ".png", 1, photo).startswith(f"Base_{this_year}")


# ── what Windows accepts ─────────────────────────────────────────────────────

@pytest.mark.parametrize("good", ["a.png", "Christmas_2026_01_MMH3_000001.png", "a b..png", " lead.png", "CONSOLE.png"])
def test_usable_names(good):
    assert invalid_filename_reason(good) is None


@pytest.mark.parametrize("bad, says", [
    ("", "empty"), ("...", "empty"), ("Xmas:000001.png", ":"), ("a/b.png", "/"), ("a\\b.png", "\\"),
    ("a?.png", "?"), ("tab\t.png", "control"), ("trailing.png ", "ends with"), ("trailing.", "ends with"),
    ("NUL.png", "reserves"), ("com1.tar.gz", "reserves"), ("x" * 300 + ".png", "longer"),
])
def test_unusable_names(bad, says):
    assert says in invalid_filename_reason(bad)


def test_every_generated_name_ends_with_the_extension(tmp_path):
    photo = write(tmp_path / "ends with dot..png")
    made = name("{original}", path=photo)
    assert made == "ends with dot._000001.png" and invalid_filename_reason(made) is None
    assert re.fullmatch(r".+\.png", made)
    assert os.path.splitext(made)[1] == ".png"
