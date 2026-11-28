import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from main import Policy, Receiver, deliver, in_quiet, next_morning, sign, verify


class PolicyTests(unittest.TestCase):
    def test_states(self):
        p = Policy()
        self.assertEqual(p.on_event(600, "a", "progress", "x"), "in app only")
        self.assertEqual(p.on_event(600, "a", "needs_input", "x"), "push now")
        self.assertEqual(p.on_event(600, "a", "needs_input", "x"), "dropped (duplicate)")
        self.assertEqual(p.on_event(600, "b", "failed", "x"), "push now")
        self.assertEqual(len(p.sent), 2)

    def test_quiet_hours(self):
        p = Policy()
        self.assertTrue(in_quiet(23 * 60) and in_quiet(3 * 60) and not in_quiet(12 * 60))
        self.assertEqual(next_morning(23 * 60), 24 * 60 + 8 * 60)
        self.assertEqual(next_morning(3 * 60), 8 * 60)
        self.assertIn("deferred", p.on_event(23 * 60, "a", "failed", "x"))
        self.assertEqual(p.on_event(23 * 60, "b", "needs_input", "x", deadline_today=True), "push now")
        for m in range(23 * 60, 33 * 60):
            p.tick(m)
        self.assertEqual(p.sent[-1][0], 32 * 60)
        self.assertIn("held overnight", p.sent[-1][2])

    def test_digest_waits_for_quiet(self):
        p = Policy()
        p.on_event(600, "a", "done", "x")
        p.on_event(610, "b", "done", "y")
        for m in range(600, 624):
            p.tick(m)
        self.assertEqual(p.sent, [])
        p.tick(625)
        self.assertEqual(len(p.sent), 1)
        self.assertIn("2 tasks finished", p.sent[0][2])


class SignatureTests(unittest.TestCase):
    def test_verify(self):
        body, ts = b'{"a": 1}', int(time.time())
        sig = sign(body, ts)
        self.assertIsNone(verify(body, str(ts), sig, set(), "e1"))
        self.assertEqual(verify(body + b" ", str(ts), sig, set(), "e1"), "bad signature")
        self.assertIn("tolerance", verify(body, str(ts - 3600), sign(body, ts - 3600), set(), "e1"))
        self.assertIn("duplicate", verify(body, str(ts), sig, {"e1"}, "e1"))
        self.assertEqual(verify(body, None, sig, set(), "e1"), "missing timestamp")
        self.assertNotEqual(sign(body, ts, b"other"), sig)


class DeliveryTests(unittest.TestCase):
    def test_retries_then_dedupes(self):
        Receiver.attempts, Receiver.fail_first, Receiver.seen, Receiver.log = 0, 1, set(), []
        server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/h"
        try:
            self.assertEqual(deliver(url, "x1", {"text": "approved"}), (204, 2))
            self.assertEqual(deliver(url, "x1", {"text": "approved"})[0], 200)
            self.assertEqual(deliver(url, "x2", {"text": "approved"}, tamper=True), (400, 1))
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
