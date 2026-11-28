import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import main
from main import Journal, NonDeterminism, World, run, scenario


def mem():
    return sqlite3.connect(":memory:")


class JournalTests(unittest.TestCase):
    def test_step_runs_once_then_replays(self):
        db = mem()
        calls = []
        j = Journal(db, "r1")
        self.assertEqual(j.step("t", lambda key: calls.append(key) or {"v": 1}, {"a": 1}), {"v": 1})
        j2 = Journal(db, "r1")                                   # a new process, same journal
        self.assertEqual(j2.step("t", lambda key: calls.append(key) or {"v": 2}, {"a": 1}), {"v": 1})
        self.assertEqual(calls, ["r1:1"])
        self.assertEqual((j2.replayed, j2.executed), (1, 0))

    def test_keys_are_stable_per_position(self):
        j = Journal(mem(), "run-x")
        keys = [j.step("a", lambda k: k, {}), j.step("b", lambda k: k, {})]
        self.assertEqual(keys, ["run-x:1", "run-x:2"])

    def test_nondeterminism_is_detected(self):
        db = mem()
        Journal(db, "r").step("refund", lambda k: 1, {"amount": 40})
        with self.assertRaises(NonDeterminism):
            Journal(db, "r").step("refund", lambda k: 1, {"amount": 400})
        with self.assertRaises(NonDeterminism):
            Journal(db, "r").step("email", lambda k: 1, {"amount": 40})

    def test_runs_are_separate(self):
        db = mem()
        Journal(db, "a").step("t", lambda k: "A", {})
        self.assertEqual(Journal(db, "b").step("t", lambda k: "B", {}), "B")


class WorldTests(unittest.TestCase):
    def test_refund_dedupes_on_key_email_does_not(self):
        w = World(mem())
        w.refund("1", 5, "k")
        self.assertIn("already done", w.refund("1", 5, "k"))
        w.email("a", "b", "k")
        w.email("a", "b", "k")
        self.assertEqual(w.counts()["refunds"], 1)
        self.assertEqual(w.counts()["emails"], 2)


class RunTests(unittest.TestCase):
    def test_durable_run_in_process_replays_everything_the_second_time(self):
        db = mem()
        w = World(db)
        run(w, Journal(db, "r"))
        j = Journal(db, "r")
        self.assertEqual(run(w, j), "Refunded 40 EUR for order 991 and emailed the customer.")
        self.assertEqual(j.executed, 0)
        self.assertEqual(w.counts(), {"refunds": 1, "emails": 1, "model_calls": 4})

    def test_crashes_in_real_processes(self):
        os.environ.pop("CRASH_AT", None)
        with open(os.devnull, "w") as null:
            import contextlib
            with contextlib.redirect_stdout(null):
                naive = scenario("naive", "naive", "after:refund")
                journaled = scenario("d1", "durable", "journaled:refund")
                gap = scenario("d2", "durable", "after:refund")
                email_gap = scenario("d3", "durable", "after:email")
        self.assertEqual(naive["refunds"], 2)
        self.assertEqual((journaled["refunds"], journaled["emails"], journaled["model_calls"]), (1, 1, 4))
        self.assertEqual((gap["refunds"], gap["emails"]), (1, 1))
        self.assertEqual((email_gap["refunds"], email_gap["emails"]), (1, 2))   # no key = at-least-once


if __name__ == "__main__":
    unittest.main()
