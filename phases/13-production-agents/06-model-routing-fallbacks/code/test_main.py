import random
import unittest

from main import OUTAGE, STRATEGIES, Breaker, CallError, Strategy, World, looks_easy, make_tasks, simulate


class BreakerTests(unittest.TestCase):
    def test_opens_after_three_failures_then_probes(self):
        b = Breaker()
        for t in (0, 1):
            b.record(False, t)
        self.assertTrue(b.allow(2))
        b.record(False, 2)
        self.assertFalse(b.allow(3))
        self.assertTrue(b.allow(30_002))                     # half-open: one probe allowed
        b.record(True, 30_003)
        self.assertEqual((b.failures, b.trips), (0, 1))

    def test_success_resets_the_count(self):
        b = Breaker()
        b.record(False, 0)
        b.record(False, 0)
        b.record(True, 0)
        b.record(False, 0)
        self.assertTrue(b.allow(1))


class WorldTests(unittest.TestCase):
    def test_outage_only_hits_provider_a(self):
        w = World(random.Random(0), now=OUTAGE[0] + 1)
        with self.assertRaises(CallError) as e:
            w.call("a-large", hard=False)
        self.assertEqual(e.exception.status, 503)
        w.now = OUTAGE[0] + 1
        try:
            w.call("b-large", hard=False)
        except CallError as e2:
            self.assertNotEqual(e2.status, 503)


class StrategyTests(unittest.TestCase):
    def test_router(self):
        self.assertTrue(looks_easy({"text": "When does the store open?"}))
        self.assertFalse(looks_easy({"text": "Draft a refund decision"}))
        self.assertFalse(looks_easy({"text": "x" * 80}))

    def test_tasks_are_seeded(self):
        self.assertEqual(make_tasks(random.Random(3)), make_tasks(random.Random(3)))

    def test_non_retryable_errors_are_not_retried(self):
        class Bad(World):
            def call(self, model, hard):
                self.calls += 1
                raise CallError(400)
        w = Bad(random.Random(0))
        self.assertIsNone(Strategy("s", retries=5).call_with_retries(w, "a-large", False))
        self.assertEqual(w.calls, 1)

    def test_the_comparison(self):
        r = {s.name[0]: simulate(s) for s in STRATEGIES}
        self.assertLess(r["1"]["success"], 0.8)                  # the outage costs a third of requests
        self.assertEqual(r["3"]["success"], 1.0)                 # fallback covers it
        self.assertGreater(r["3"]["trips"]["A"], 0)
        self.assertLess(r["4"]["cost"], r["3"]["cost"] * 0.75)   # routing saves a quarter or more
        self.assertGreaterEqual(r["5"]["correct"], r["4"]["correct"])
        self.assertGreater(r["2"]["calls"], r["1"]["calls"])     # retries cost calls


if __name__ == "__main__":
    unittest.main()
