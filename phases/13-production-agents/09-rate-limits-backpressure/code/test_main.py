import unittest

from main import TICK, Bucket, Provider, simulate, workload


class BucketTests(unittest.TestCase):
    def test_refill_and_wait(self):
        b = Bucket(60)
        b.take(60)
        self.assertFalse(b.can(1))
        self.assertAlmostEqual(b.wait_for(1), 1.0)
        b.refill(1.0)
        self.assertTrue(b.can(1))
        b.refill(1000)
        self.assertEqual(b.level, 60)                         # never above capacity


class ProviderTests(unittest.TestCase):
    def test_429_with_retry_after_on_either_limit(self):
        p = Provider(rpm=2, tpm=1000)
        self.assertIsNone(p.call(400))
        self.assertIsNone(p.call(400))
        self.assertGreater(p.call(10), 0)                     # requests exhausted
        p2 = Provider(rpm=100, tpm=1000)
        p2.call(900)
        self.assertGreater(p2.call(500), 0)                   # tokens exhausted
        self.assertEqual(p2.rejected, 1)


class StrategyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {s: simulate(s) for s in ("naive", "backoff", "token bucket", "adaptive")}

    def test_everyone_finishes_at_the_providers_pace(self):
        for res in self.r.values():
            self.assertEqual(res.done, 300)
        ends = [res.finished_at for res in self.r.values()]
        self.assertLess(max(ends) - min(ends), 5)

    def test_waste(self):
        self.assertEqual(self.r["token bucket"].r429, 0)
        self.assertEqual(self.r["token bucket"].calls, 300)
        self.assertLess(self.r["adaptive"].r429, 100)
        self.assertGreater(self.r["naive"].r429, 100 * self.r["adaptive"].r429)
        self.assertLess(self.r["backoff"].calls, self.r["naive"].calls)

    def test_bounded_queue_sheds_and_cuts_waiting(self):
        unbounded, bounded = simulate("token bucket"), simulate("token bucket", max_queue=20)
        self.assertEqual(bounded.done + bounded.shed, 300)
        self.assertGreater(bounded.shed, 0)
        self.assertLess(max(bounded.waits), max(unbounded.waits) / 3)

    def test_workload_is_seeded(self):
        self.assertEqual([r.tokens for r in workload()], [r.tokens for r in workload()])
        self.assertEqual(TICK, 0.1)


if __name__ == "__main__":
    unittest.main()
