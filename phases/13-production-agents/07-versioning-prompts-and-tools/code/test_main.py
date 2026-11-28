import copy
import unittest

from main import (PROMPT_V1, RECORDED, REFUND_V1, Registry, bump_version, diff_tool, eval_gate, replay_check,
                  validate_call)


def changed(**edits):
    s = copy.deepcopy(REFUND_V1)
    for fn in edits.values():
        fn(s)
    return s


class DiffTests(unittest.TestCase):
    def test_no_change(self):
        self.assertEqual(diff_tool(REFUND_V1, copy.deepcopy(REFUND_V1)), ("none", []))

    def test_breaking_changes_are_major(self):
        cases = [
            lambda s: s["parameters"]["properties"].pop("reason"),
            lambda s: s["parameters"]["properties"]["amount"].update(type="string"),
            lambda s: s["parameters"]["required"].append("reason"),
            lambda s: s["parameters"]["properties"]["reason"].update(enum=["damaged"]),
            lambda s: (s["parameters"]["properties"].update(x={"type": "string"}), s["parameters"]["required"].append("x")),
            lambda s: s.update(name="issue_refund"),
        ]
        for fn in cases:
            self.assertEqual(diff_tool(REFUND_V1, changed(a=fn))[0], "major")

    def test_additions_are_minor_and_wording_is_patch(self):
        self.assertEqual(diff_tool(REFUND_V1, changed(a=lambda s: s["parameters"]["properties"].update(n={"type": "boolean"})))[0], "minor")
        self.assertEqual(diff_tool(REFUND_V1, changed(a=lambda s: s["parameters"]["properties"]["reason"]["enum"].append("x")))[0], "minor")
        self.assertEqual(diff_tool(REFUND_V1, changed(a=lambda s: s["parameters"]["required"].remove("amount")))[0], "minor")
        self.assertEqual(diff_tool(REFUND_V1, changed(a=lambda s: s.update(description="x")))[0], "patch")

    def test_bump(self):
        self.assertEqual([bump_version("1.4.2", b) for b in ("major", "minor", "patch", "none")],
                         ["2.0.0", "1.5.0", "1.4.3", "1.4.2"])


class RegistryTests(unittest.TestCase):
    def test_versions_hashes_releases_and_rollback(self):
        reg = Registry()
        self.assertEqual(reg.add_tool(REFUND_V1)[0], "1.0.0")
        self.assertEqual(reg.add_tool(copy.deepcopy(REFUND_V1))[:2], ("1.0.0", "none"))
        p = reg.add_prompt(PROMPT_V1)
        self.assertEqual(p, reg.add_prompt(PROMPT_V1))                          # content-addressed
        r1 = reg.release("m", p, {"refund": "1.0.0"}, "a")
        self.assertEqual(r1, reg.release("m", p, {"refund": "1.0.0"}, "other notes"))   # notes don't change identity
        r2 = reg.release("m2", p, {"refund": "1.0.0"}, "")
        reg.promote(r1)
        reg.promote(r2)
        self.assertEqual(reg.rollback(), r1)

    def test_replay_and_eval_gates(self):
        reg = Registry()
        reg.add_tool(REFUND_V1)
        broken = changed(a=lambda s: s["parameters"]["properties"]["amount"].update(type="integer"))
        v, bump, _ = reg.add_tool(broken)
        p = reg.add_prompt(PROMPT_V1)
        rel = reg.release("m", p, {"refund": v}, "")
        fails = replay_check(reg, rel, RECORDED)
        self.assertEqual(len(fails), 2)                                       # 40.0 and 12.5 aren't integers
        self.assertEqual(eval_gate(reg, rel, 1.0), (1.0, True))
        p2 = reg.add_prompt("You are the refunds agent.")
        self.assertFalse(eval_gate(reg, reg.release("m", p2, {"refund": "1.0.0"}, ""), 1.0)[1])

    def test_validate_call(self):
        self.assertIsNone(validate_call({"order_id": "1", "amount": 3}, REFUND_V1))
        self.assertIn("unknown", validate_call({"order_id": "1", "amount": 3, "x": 1}, REFUND_V1))
        self.assertIn("not in", validate_call({"order_id": "1", "amount": 3, "reason": "bored"}, REFUND_V1))


if __name__ == "__main__":
    unittest.main()
