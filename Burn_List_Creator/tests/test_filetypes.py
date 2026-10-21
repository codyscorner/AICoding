from core.filetypes import Matcher, kind_label, parse_mask


def test_parse_mask_matches_other_apps():
    assert parse_mask("*.mp4, mkv, .PDF, oct*.*") == ["*.mp4", "*.mkv", "*.pdf", "oct*.*"]


def test_presets_and_masks():
    videos = Matcher(["Videos"])
    assert videos("Holiday.MP4") and videos("a.ts") and not videos("a.jpg")
    images = Matcher(["images"])
    assert images("x.CR2") and images("x.png") and not images("x.mp4")
    both = Matcher(["Videos", "*.psd", "IMG_*"])
    assert both("a.mkv") and both("a.psd") and both("IMG_0001.dat") and not both("a.txt")
    assert Matcher(["mp4, mov"])("a.mov")                         # bare-extension shorthand, comma list


def test_match_all_forms():
    for sel in (None, [], ["All Files"], ["*.*"], ["*"]):
        assert Matcher(sel)("anything.xyz") and Matcher(sel)("noextension")


def test_other_is_everything_unlisted():
    other = Matcher(["Other"])
    assert other("a.xyz") and other("README") and not other("a.mp4") and not other("a.jpg") and not other("a.pdf")


def test_custom_presets_override():
    m = Matcher(["Mine"], {"Mine": "*.abc, def"})
    assert m("x.abc") and m("x.def") and not m("x.mp4")


def test_kind_labels():
    assert kind_label(None) == "Archive" and kind_label(["All Files"]) == "Archive"
    assert kind_label(["videos"]) == "Videos"
    assert kind_label(["*.mp4, *.mkv"]) == "mp4_mkv"
