import unittest

from main import SIDE_EFFECTS, TRACE, build_view, count_calls, render_html, render_text


def call(tool, args, ok=True, out="x", ms=1):
    return {"agent": "main", "tool": tool, "args": args, "ok": ok, "ms": ms, "out": out}


class ViewTests(unittest.TestCase):
    def test_demo_trace(self):
        rows = build_view(TRACE)
        self.assertEqual(len(rows), 6)
        self.assertEqual(count_calls(TRACE), 13)
        self.assertEqual([r.title for r in rows if r.side_effect],
                         ["Edited inventory/stock.py", "Ran `python3 -m unittest`", "Posted to #inventory-team"])

    def test_retries_fold_into_one_row_with_a_note(self):
        rows = build_view([call("bash", {"command": "make"}, ok=False, out="boom"), call("bash", {"command": "make"})])
        self.assertEqual(len(rows), 1)
        self.assertIn("failed 1×, then succeeded", rows[0].note)
        rows = build_view([call("bash", {"command": "make"}, ok=False)] * 3)
        self.assertFalse(rows[0].ok)
        self.assertIn("failed all 3 attempts", rows[0].note)

    def test_reads_group_but_side_effects_never_do(self):
        reads = [call("read_file", {"path": f"f{i}.py"}) for i in range(4)]
        self.assertEqual(len(build_view(reads)), 1)
        edits = [call("edit_file", {"path": f"f{i}.py", "old": "a", "new": "b"}) for i in range(3)]
        self.assertEqual(len(build_view(edits)), 3)
        self.assertTrue(all(r.side_effect for r in build_view(edits)))
        self.assertTrue({"edit_file", "bash", "send_message"} <= SIDE_EFFECTS)

    def test_failed_reads_are_not_hidden_in_a_group(self):
        rows = build_view([call("read_file", {"path": "a"}), call("read_file", {"path": "b"}, ok=False, out="error: missing"),
                           call("read_file", {"path": "c"})])
        self.assertEqual([r.ok for r in rows], [True, False, True])

    def test_subagent_is_one_row_with_children(self):
        sub = build_view(TRACE)[1]
        self.assertEqual(len(sub.children), 3)
        self.assertIn("    1. ✓ Listed files", render_text([sub]))

    def test_unknown_tools_get_a_generic_label(self):
        self.assertEqual(build_view([call("weird", {}, out="hello")])[0].title, "Called weird")

    def test_html_escapes_untrusted_text(self):
        evil = call("send_message", {"to": "<script>alert(1)</script>", "text": "<img src=x onerror=alert(1)>"})
        page = render_html(build_view([evil]), "t<title>")
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("<details", page)


if __name__ == "__main__":
    unittest.main()
