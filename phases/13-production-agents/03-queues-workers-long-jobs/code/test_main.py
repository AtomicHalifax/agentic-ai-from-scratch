import tempfile
import threading
import time
import unittest
from pathlib import Path

from main import Queue, worker_loop


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.q = Queue(str(Path(tempfile.mkdtemp()) / "q.db"), lease_seconds=0.3, backoff=0.05)
        self.db = self.q.conn()

    def tearDown(self):
        self.db.close()

    def test_priority_then_fifo_and_no_double_lease(self):
        a = self.q.enqueue("k", {"n": 1})
        b = self.q.enqueue("k", {"n": 2}, priority=9)
        first, second = self.q.lease(self.db, "w1"), self.q.lease(self.db, "w2")
        self.assertEqual((first["id"], second["id"]), (b, a))
        self.assertIsNone(self.q.lease(self.db, "w3"))

    def test_concurrent_leases_never_share_a_job(self):
        for i in range(30):
            self.q.enqueue("k", {"n": i})
        got, lock = [], threading.Lock()

        def grab():
            db = self.q.conn()
            while (job := self.q.lease(db, "w")):
                with lock:
                    got.append(job["id"])
            db.close()
        threads = [threading.Thread(target=grab) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(got), list(range(1, 31)))

    def test_expired_lease_is_taken_over_and_old_token_is_fenced(self):
        self.q.enqueue("k", {})
        old = self.q.lease(self.db, "w1")
        time.sleep(0.35)
        new = self.q.lease(self.db, "w2")
        self.assertEqual((new["id"], new["attempt"]), (old["id"], 2))
        self.assertFalse(self.q.heartbeat(self.db, old, 0.5))
        self.assertFalse(self.q.complete(self.db, old, "w1", "stale"))
        self.assertTrue(self.q.complete(self.db, new, "w2", "fresh"))
        self.assertEqual(self.db.execute("SELECT result FROM jobs").fetchone()[0], "fresh")

    def test_heartbeat_keeps_the_lease(self):
        self.q.enqueue("k", {})
        job = self.q.lease(self.db, "w1")
        for _ in range(4):
            time.sleep(0.15)
            self.assertTrue(self.q.heartbeat(self.db, job, 0.5))
        self.assertIsNone(self.q.lease(self.db, "w2"))

    def test_retry_backoff_then_dead_letter(self):
        self.q.enqueue("k", {}, max_attempts=2)
        job = self.q.lease(self.db, "w")
        self.assertEqual(self.q.fail(self.db, job, "w", "boom"), "retry")
        self.assertIsNone(self.q.lease(self.db, "w"))                 # not due yet: backoff
        time.sleep(0.1)
        job = self.q.lease(self.db, "w")
        self.assertEqual(self.q.fail(self.db, job, "w", "boom"), "dead")
        self.assertEqual(self.q.stats(), {"dead": 1})

    def test_permanent_errors_skip_retries(self):
        self.q.enqueue("k", {})
        job = self.q.lease(self.db, "w")
        self.assertEqual(self.q.fail(self.db, job, "w", "bad input", retryable=False), "dead")


class WorkerTests(unittest.TestCase):
    def test_every_failure_mode_ends_done_or_dead(self):
        q = Queue(str(Path(tempfile.mkdtemp()) / "q.db"), lease_seconds=0.4, backoff=0.05)
        kinds = ["ok", "flaky", "poison", "crash", "stall"]
        ids = {q.enqueue("s", {"ticket": i, "behaviour": b}): b for i, b in enumerate(kinds)}
        stop = threading.Event()
        threads = [threading.Thread(target=worker_loop, args=(q, f"w{i}", stop)) for i in range(3)]
        for t in threads:
            t.start()
        end = time.time() + 15
        while time.time() < end and sum(q.stats().get(s, 0) for s in ("done", "dead")) < 5:
            time.sleep(0.05)
        stop.set()
        for t in threads:
            t.join()
        self.assertEqual(q.stats(), {"done": 4, "dead": 1})
        events = {b: [e for _, e in q.history(i)] for i, b in ids.items()}
        self.assertIn("lease expired, taken over", events["crash"])
        self.assertIn("completion REFUSED (stale lease token)", events["stall"])
        self.assertEqual(sum("leased" in e for e in events["flaky"]), 3)
        self.assertEqual(len(events["poison"]), 2)


if __name__ == "__main__":
    unittest.main()
