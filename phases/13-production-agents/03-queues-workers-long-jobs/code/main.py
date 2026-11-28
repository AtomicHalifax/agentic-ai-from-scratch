"""Queues, workers & long jobs: agent runs as jobs on a queue, picked up by workers that can die.

    python3 main.py

A SQLite job table is the queue. Workers *lease* a job for a few seconds and must heartbeat to keep it.
  - a worker that dies stops heartbeating; its lease expires and another worker takes the job
  - a worker that stalls and comes back late is *fenced*: its lease token is stale, so its result is refused
  - failures retry with exponential backoff and jitter; after max_attempts the job goes to the dead-letter queue
  - long jobs report progress through their heartbeats
Standard library only.
"""
from __future__ import annotations

import json
import random
import sqlite3
import tempfile
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, kind TEXT, payload TEXT, priority INTEGER DEFAULT 0,
  status TEXT DEFAULT 'queued',            -- queued | leased | done | dead
  attempts INTEGER DEFAULT 0, max_attempts INTEGER DEFAULT 3,
  available_at REAL DEFAULT 0, lease_until REAL, lease_token TEXT, worker TEXT,
  progress REAL DEFAULT 0, result TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS history (job_id INTEGER, ts REAL, worker TEXT, event TEXT);
"""


class Queue:
    def __init__(self, path: str, lease_seconds: float = 0.6, backoff: float = 0.2):
        self.path, self.lease_seconds, self.backoff = path, lease_seconds, backoff
        db = self.conn()
        db.executescript(SCHEMA)
        db.close()

    def conn(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)   # autocommit; explicit BEGIN below
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def _log(self, db, job_id, worker, event):
        db.execute("INSERT INTO history VALUES (?, ?, ?, ?)", (job_id, time.time(), worker, event))

    def enqueue(self, kind: str, payload: dict, priority: int = 0, max_attempts: int = 3) -> int:
        db = self.conn()
        try:
            return db.execute("INSERT INTO jobs (kind, payload, priority, max_attempts, available_at) VALUES (?, ?, ?, ?, ?)",
                              (kind, json.dumps(payload), priority, max_attempts, time.time())).lastrowid
        finally:
            db.close()

    def lease(self, db, worker: str) -> dict | None:
        """Atomically claim the next runnable job: queued and due, or leased with an expired lease."""
        now = time.time()
        db.execute("BEGIN IMMEDIATE")                       # one writer at a time: no two workers get the same job
        try:
            row = db.execute("""SELECT id, payload, attempts, status FROM jobs
                                WHERE (status = 'queued' AND available_at <= ?) OR (status = 'leased' AND lease_until < ?)
                                ORDER BY priority DESC, id LIMIT 1""", (now, now)).fetchone()
            if not row:
                db.execute("COMMIT")
                return None
            token = uuid.uuid4().hex[:8]
            db.execute("""UPDATE jobs SET status = 'leased', lease_token = ?, lease_until = ?, worker = ?,
                          attempts = attempts + 1 WHERE id = ?""", (token, now + self.lease_seconds, worker, row[0]))
            self._log(db, row[0], worker, "lease expired, taken over" if row[3] == "leased" else f"leased (attempt {row[2] + 1})")
            db.execute("COMMIT")
            return {"id": row[0], "payload": json.loads(row[1]), "attempt": row[2] + 1, "token": token}
        except Exception:
            db.execute("ROLLBACK")
            raise

    def heartbeat(self, db, job: dict, progress: float) -> bool:
        """Extend the lease. False means we lost it: someone else has the job now, so stop working on it."""
        cur = db.execute("UPDATE jobs SET lease_until = ?, progress = ? WHERE id = ? AND lease_token = ? AND status = 'leased'",
                         (time.time() + self.lease_seconds, progress, job["id"], job["token"]))
        return cur.rowcount == 1

    def complete(self, db, job: dict, worker: str, result: str) -> bool:
        cur = db.execute("UPDATE jobs SET status = 'done', result = ?, progress = 1 WHERE id = ? AND lease_token = ? AND status = 'leased'",
                         (result, job["id"], job["token"]))
        self._log(db, job["id"], worker, "completed" if cur.rowcount else "completion REFUSED (stale lease token)")
        return cur.rowcount == 1

    def fail(self, db, job: dict, worker: str, error: str, retryable: bool = True) -> str:
        row = db.execute("SELECT attempts, max_attempts FROM jobs WHERE id = ? AND lease_token = ?", (job["id"], job["token"])).fetchone()
        if not row:
            return "stale"
        if not retryable or row[0] >= row[1]:
            why = "permanent error" if not retryable else f"attempt {row[0]} of {row[1]}"
            db.execute("UPDATE jobs SET status = 'dead', error = ? WHERE id = ?", (error, job["id"]))
            self._log(db, job["id"], worker, f"failed: {error} ({why}) -> dead-letter queue")
            return "dead"
        delay = self.backoff * 2 ** (row[0] - 1) * random.uniform(0.5, 1.5)      # exponential backoff, with jitter
        db.execute("UPDATE jobs SET status = 'queued', error = ?, available_at = ?, lease_token = NULL WHERE id = ?",
                   (error, time.time() + delay, job["id"]))
        self._log(db, job["id"], worker, f"failed: {error} -> retry in {delay:.2f}s")
        return "retry"

    def _read(self, sql: str, args=()) -> list[tuple]:
        db = self.conn()
        try:
            return db.execute(sql, args).fetchall()
        finally:
            db.close()

    def stats(self) -> dict:
        return dict(self._read("SELECT status, COUNT(*) FROM jobs GROUP BY status"))

    def history(self, job_id: int) -> list[tuple]:
        return self._read("SELECT worker, event FROM history WHERE job_id = ? ORDER BY ts", (job_id,))

# ---------------------------------------------------------------- the work: an agent job in steps

class WorkerDied(Exception):
    pass


RETRYABLE = (TimeoutError, ConnectionError)      # worth another try; anything else is a bug or bad input


def agent_job(q: Queue, db, job: dict, worker: str) -> str:
    """Three agent steps. Behaviour comes from the payload so the demo can show each failure mode."""
    behaviour = job["payload"].get("behaviour", "ok")
    if behaviour == "poison":
        raise ValueError("ticket text is not valid UTF-8")
    if behaviour == "flaky" and job["attempt"] < 3:
        raise TimeoutError("model API timed out")
    for step in range(1, 4):
        time.sleep(0.15)                                          # a model call or a tool call
        if behaviour == "crash" and job["attempt"] == 1 and step == 2:
            raise WorkerDied()                                    # the process is gone: no fail(), no heartbeat
        if behaviour == "stall" and job["attempt"] == 1 and step == 2:
            # e.g. a GC pause or a hung network call, long enough that another worker takes the job over
            until = time.time() + 10
            while time.time() < until and db.execute("SELECT lease_token FROM jobs WHERE id = ?", (job["id"],)).fetchone()[0] == job["token"]:
                time.sleep(0.05)
            continue                                              # ...then carries on as if nothing happened
        if not q.heartbeat(db, job, step / 3):
            pass                                                  # a careful worker would stop here (see exercise 1)
    return f"summary of ticket {job['payload']['ticket']}"


def worker_loop(q: Queue, name: str, stop: threading.Event) -> None:
    db = q.conn()
    try:
        _work(q, db, name, stop)
    finally:
        db.close()


def _work(q: Queue, db, name: str, stop: threading.Event) -> None:
    while not stop.is_set():
        job = q.lease(db, name)
        if not job:
            time.sleep(0.05)
            continue
        try:
            result = agent_job(q, db, job, name)
            q.complete(db, job, name, result)
        except WorkerDied:
            return                                                # this worker thread is dead
        except Exception as e:  # noqa: BLE001
            q.fail(db, job, name, f"{type(e).__name__}: {e}", retryable=isinstance(e, RETRYABLE))


def demo() -> None:
    random.seed(7)
    with tempfile.TemporaryDirectory() as d:
        q = Queue(str(Path(d) / "jobs.db"))
        plan = [("ok", 0), ("ok", 0), ("flaky", 0), ("poison", 0), ("crash", 0), ("stall", 0), ("ok", 5)]
        ids = {q.enqueue("summarize", {"ticket": 100 + i, "behaviour": b}, priority=p): b for i, (b, p) in enumerate(plan)}
        stop = threading.Event()
        workers = [threading.Thread(target=worker_loop, args=(q, f"w{i}", stop)) for i in range(1, 4)]
        t0 = time.time()
        for w in workers:
            w.start()
        while time.time() - t0 < 15 and sum(q.stats().get(s, 0) for s in ("done", "dead")) < len(ids):
            time.sleep(0.05)
        stop.set()
        for w in workers:
            w.join()
        print(f"7 jobs, 3 workers, lease {q.lease_seconds}s, finished in {time.time() - t0:.1f}s\n")
        for job_id, behaviour in ids.items():
            print(f"job {job_id} ({behaviour}{', priority 5' if behaviour == 'ok' and job_id == max(ids) else ''})")
            for worker, event in q.history(job_id):
                print(f"    {worker}: {event}")
        print(f"\nfinal: {q.stats()}")
        order = [r[0] for r in q._read("SELECT job_id FROM history WHERE event LIKE 'leased (attempt 1)' ORDER BY ts")]
        print(f"first-attempt lease order: {order} (the priority-5 job jumps the line)")


if __name__ == "__main__":
    demo()
