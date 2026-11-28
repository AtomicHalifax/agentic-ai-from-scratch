import unittest

from main import FRAME_MS, REPLY, Latency, barge_in, end_of_turn, first_audio, frames


class EndOfTurnTests(unittest.TestCase):
    def setUp(self):
        self.energy = frames([("silence", 300), ("speech", 1000), ("silence", 400), ("speech", 600), ("silence", 1500)])
        self.end = 300 + 1000 + 400 + 600

    def test_short_threshold_cuts_off_at_the_pause(self):
        t = end_of_turn(self.energy, 300)
        self.assertLess(t, self.end)

    def test_longer_threshold_waits_exactly_that_long(self):
        self.assertEqual(end_of_turn(self.energy, 600), self.end + 600)

    def test_no_speech_no_turn(self):
        self.assertIsNone(end_of_turn(frames([("silence", 2000)]), 300))

    def test_frames(self):
        f = frames([("speech", 100), ("silence", 100)])
        self.assertEqual(len(f), 200 // FRAME_MS)
        self.assertTrue(all(x > 0.3 for x in f[:5]) and all(x < 0.3 for x in f[5:]))


class LatencyTests(unittest.TestCase):
    def test_sentence_streaming_is_faster(self):
        lat = Latency()
        self.assertLess(first_audio(lat, "sentence by sentence"), first_audio(lat, "whole reply"))
        slow = Latency(llm_ttft_ms=2000)
        self.assertEqual(first_audio(slow, "whole reply") - first_audio(lat, "whole reply"), 1600)


class BargeInTests(unittest.TestCase):
    def test_echo_and_coughs_dont_interrupt(self):
        words = " ".join(REPLY).split()
        self.assertIsNone(barge_in(words, Latency(), frames([("silence", 3000)], echo=0.15))[0])
        self.assertIsNone(barge_in(words, Latency(), frames([("silence", 500), ("speech", 120), ("silence", 500)]))[0])

    def test_real_speech_stops_the_agent_and_truncates_history(self):
        words = " ".join(REPLY).split()
        stop, heard = barge_in(words, Latency(words_per_s=2.5), frames([("silence", 1000), ("speech", 800)]))
        self.assertEqual(stop, 1200)
        self.assertEqual(heard, " ".join(words[:3]))
        self.assertLess(len(heard), len(" ".join(words)))


if __name__ == "__main__":
    unittest.main()
