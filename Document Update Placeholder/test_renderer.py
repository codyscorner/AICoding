import unittest

from renderer import find_tags, parse_scenarios, render

USER_EXAMPLE = """Here are 4 enhanced versions of that bedroom prompt, ranging from realistic luxury to cinematic:

1. Luxury Modern Winter Retreat

An ultra-modern master bedroom featuring floor-to-ceiling windows that span an entire wall, offering breathtaking views of a pristine winter wonderland outside. Soft snowfall blankets towering pine trees.

2. High-End Architectural Design

Interior of a luxurious modern home master bedroom with expansive floor-to-ceiling windows overlooking a serene winter landscape.

Photorealistic interior design photography.
"""


class ParseTests(unittest.TestCase):
    def test_user_example(self):
        r = parse_scenarios(USER_EXAMPLE)
        self.assertEqual([s["name"] for s in r], ["Luxury Modern Winter Retreat", "High-End Architectural Design"])
        self.assertTrue(r[0]["text"].startswith("An ultra-modern master bedroom"))
        self.assertNotIn("Here are 4", r[0]["text"])            # intro dropped
        self.assertNotIn("2. High-End", r[0]["text"])           # title lines are not in the text
        self.assertTrue(r[1]["text"].endswith("Photorealistic interior design photography."))
        self.assertIn("\n\nPhotorealistic", r[1]["text"])         # inner paragraph break kept

    def test_markdown_and_word_variants(self):
        txt = "**1. Cosy Cabin**\nWood stove.\n\n### 2. Beach House\nSea view.\n\nOption 3: Loft\nBrick walls.\n---\n"
        r = parse_scenarios(txt)
        self.assertEqual([s["name"] for s in r], ["Cosy Cabin", "Beach House", "Loft"])
        self.assertEqual(r[2]["text"], "Brick walls.")             # --- separator stripped

    def test_numbered_points_inside_a_scenario_are_not_titles(self):
        txt = "1. Cabin\nFeatures:\n1. Add a fireplace.\n2. Add a rug.\n\n2. Beach\nSea."
        r = parse_scenarios(txt)
        self.assertEqual([s["name"] for s in r], ["Cabin", "Beach"])
        self.assertIn("1. Add a fireplace.", r[0]["text"])

    def test_no_titles_gives_one_unnamed_snippet(self):
        self.assertEqual(parse_scenarios("just a paragraph\nof text"), [{"name": "", "text": "just a paragraph\nof text"}])

    def test_empty(self):
        self.assertEqual(parse_scenarios("  \n\n"), [])


class RenderTests(unittest.TestCase):
    def test_basic_substitution(self):
        out, missing = render("A {{scene}} B", {"scene": "bedroom"})
        self.assertEqual(out, "A bedroom B")
        self.assertEqual(missing, [])

    def test_repeated_tag_replaced_everywhere(self):
        out, _ = render("{{a}} and {{a}}", {"a": "x"})
        self.assertEqual(out, "x and x")

    def test_whitespace_inside_braces(self):
        out, _ = render("{{ scene }}", {"scene": "x"})
        self.assertEqual(out, "x")

    def test_missing_and_empty_left_in_place(self):
        out, missing = render("{{a}} {{b}} {{a}}", {"b": ""})
        self.assertEqual(out, "{{a}} {{b}} {{a}}")
        self.assertEqual(missing, ["a", "b"])

    def test_single_pass_no_reexpansion(self):
        out, _ = render("{{a}}", {"a": "{{b}}", "b": "boom"})
        self.assertEqual(out, "{{b}}")

    def test_multiline_snippet_and_single_braces_untouched(self):
        out, _ = render("{keep} {{a}}", {"a": "l1\nl2"})
        self.assertEqual(out, "{keep} l1\nl2")

    def test_find_tags_unique_in_order(self):
        self.assertEqual(find_tags("{{b}} {{a}} {{b}} {{ c }}"), ["b", "a", "c"])


if __name__ == "__main__":
    unittest.main()
