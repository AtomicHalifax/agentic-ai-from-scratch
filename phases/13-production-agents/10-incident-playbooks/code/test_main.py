import random
import unittest

from main import DETECTORS, INJECTED, PLAYBOOKS, Switches, postmortem, run, runs_for_minute, stats


class DetectorTests(unittest.TestCase):
    def setUp(self):
        rng, sw = random.Random(0), Switches(release="r6")
        self.base = stats([r for m in range(15) for r in runs_for_minute(m, rng, sw)])

    def fire(self, minutes, **switches):
        rng = random.Random(1)
        sw = Switches(**{"release": "r6", **switches})
        window = [r for m in minutes for r in runs_for_minute(m, rng, sw)]
        cur = stats(window)
        return {name for name, check in DETECTORS if check(cur, self.base)}

    def test_quiet_period_fires_nothing(self):
        self.assertEqual(self.fire(range(40, 45)), set())

    def test_each_injection_fires_only_its_detector(self):
        self.assertEqual(self.fire(range(20, 25)), {"provider_errors"})
        self.assertEqual(self.fire(range(50, 55)), {"external_email"})
        self.assertEqual(self.fire(range(80, 85), release="r7"), {"runaway_steps"})
        self.assertEqual(self.fire(range(105, 110)), {"search_latency"})

    def test_mitigations_remove_the_signal(self):
        self.assertEqual(self.fire(range(20, 25), fallback_provider=True), set())
        self.assertEqual(self.fire(range(105, 110), search_cache=True), set())


class RunTests(unittest.TestCase):
    def test_full_run(self):
        incidents, info = run()
        by = {i.detector: i for i in incidents}
        self.assertEqual(set(by), set(INJECTED))
        for name, inc in by.items():
            self.assertLessEqual(inc.detected - INJECTED[name], 5)
            self.assertIsNotNone(inc.resolved)
        self.assertIn((80, "SEV2 runaway_steps: rolled back release r7 -> r6"), info["switch_log"])

    def test_postmortem(self):
        incidents, _ = run()
        text = postmortem(next(i for i in incidents if i.detector == "external_email"))
        self.assertIn("SEV1", text)
        self.assertIn("- [ ] Page security", text)
        self.assertIn("Time to detect:", text)

    def test_every_detector_has_a_playbook(self):
        for name, _ in DETECTORS:
            self.assertTrue({"severity", "title", "auto", "human"} <= set(PLAYBOOKS[name]))


if __name__ == "__main__":
    unittest.main()
