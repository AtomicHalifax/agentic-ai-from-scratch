import contextlib
import io
import random
import unittest

import main
from main import Limits, Meter, cost, simulate_run


class CostTests(unittest.TestCase):
    def test_cost_per_million(self):
        self.assertAlmostEqual(cost("large", 1_000_000, 0), 3.0)
        self.assertAlmostEqual(cost("small", 0, 1_000_000), 1.25)

    def test_run_budget_bounds_a_looping_run(self):
        lim = Limits(run_tokens=20_000)
        rng = random.Random(0)
        outcomes = [simulate_run(rng, "v2", lim) for _ in range(50)]
        self.assertTrue(all(i + o <= 20_000 for i, o, _, _ in outcomes))
        self.assertIn("stopped: run budget", {x[3] for x in outcomes})


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.lim = Limits(user_daily=1.0, tenant_monthly={"t": 10.0}, tenant_spent_so_far={"t": 7.5})
        self.m = Meter(self.lim)

    def test_user_quota(self):
        self.assertIsNone(self.m.admit(0, "t", "u", "v1"))
        self.m.charge(0, "t", "u", "v1", 1.0, "succeeded")
        self.assertEqual(self.m.admit(1, "t", "u", "v1"), "user daily quota (u)")
        self.assertIsNone(self.m.admit(1, "t", "other", "v1"))

    def test_tenant_alert_then_stop(self):
        self.m.charge(0, "t", "a", "v1", 0.6, "succeeded")
        self.assertTrue(self.m.alerts[-1].endswith("passed 80% of its monthly budget"))
        self.m.charge(1, "t", "b", "v1", 2.0, "succeeded")
        self.assertIn("reached 100%", self.m.alerts[-1])
        self.assertEqual(self.m.admit(2, "t", "c", "v1"), "tenant budget (t)")
        self.assertEqual(len(self.m.alerts), 2)                       # each alert fires once

    def test_kill_switch_needs_enough_runs_and_a_high_share(self):
        m = Meter(Limits(tenant_monthly={"t": 1e9}, tenant_spent_so_far={"t": 0}))
        for i in range(9):
            m.charge(i, "t", f"u{i}", "v2", 0.01, "stopped: run budget")
        self.assertNotIn("v2", m.killed)                              # fewer than 10 runs: no verdict yet
        m.charge(9, "t", "u9", "v2", 0.01, "stopped: run budget")
        self.assertIn("v2", m.killed)
        self.assertEqual(m.admit(10, "t", "x", "v2"), "version kill switch")
        healthy = Meter(Limits(tenant_monthly={"t": 1e9}, tenant_spent_so_far={"t": 0}))
        for i in range(40):
            healthy.charge(i, "t", f"u{i}", "v1", 0.01, "stopped: run budget" if i % 5 == 4 else "succeeded")
        self.assertNotIn("v1", healthy.killed)                        # 20% stopped stays under 25%


class DemoTests(unittest.TestCase):
    def test_demo_trips_every_limit(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main.demo()
        out = buf.getvalue()
        for text in ("STOP  tenant initech", "KILL  version v2", "ALERT tenant acme", "user daily quota (acme-u0)"):
            self.assertIn(text, out)


if __name__ == "__main__":
    unittest.main()
