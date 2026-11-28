import unittest

from main import SCHEMA, Decision, batch, chat, core, extract, on_ticket, render_form, submit_form, validate


class CoreTests(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(core({"order_id": "1", "reason": "damaged", "amount": 10}).decision, "approve")
        self.assertEqual(core({"order_id": "1", "reason": "late", "amount": 50}).amount, 10.0)
        self.assertEqual(core({"order_id": "1", "reason": "changed_mind", "amount": 5}).decision, "reject")
        big = core({"order_id": "1", "reason": "damaged", "amount": 300})
        self.assertEqual((big.decision, big.needs_human), ("escalate", True))


class ValidateTests(unittest.TestCase):
    def test_errors(self):
        self.assertEqual(validate({"order_id": "123", "reason": "late", "amount": "5"}), [])
        errs = validate({"order_id": "x", "reason": "bored", "amount": "0"})
        self.assertEqual(len(errs), 3)
        self.assertIn("Order number is required", validate({"reason": "late", "amount": 3}))

    def test_optional_fields(self):
        self.assertTrue(SCHEMA["customer_note"]["optional"])
        self.assertEqual(validate({"order_id": "123", "reason": "late", "amount": 3, "customer_note": ""}), [])


class SurfaceTests(unittest.TestCase):
    def test_chat_asks_until_complete(self):
        d, t = chat(["refund please", "order 4411, it arrived damaged", "25 eur"])
        self.assertEqual((d.decision, d.amount), ("approve", 25.0))
        self.assertEqual(sum(line.startswith("agent: Could") for line in t), 2)
        d, t = chat(["order 4411 arrived damaged, 25 eur"])
        self.assertEqual(sum(line.startswith("agent: Could") for line in t), 0)
        self.assertIsNone(chat(["hello"])[0])

    def test_extract_does_not_guess(self):
        self.assertEqual(extract("it costs about forty", {}), {})
        self.assertEqual(extract("order 991", {"reason": "late"}), {"reason": "late", "order_id": "991"})

    def test_form_is_generated_from_the_schema_and_validates_first(self):
        form = render_form()
        for spec in SCHEMA.values():
            self.assertIn(spec["label"], form)
        self.assertIn("Order number *", form)
        self.assertNotIn("Customer's message *", form)
        self.assertIsInstance(submit_form({"order_id": "12", "reason": "late", "amount": 1}), list)
        self.assertIsInstance(submit_form({"order_id": "123", "reason": "late", "amount": 1}), Decision)

    def test_event_review(self):
        t = {"id": "T", "order": "500", "category": "damaged", "order_total": 20.0, "body": "x"}
        r = on_ticket(t, lambda d: ("rejected", "Let me check with the warehouse."))
        self.assertEqual((r["suggested"], r["review"], r["sent"]), ("approve", "rejected", "Let me check with the warehouse."))

    def test_batch_keeps_going_after_bad_rows(self):
        rows = batch("order_id,reason,amount\nxx,damaged,1\n123,late,10\n,,\n")
        self.assertEqual([r["status"] for r in rows], ["error", "partial", "error"])


if __name__ == "__main__":
    unittest.main()
