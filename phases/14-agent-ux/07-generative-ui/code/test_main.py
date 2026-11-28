import json
import unittest

from main import FALLBACK, GOOD, INJECTED, MAX_DEPTH, SNEAKY, SpecError, normalize, render, ui_from_model, validate


class ValidateTests(unittest.TestCase):
    def test_good_spec(self):
        validate(GOOD)
        page = render(GOOD)
        self.assertIn('<button data-action="start_return"', page)
        self.assertIn('rel="noopener noreferrer"', page)

    def test_each_attack_is_rejected(self):
        for label, spec in SNEAKY:
            with self.assertRaises(SpecError, msg=label):
                validate(spec)

    def test_props_and_structure(self):
        bad = [{"type": "text", "props": {"value": 5}},
               {"type": "text", "props": {"value": "x", "onclick": "y"}},
               {"type": "text", "props": {"value": "x"}, "children": [{"type": "text"}]},
               {"type": "table", "props": {"columns": ["a", "b"], "rows": [["1"]]}},
               {"type": "text", "props": {"value": "x" * 501}},
               {"props": {}}]
        for spec in bad:
            with self.assertRaises(SpecError):
                validate(spec)

    def test_limits(self):
        deep = {"type": "text", "props": {"value": "x"}}
        for _ in range(MAX_DEPTH + 1):
            deep = {"type": "card", "props": {"title": "t"}, "children": [deep]}
        with self.assertRaises(SpecError):
            validate(deep)
        wide = {"type": "card", "props": {}, "children": [{"type": "text", "props": {"value": "x"}}] * 80}
        with self.assertRaises(SpecError):
            validate(wide)


class RenderTests(unittest.TestCase):
    def test_text_is_always_escaped(self):
        page, status = ui_from_model(json.dumps(INJECTED), FALLBACK)
        self.assertEqual(status, "rendered")
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img", page)
        self.assertIn("&lt;script&gt;", page)

    def test_fallback_never_raises(self):
        for raw in ("not json", "[]", '{"type": "html"}', json.dumps(SNEAKY[0][1])):
            page, status = ui_from_model(raw, "plain <b>answer</b>")
            self.assertTrue(status.startswith("fallback"))
            self.assertEqual(page, "<p>plain &lt;b&gt;answer&lt;/b&gt;</p>")

    def test_normalize_only_unwraps_the_matching_wrapper(self):
        inner = {"type": "card", "props": {"title": "t"}}
        self.assertEqual(normalize({"card": inner}), (inner, True))
        self.assertEqual(normalize({"table": inner})[1], False)
        self.assertEqual(normalize({"a": inner, "b": inner})[1], False)
        self.assertTrue(ui_from_model(json.dumps({"card": inner}), "x")[1].startswith("rendered"))
        wrapped_attack = {"link": {"type": "link", "props": {"label": "x", "href": "javascript:alert(1)"}}}
        self.assertTrue(ui_from_model(json.dumps(wrapped_attack), "x")[1].startswith("fallback"))


if __name__ == "__main__":
    unittest.main()
