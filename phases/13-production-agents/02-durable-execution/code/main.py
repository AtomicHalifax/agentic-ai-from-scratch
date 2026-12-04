"""Durable execution: an agent run that survives its process dying, without doing anything twice.

    python3 main.py

Every model call and tool call is a *step* recorded in a SQLite journal. If the process dies, a new
process replays the journal: completed steps return their recorded results instead of running again,
and the run continues from where it stopped. Side-effecting calls also carry an idempotency key, which
covers the gap between "the payment API charged" and "the journal recorded it".

The demo crashes real worker processes (os._exit, no cleanup) at chosen points and resumes them.
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Callable

# ---------------------------------------------------------------- the outside world (persists across processes)

class World:
    """Stand-ins for external systems. The payment API dedupes on an idempotency key; email doesn't."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS refunds (id INTEGER PRIMARY KEY, order_id TEXT, amount REAL, idem_key TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS emails (id INTEGER PRIMARY KEY, to_addr TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS model_calls (id INTEGER PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS notification_sends (reference TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS notifications (
                reference TEXT PRIMARY KEY, status TEXT NOT NULL, needs_review INTEGER NOT NULL
            );""")

    def refund(self, order_id: str, amount: float, idem_key: str | None = None) -> str:
        if idem_key:
            row = self.db.execute("SELECT id FROM refunds WHERE idem_key = ?", (idem_key,)).fetchone()
            if row:
                return f"refund #{row[0]} (already done for this key)"
        cur = self.db.execute("INSERT INTO refunds (order_id, amount, idem_key) VALUES (?, ?, ?)", (order_id, amount, idem_key))
        self.db.commit()
        return f"refund #{cur.lastrowid}: {amount:.2f} EUR to {order_id}"

    def email(self, to: str, body: str, idem_key: str | None = None) -> str:
        cur = self.db.execute("INSERT INTO emails (to_addr, body) VALUES (?, ?)", (to, body))
        self.db.commit()
        return f"email #{cur.lastrowid} sent to {to}"

    def counts(self) -> dict:
        q = lambda t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        return {"refunds": q("refunds"), "emails": q("emails"), "model_calls": q("model_calls")}

    def send_notification(self, reference: str, body: str) -> None:
        """Accept the notification, then simulate losing the response to a timeout."""
        self.db.execute("INSERT INTO notification_sends VALUES (?, ?)", (reference, body))
        self.db.commit()
        raise TimeoutError("No response from the notification provider")

    def notification_status(self, reference: str) -> str | None:
        """Look up acceptance using the client's reference."""
        row = self.db.execute(
            "SELECT 1 FROM notification_sends WHERE reference = ?", (reference,)
        ).fetchone()
        return "accepted" if row else None


def run_notification(
    world: World,
    reference: str,
    body: str,
    lookup: Callable[[str], str | None] | None,
) -> tuple[str, bool]:
    """Resume a notification by reference and return (status, needs_review)."""
    db = world.db
    with db:
        inserted = db.execute(
            "INSERT INTO notifications VALUES (?, 'uncertain', 0) ON CONFLICT (reference) DO NOTHING",
            (reference,),
        ).rowcount

    if inserted:
        try:
            world.send_notification(reference, body)
        except TimeoutError:
            return "uncertain", False
        provider_status = "accepted"
    else:
        status, needs_review = db.execute(
            "SELECT status, needs_review FROM notifications WHERE reference = ?", (reference,)
        ).fetchone()
        if status == "accepted":
            return status, bool(needs_review)
        try:
            provider_status = lookup(reference) if lookup else None
        except TimeoutError:
            provider_status = None

    with db:
        if provider_status == "accepted":
            db.execute(
                "UPDATE notifications SET status = 'accepted', needs_review = 0 WHERE reference = ?",
                (reference,),
            )
        else:
            db.execute(
                "UPDATE notifications SET needs_review = 1 WHERE reference = ? AND status = 'uncertain'",
                (reference,),
            )
        status, needs_review = db.execute(
            "SELECT status, needs_review FROM notifications WHERE reference = ?", (reference,)
        ).fetchone()
    return status, bool(needs_review)

# ---------------------------------------------------------------- the journal

class NonDeterminism(RuntimeError):
    """On replay, the code asked for a different step than the journal recorded at this position."""


class Journal:
    def __init__(self, db: sqlite3.Connection, run_id: str):
        self.db, self.run_id, self.seq = db, run_id, 0
        db.execute("""CREATE TABLE IF NOT EXISTS journal (run_id TEXT, seq INTEGER, name TEXT, input_hash TEXT,
                      output TEXT, PRIMARY KEY (run_id, seq))""")
        self.replayed = self.executed = 0

    def step(self, name: str, fn: Callable[[str], object], inputs: dict) -> object:
        """Run fn(idempotency_key) once per (run, position). On replay, return the recorded output."""
        self.seq += 1
        h = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:16]
        row = self.db.execute("SELECT name, input_hash, output FROM journal WHERE run_id = ? AND seq = ?",
                              (self.run_id, self.seq)).fetchone()
        if row:
            if (row[0], row[1]) != (name, h):
                raise NonDeterminism(f"step {self.seq}: journal has {row[0]}({row[1]}), code asked for {name}({h})")
            self.replayed += 1
            return json.loads(row[2])
        key = f"{self.run_id}:{self.seq}"                      # stable across retries of this exact step
        out = fn(key)
        crash_point(f"after:{name}")                           # the gap: done in the world, not yet journaled
        self.db.execute("INSERT INTO journal VALUES (?, ?, ?, ?, ?)", (self.run_id, self.seq, name, h, json.dumps(out)))
        self.db.commit()
        self.executed += 1
        crash_point(f"journaled:{name}")
        return out

# ---------------------------------------------------------------- crash injection (for the demo)

def crash_point(label: str) -> None:
    if os.environ.get("CRASH_AT") == label:
        print(f"    !! process killed at {label}", flush=True)
        os._exit(137)                                          # no cleanup, no finally: like SIGKILL / OOM

# ---------------------------------------------------------------- the agent

TASK = "Refund order 991 (40 EUR, damaged) and tell the customer."


def scripted_model(messages: list) -> dict:
    """Decides from what it has seen so far, like a real model would."""
    seen = " ".join(m["content"] for m in messages if m["role"] == "tool")
    if "status=delivered" not in seen:
        return {"tool": "lookup_order", "args": {"order_id": "991"}}
    if "refund #" not in seen:
        return {"tool": "refund", "args": {"order_id": "991", "amount": 40.0}}
    if "email #" not in seen:
        return {"tool": "email", "args": {"to": "ana@example.com", "body": "Your 40 EUR refund is on its way."}}
    return {"answer": "Refunded 40 EUR for order 991 and emailed the customer."}


def run(world: World, journal: Journal | None, model=scripted_model, use_keys: bool = True) -> str:
    tools = {"lookup_order": lambda order_id, key=None: f"order {order_id}: status=delivered, paid 40.00",
             "refund": lambda order_id, amount, key=None: world.refund(order_id, amount, key if use_keys else None),
             "email": lambda to, body, key=None: world.email(to, body, key)}

    def model_call(messages):
        world.db.execute("INSERT INTO model_calls DEFAULT VALUES")
        world.db.commit()
        return model(messages)

    messages = [{"role": "user", "content": TASK}]
    for _ in range(10):
        if journal:
            decision = journal.step("model", lambda key: model_call(messages), {"n": len(messages)})
        else:
            decision = model_call(messages)
        crash_point(f"decided:{decision.get('tool', 'answer')}")
        if "answer" in decision:
            return decision["answer"]
        fn = tools[decision["tool"]]
        if journal:
            out = journal.step(decision["tool"], lambda key: fn(**decision["args"], key=key), decision["args"])
        else:
            out = fn(**decision["args"])
            crash_point(f"after:{decision['tool']}")
        messages.append({"role": "tool", "content": out})
    return "gave up"

# ---------------------------------------------------------------- driving real processes

def worker(db_path: str, mode: str) -> None:
    db = sqlite3.connect(db_path)
    world = World(db)
    journal = Journal(db, "run-991") if mode == "durable" else None
    answer = run(world, journal, use_keys=(mode == "durable"))
    extra = f" (replayed {journal.replayed} steps, executed {journal.executed})" if journal else ""
    print(f"    finished: {answer}{extra}", flush=True)


def attempt(db_path: str, mode: str, crash: str | None) -> None:
    env = {**os.environ, "CRASH_AT": crash or ""}
    out = subprocess.run([sys.executable, __file__, "--worker", db_path, mode], env=env, capture_output=True, text=True)
    print(out.stdout.rstrip() or f"    (exit {out.returncode})")


def scenario(title: str, mode: str, crash: str | None) -> dict:
    print(f"\n{title}")
    with tempfile.TemporaryDirectory() as d:
        db_path = str(Path(d) / "agent.db")
        print(f"  attempt 1 ({'crash at ' + crash if crash else 'no crash'}):")
        attempt(db_path, mode, crash)
        if crash:
            print("  attempt 2 (the platform restarts the job):")
            attempt(db_path, mode, None)
        with closing(sqlite3.connect(db_path)) as db:
            counts = World(db).counts()
    print(f"  in the world: {counts}")
    return counts


def demo() -> None:
    scenario("NAIVE: crash right after the refund, then rerun from the start", "naive", "after:refund")
    scenario("DURABLE: crash after the refund was journaled", "durable", "journaled:refund")
    scenario("DURABLE: crash in the gap (refund done, journal not written yet)", "durable", "after:refund")
    scenario("DURABLE: crash in the gap after the email (email API has no idempotency keys)", "durable", "after:email")


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--worker":
        worker(sys.argv[2], sys.argv[3])
    else:
        demo()
