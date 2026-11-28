import shutil
import tempfile
import time
import unittest
from pathlib import Path

from main import UNDO, Agent, World


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "a.txt").write_text("x = 1\n")
        self.world = World(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def agent(self, *answers, window=30 * 86400):
        it = iter(answers)
        return Agent(self.world, approve=lambda card: next(it), reversal_window_s=window)


class ApprovalTests(Base):
    def test_edits_need_no_card_risky_actions_do(self):
        a = self.agent(True, True)
        a.edit_file("a.txt", "1", "2")
        self.assertEqual(a.cards, [])
        a.refund("9", 5)
        a.send_email("x@example.com", "hi")
        self.assertEqual(len(a.cards), 2)
        self.assertIn("CANNOT be undone", a.cards[1])
        self.assertIn("5.00 EUR", a.cards[0])

    def test_declined_means_nothing_happens(self):
        a = self.agent(False, False)
        self.assertEqual(a.refund("9", 5), "not approved")
        self.assertEqual(a.send_email("x@example.com", "hi"), "not approved")
        self.assertEqual((self.world.refunds, self.world.sent, a.log), ([], [], []))

    def test_every_action_has_an_undo_class(self):
        self.assertEqual(set(UNDO.values()), {"reversible", "compensable", "irreversible"})


class UndoTests(Base):
    def test_undo_restores_compensates_and_is_honest(self):
        a = self.agent(True, True)
        a.edit_file("a.txt", "1", "2")
        a.refund("9", 5)
        a.send_email("x@example.com", "hi")
        out = a.undo_all()
        self.assertIn("can't be undone", out[0])
        self.assertIn("reversal of refund #1", out[1])
        self.assertEqual((self.root / "a.txt").read_text(), "x = 1\n")
        self.assertEqual([r["amount"] for r in self.world.refunds], [5, -5])
        self.assertEqual(a.undo_all(), [out[0]])                 # second undo doesn't repeat the done ones

    def test_conflict_is_detected_and_shown(self):
        a = self.agent()
        a.edit_file("a.txt", "1", "2")
        (self.root / "a.txt").write_text("x = 2\ny = 3\n")
        out = a.undo_all()
        self.assertIn("CONFLICT", out[0])
        self.assertIn("+y = 3", out[0])
        self.assertEqual((self.root / "a.txt").read_text(), "x = 2\ny = 3\n")

    def test_reversal_window(self):
        a = self.agent(True, window=0.01)
        a.refund("9", 5)
        time.sleep(0.05)
        self.assertIn("window has passed", a.undo_all()[0])
        self.assertEqual(len(self.world.refunds), 1)


if __name__ == "__main__":
    unittest.main()
