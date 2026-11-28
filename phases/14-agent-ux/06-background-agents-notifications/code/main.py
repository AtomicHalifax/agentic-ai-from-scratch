"""Background agents & notifications: tell people about the work they need to know about, and nothing else.

    python3 main.py

Part 1, the policy. Background runs emit state changes: progress, needs_input, done, failed. A notification
policy decides, for each one, whether to notify now, put it in a digest, wait for morning, or stay quiet:
  needs_input  -> now (someone is blocked), even in quiet hours if the approval has a deadline today
  failed       -> now, outside quiet hours; at 08:00 otherwise
  done         -> a digest, sent when completions stop arriving for 15 minutes
  progress     -> never notified; visible in the app
Duplicates of the same run and state are dropped.

Part 2, delivery. Notifications to other systems go out as webhooks signed with HMAC-SHA256 over a timestamp
and the body. A real local receiver fails twice before accepting; the sender retries with backoff. The
receiver rejects a tampered body and a replayed delivery. Standard library only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------- part 1: the policy

QUIET = (22 * 60, 8 * 60)            # 22:00 to 08:00, in minutes of the day
DIGEST_GAP = 15                      # send the digest after 15 quiet minutes


def hhmm(m: int) -> str:
    return f"{m // 60 % 24:02d}:{m % 60:02d}"


def in_quiet(m: int) -> bool:
    t = m % (24 * 60)
    return t >= QUIET[0] or t < QUIET[1]


def next_morning(m: int) -> int:
    day = m // (24 * 60)
    morning = day * 24 * 60 + QUIET[1]
    return morning if m % (24 * 60) < QUIET[1] else morning + 24 * 60


@dataclass
class Policy:
    sent: list = field(default_factory=list)          # (minute, channel, text)
    digest: list = field(default_factory=list)
    last_done: int | None = None
    seen: set = field(default_factory=set)
    deferred: list = field(default_factory=list)      # (due minute, text)

    def on_event(self, m: int, run: str, state: str, text: str, deadline_today: bool = False) -> str:
        key = (run, state)
        if key in self.seen:
            return "dropped (duplicate)"
        self.seen.add(key)
        if state == "progress":
            return "in app only"
        if state == "needs_input":
            if in_quiet(m) and not deadline_today:
                self.deferred.append((next_morning(m), f"{run} needs your input: {text}"))
                return f"deferred to {hhmm(next_morning(m))} (quiet hours, no deadline)"
            self.sent.append((m, "push", f"{run} needs your input: {text}"))
            return "push now"
        if state == "failed":
            if in_quiet(m):
                self.deferred.append((next_morning(m), f"{run} failed: {text}"))
                return f"deferred to {hhmm(next_morning(m))}"
            self.sent.append((m, "push", f"{run} failed: {text}"))
            return "push now"
        if state == "done":
            self.digest.append(f"{run}: {text}")
            self.last_done = m
            return "added to digest"
        return "ignored"

    def tick(self, m: int) -> None:
        for due, text in [d for d in self.deferred if d[0] <= m]:
            self.sent.append((m, "push", text + " (held overnight)"))
            self.deferred.remove((due, text))
        if self.digest and self.last_done is not None and m - self.last_done >= DIGEST_GAP and not in_quiet(m):
            self.sent.append((m, "email digest", f"{len(self.digest)} tasks finished: " + "; ".join(self.digest)))
            self.digest = []

# ---------------------------------------------------------------- part 2: signed webhooks

SECRET = b"whsec_demo_shared_secret"
TOLERANCE_S = 300


def sign(body: bytes, ts: int, secret: bytes = SECRET) -> str:
    return "v1=" + hmac.new(secret, f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def verify(body: bytes, ts: str, sig: str, seen_ids: set, event_id: str, now: float | None = None) -> str | None:
    """Returns a rejection reason, or None if the delivery is authentic and new."""
    now = now or time.time()
    try:
        ts_i = int(ts)
    except (TypeError, ValueError):
        return "missing timestamp"
    if abs(now - ts_i) > TOLERANCE_S:
        return "timestamp outside tolerance (possible replay)"
    if not hmac.compare_digest(sign(body, ts_i), sig or ""):
        return "bad signature"
    if event_id in seen_ids:
        return "duplicate event id (already processed)"
    return None


class Receiver(BaseHTTPRequestHandler):
    fail_first = 2
    attempts = 0
    seen: set = set()
    log: list = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        Receiver.attempts += 1
        if Receiver.attempts <= Receiver.fail_first:
            self.send_response(503)
            self.end_headers()
            Receiver.log.append("503 (receiver temporarily down)")
            return
        event_id = self.headers.get("X-Event-Id", "")
        reason = verify(body, self.headers.get("X-Timestamp"), self.headers.get("X-Signature"), Receiver.seen, event_id)
        if reason and reason.startswith("duplicate"):
            self.send_response(200)                     # already done: acknowledge, so the sender stops retrying
            self.end_headers()
            Receiver.log.append("200 duplicate: acknowledged, not processed again")
            return
        if reason:
            self.send_response(400)
            self.end_headers()
            Receiver.log.append(f"400 rejected: {reason}")
            return
        Receiver.seen.add(event_id)
        self.send_response(204)
        self.end_headers()
        Receiver.log.append(f"204 accepted {event_id}: {json.loads(body)['text'][:50]}")

    def log_message(self, *a):
        pass


def deliver(url: str, event_id: str, payload: dict, ts: int | None = None, tamper: bool = False,
            max_attempts: int = 5) -> tuple[int, int]:
    body = json.dumps(payload).encode()
    ts = ts or int(time.time())
    sig = sign(body, ts)
    if tamper:
        body = body.replace(b"approved", b"rejected")         # changed in transit, after signing
    for attempt in range(1, max_attempts + 1):
        req = urllib.request.Request(url, data=body, method="POST", headers={
            "Content-Type": "application/json", "X-Event-Id": event_id, "X-Timestamp": str(ts), "X-Signature": sig})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, attempt
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return e.code, attempt                          # 4xx: retrying won't help
            time.sleep(0.05 * 2 ** (attempt - 1))               # backoff (short for the demo)
    return 0, max_attempts


def demo() -> None:
    print("PART 1: one day of background runs, through the notification policy\n")
    events = [(9 * 60 + 2, "R1", "progress", "indexed 40% of the repo"),
              (9 * 60 + 10, "R1", "done", "refactor PR #412 opened"),
              (9 * 60 + 14, "R2", "done", "weekly report drafted"),
              (9 * 60 + 14, "R2", "done", "weekly report drafted"),
              (9 * 60 + 20, "R3", "needs_input", "approve refund of 340 EUR for order 2290"),
              (11 * 60 + 5, "R4", "failed", "migration check failed: 3 tests red"),
              (23 * 60 + 40, "R5", "failed", "nightly dependency update failed"),
              (23 * 60 + 50, "R6", "needs_input", "approve vendor payment (deadline today)", True),
              (23 * 60 + 55, "R7", "needs_input", "review the draft blog post")]
    pol = Policy()
    pending = list(events)
    for m in range(9 * 60, 24 * 60 + 9 * 60):
        while pending and pending[0][0] == m:
            ev = pending.pop(0)
            m_, run, state, text = ev[:4]
            decision = pol.on_event(m_, run, state, text, *(ev[4:] or [False]))
            print(f"  {hhmm(m_)}  {run} {state:<11} -> {decision}")
        pol.tick(m)
    print("\n  what reached the person:")
    for m, ch, text in pol.sent:
        print(f"  {hhmm(m)}  [{ch}] {text}")
    print(f"\n  9 events -> {len(pol.sent)} notifications\n")

    print("PART 2: a signed webhook to another system\n")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/hooks/agent"
    payload = {"run": "R3", "state": "needs_input", "text": "refund of 340 EUR approved by Sam"}
    status, attempts = deliver(url, "evt_001", payload)
    print(f"  delivery: HTTP {status} after {attempts} attempts")
    print(f"  sent again (same event id): HTTP {deliver(url, 'evt_001', payload)[0]}")
    print(f"  tampered in transit:      HTTP {deliver(url, 'evt_002', payload, tamper=True)[0]}")
    print(f"  captured and replayed an hour later: HTTP {deliver(url, 'evt_003', payload, ts=int(time.time()) - 3600)[0]}")
    print("\n  receiver log:")
    for line in Receiver.log:
        print(f"    {line}")
    server.shutdown()


if __name__ == "__main__":
    demo()
