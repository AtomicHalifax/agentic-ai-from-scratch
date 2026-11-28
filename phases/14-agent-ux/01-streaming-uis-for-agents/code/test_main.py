import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

import main
from main import RUNS, Handler, RunEvents, Screen, agent, read_events, sse


class EventTests(unittest.TestCase):
    def test_ids_are_sequential_and_close_on_completion(self):
        ev = RunEvents()
        ev.emit("run.started")
        ev.emit("text.delta", text="hi")
        self.assertFalse(ev.closed)
        ev.emit("run.completed", steps=1)
        self.assertEqual([e["id"] for e in ev.events], [1, 2, 3])
        self.assertTrue(ev.closed)
        self.assertEqual([e["id"] for e in ev.after(1, 0)[0]], [2, 3])

    def test_sse_framing(self):
        frame = sse({"id": 7, "type": "text.delta", "text": "a\\nb"}).decode()
        self.assertTrue(frame.startswith("id: 7\nevent: text.delta\ndata: "))
        self.assertTrue(frame.endswith("\n\n"))
        self.assertEqual(frame.count("\n"), 4)          # data stays on one line, even with newlines in text

    def test_reader_blocks_until_new_events(self):
        ev = RunEvents()
        threading.Timer(0.1, lambda: ev.emit("run.started")).start()
        t0 = time.time()
        events, _ = ev.after(0, timeout=2)
        self.assertEqual(len(events), 1)
        self.assertLess(time.time() - t0, 1)


class StreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def start(self, run_id):
        RUNS[run_id] = ev = RunEvents()
        threading.Thread(target=agent, args=(run_id, ev, 0.01), daemon=True).start()
        return ev

    def test_full_stream_in_order(self):
        ev = self.start("t1")
        got = list(read_events(f"{self.base}/v1/runs/t1/events"))
        self.assertEqual([e["id"] for e in got], list(range(1, len(ev.events) + 1)))
        self.assertEqual(got[-1]["type"], "run.completed")

    def test_resume_after_drop_has_no_gaps_or_duplicates(self):
        ev = self.start("t2")
        first = list(read_events(f"{self.base}/v1/runs/t2/events", stop_after=4))
        rest = list(read_events(f"{self.base}/v1/runs/t2/events", last_id=first[-1]["id"]))
        ids = [e["id"] for e in first + rest]
        self.assertEqual(ids, list(range(1, len(ev.events) + 1)))

    def test_reconnect_after_the_run_finished_replays_the_tail(self):
        ev = self.start("t3")
        list(read_events(f"{self.base}/v1/runs/t3/events"))
        tail = list(read_events(f"{self.base}/v1/runs/t3/events", last_id=len(ev.events) - 2))
        self.assertEqual([e["type"] for e in tail][-1], "run.completed")
        self.assertEqual(len(tail), 2)

    def test_screen_builds_the_answer(self):
        ev = self.start("t4")
        s = Screen()
        t0 = time.perf_counter()
        for e in read_events(f"{self.base}/v1/runs/t4/events"):
            s.apply(e, t0)
        self.assertTrue(s.answer.startswith("The refund for order 991"))
        self.assertTrue(any("✓ search_orders" in line for line in s.lines))


if __name__ == "__main__":
    unittest.main()
