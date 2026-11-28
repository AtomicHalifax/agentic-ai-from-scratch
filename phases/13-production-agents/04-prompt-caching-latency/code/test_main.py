import random
import unittest

from main import BLOCK, MIN_CACHEABLE, SimulatedProvider, render, tokens


class ProviderTests(unittest.TestCase):
    def test_short_prompts_are_never_cached(self):
        p = SimulatedProvider()
        text = "x" * (MIN_CACHEABLE * 4 - 8)
        p.call(text)
        self.assertEqual(p.call(text).cached_tokens, 0)

    def test_identical_prompt_is_cached_in_whole_blocks(self):
        p = SimulatedProvider()
        text = "a" * 4 * 1500
        first, second = p.call(text), p.call(text)
        self.assertEqual(first.cached_tokens, 0)
        self.assertEqual(second.cached_tokens, (1500 // BLOCK) * BLOCK)
        self.assertLess(second.cost, first.cost)
        self.assertLess(second.ttft_ms, first.ttft_ms)

    def test_a_change_at_the_start_kills_the_cache_a_change_at_the_end_does_not(self):
        p = SimulatedProvider()
        base = "s" * 4 * 2000
        p.call(base + "tail one")
        self.assertGreater(p.call(base + "tail two").cached_tokens, 1800)
        self.assertEqual(p.call("X" + base).cached_tokens, 0)

    def test_growing_history_extends_the_cached_prefix(self):
        p, rng = SimulatedProvider(), random.Random(0)
        hits = [p.call(render("stable prefix", s, rng)).cached_tokens for s in range(5)]
        self.assertEqual(hits[0], 0)
        self.assertTrue(all(b > a for a, b in zip(hits[1:], hits[2:])))

    def test_layouts(self):
        def hit_rate(layout):
            p, rng = SimulatedProvider(), random.Random(1)
            calls = [p.call(render(layout, s, rng)) for s in range(8)]
            return sum(c.cached_tokens for c in calls) / sum(c.prompt_tokens for c in calls)
        self.assertEqual(hit_rate("timestamp first"), 0)
        self.assertGreater(hit_rate("stable prefix"), 0.75)
        self.assertLess(hit_rate("unstable tool order"), hit_rate("stable prefix"))

    def test_tokens_estimate(self):
        self.assertEqual(tokens("abcd" * 10), 10)
        self.assertEqual(tokens(""), 1)


if __name__ == "__main__":
    unittest.main()
