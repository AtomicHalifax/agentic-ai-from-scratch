import unittest

from main import (Claim, answer_card, bin_of, calibrate, confidence_words, ece, fit_binning, reliability,
                  simulate_answers, verify)


class VerifyTests(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(verify("Damaged items can be returned within 30 days.", "policy#returns")[0], "supported")
        self.assertEqual(verify("Express shipping costs 9.90 EUR.", "policy#shipping")[0], "supported")
        self.assertEqual(verify("Express shipping costs 4.90 EUR.", "policy#shipping")[0], "contradicted")
        self.assertEqual(verify("Anything at all.", None), ("unsupported", "no citation"))
        self.assertIn("doesn't exist", verify("x", "policy#nope")[1])

    def test_numbers_from_another_sentence_dont_count(self):
        verdict, why = verify("Unused items can be returned within 30 days for a full refund.", "policy#returns")
        self.assertEqual(verdict, "contradicted")
        self.assertIn("14 days", why)

    def test_topic_drift_is_unsupported(self):
        self.assertEqual(verify("Express shipping is free for loyalty members.", "policy#shipping")[0], "unsupported")


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.data = simulate_answers()

    def test_agent_is_overconfident(self):
        for _, _, conf, acc in reliability(self.data):
            self.assertGreater(conf, acc)
        self.assertGreater(ece(self.data), 0.1)

    def test_binning_reduces_error_on_held_out_data(self):
        table = fit_binning(self.data[:500])
        calibrated = [(calibrate(c, table), ok) for c, ok in self.data[500:]]
        self.assertLess(ece(calibrated), ece(self.data[500:]) / 2)

    def test_bins_and_words(self):
        self.assertEqual(bin_of(0.6), 0)
        self.assertEqual(bin_of(0.99), 5)
        self.assertEqual([confidence_words(p) for p in (0.9, 0.75, 0.5)], ["very likely", "likely", "uncertain"])
        self.assertEqual(calibrate(0.7, {}), 0.7)


class CardTests(unittest.TestCase):
    def test_only_verified_claims_are_shown_and_low_confidence_abstains(self):
        table = {i: 0.9 for i in range(6)}
        card = answer_card("q", [Claim("Damaged items can be returned within 30 days.", "policy#returns"),
                                 Claim("Unused items can be returned within 30 days.", "policy#returns")], 0.95, table, ["a"])
        shown = card.split("Not shown")[0]
        self.assertIn("Damaged items", shown)
        self.assertNotIn("Unused items", shown)
        low = answer_card("q", [Claim("Damaged items can be returned within 30 days.", "policy#returns")], 0.7,
                          {i: 0.4 for i in range(6)}, ["a"])
        self.assertIn("not confident enough", low)
        none = answer_card("q", [Claim("x", None)], 0.99, table, ["a"])
        self.assertIn("not confident enough", none)


if __name__ == "__main__":
    unittest.main()
