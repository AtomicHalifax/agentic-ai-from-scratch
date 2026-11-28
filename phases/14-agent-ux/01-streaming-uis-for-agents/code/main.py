"""Streaming UIs for agents: an event protocol over server-sent events, with resume after a dropped connection.

    python3 main.py

The agent emits typed events while it works: run.started, step.started, tool.started, tool.finished,
text.delta, run.completed (or run.failed). The server keeps every run's events in order with ids and
streams them as SSE. A client that loses its connection reconnects with Last-Event-ID and gets exactly
the events it missed, no duplicates, no gaps. Comment lines every few seconds keep idle proxies from
closing the stream. Standard library only.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------------------------------------------------------- the event log

class RunEvents:
    """Append-only events for one run. Readers block until there's something new."""

    def __init__(self):
        self.events: list[dict] = []
        self.cond = threading.Condition()
        self.closed = False

    def emit(self, type_: str, **data) -> None:
        with self.cond:
            self.events.append({"id": len(self.events) + 1, "type": type_, "t": round(time.time(), 3), **data})
            if type_ in ("run.completed", "run.failed"):
                self.closed = True
            self.cond.notify_all()

    def after(self, last_id: int, timeout: float) -> tuple[list[dict], bool]:
        with self.cond:
            if len(self.events) <= last_id and not self.closed:
                self.cond.wait(timeout)
            return self.events[last_id:], self.closed


RUNS: dict[str, RunEvents] = {}

# ---------------------------------------------------------------- the agent, emitting events

def agent(run_id: str, ev: RunEvents, pace: float = 0.05) -> None:
    ev.emit("run.started", task="Why did order 991's refund fail?")
    plan = [("search_orders", {"order_id": "991"}, "order 991: refund REJECTED by bank, code 51 (insufficient funds)", 0.4),
            ("lookup_code", {"code": "51"}, "code 51: the merchant account had insufficient funds at the time", 0.3)]
    for step, (tool, args, result, seconds) in enumerate(plan, 1):
        ev.emit("step.started", step=step)
        ev.emit("tool.started", step=step, tool=tool, args=args)
        time.sleep(seconds * pace / 0.05)
        ev.emit("tool.finished", step=step, tool=tool, ok=True, preview=result[:60], ms=int(seconds * 1000))
    ev.emit("step.started", step=len(plan) + 1)
    answer = ("The refund for order 991 was rejected by the bank with code 51: our merchant account didn't have "
              "enough funds when it ran. It will succeed if retried after today's settlement.")
    for word in answer.split(" "):
        ev.emit("text.delta", text=word + " ")
        time.sleep(pace / 3)
    ev.emit("run.completed", steps=len(plan) + 1)

# ---------------------------------------------------------------- SSE server

def sse(event: dict) -> bytes:
    return f"id: {event['id']}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if not self.path.startswith("/v1/runs/") or not self.path.endswith("/events"):
            self.send_error(404)
            return
        run = RUNS.get(self.path.split("/")[3])
        if run is None:
            self.send_error(404)
            return
        last = int(self.headers.get("Last-Event-ID") or 0)           # resume point after a reconnect
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")                  # ask nginx-style proxies not to buffer
        self.end_headers()
        try:
            self.wfile.write(b"retry: 1000\n\n")                    # how long browsers wait before reconnecting
            while True:
                events, closed = run.after(last, timeout=2.0)
                if not events and not closed:
                    self.wfile.write(b": keep-alive\n\n")            # a comment: ignored by clients, keeps proxies open
                for e in events:
                    self.wfile.write(sse(e))
                    last = e["id"]
                self.wfile.flush()
                if closed and last >= len(run.events):
                    return
        except (BrokenPipeError, ConnectionResetError):
            return                                                   # the client went away; the run continues

    def log_message(self, *a):
        pass

# ---------------------------------------------------------------- a client that renders, and drops the connection once

def read_events(url: str, last_id: int = 0, stop_after: int | None = None):
    req = urllib.request.Request(url, headers={"Last-Event-ID": str(last_id)} if last_id else {})
    resp = urllib.request.urlopen(req, timeout=10)
    got, buf = 0, {}
    try:
        for raw in resp:
            line = raw.decode().rstrip("\n")
            if line.startswith(":") or line.startswith("retry:"):
                continue
            if line == "":
                if "data" in buf:
                    yield json.loads(buf["data"])
                    got += 1
                    if stop_after and got >= stop_after:
                        return                                       # simulate the network dropping
                buf = {}
                continue
            key, _, value = line.partition(": ")
            buf[key] = value
    finally:
        resp.close()


class Screen:
    """What a UI would show: a step list with tool status, and the answer growing word by word."""

    def __init__(self):
        self.lines: list[str] = []
        self.answer = ""
        self.seen: list[int] = []

    def apply(self, e: dict, t0: float) -> None:
        self.seen.append(e["id"])
        stamp = f"{time.perf_counter() - t0:5.2f}s"
        if e["type"] == "run.started":
            self.lines.append(f"{stamp}  ▶ {e['task']}")
        elif e["type"] == "tool.started":
            self.lines.append(f"{stamp}    … {e['tool']}({json.dumps(e['args'])})")
        elif e["type"] == "tool.finished":
            self.lines.append(f"{stamp}    ✓ {e['tool']} {e['ms']} ms: {e['preview']}")
        elif e["type"] == "text.delta":
            if not self.answer:
                self.lines.append(f"{stamp}    first words of the answer on screen")
            self.answer += e["text"]
        elif e["type"] == "run.completed":
            self.lines.append(f"{stamp}  ■ done in {e['steps']} steps")


def demo() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/runs/run_1/events"
    RUNS["run_1"] = ev = RunEvents()
    t0 = time.perf_counter()
    threading.Thread(target=agent, args=("run_1", ev), daemon=True).start()

    screen = Screen()
    for e in read_events(url, stop_after=6):
        screen.apply(e, t0)
    dropped_at = screen.seen[-1]
    screen.lines.append(f"{time.perf_counter() - t0:5.2f}s    (connection dropped after event {dropped_at}; reconnecting with Last-Event-ID: {dropped_at})")
    for e in read_events(url, last_id=dropped_at):
        screen.apply(e, t0)
    print("what the user sees, with timestamps:\n")
    for line in screen.lines:
        print("  " + line)
    print(f"\n  answer: {screen.answer.strip()}")
    ids = screen.seen
    print(f"\n  events received: {len(ids)} of {len(ev.events)}; duplicates: {len(ids) - len(set(ids))}; "
          f"gaps: {sorted(set(range(1, len(ev.events) + 1)) - set(ids))}")
    first_tool = next(e for e in ev.events if e["type"] == "tool.started")["t"] - ev.events[0]["t"]
    first_word = next(e for e in ev.events if e["type"] == "text.delta")["t"] - ev.events[0]["t"]
    total = ev.events[-1]["t"] - ev.events[0]["t"]
    print(f"  streamed: first tool shown at {first_tool * 1000:.0f} ms, first answer words at {first_word:.2f} s; "
          f"without streaming, nothing until {total:.2f} s")
    server.shutdown()


if __name__ == "__main__":
    demo()
