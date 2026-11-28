"""From notebook to service: the same agent loop behind an HTTP API that survives real traffic.

    python3 main.py          # starts the service on a free port, drives it with real HTTP requests, shuts down

What changes between the notebook and the service:
  - requests are validated, and bad ones get a 400 with a reason, not a traceback
  - runs are asynchronous: POST returns 202 + a run id; GET polls the status
  - a bounded worker pool and a bounded queue: overload gets a 503 + Retry-After, not a pile-up
  - every run has a deadline; a stuck run ends as "timeout", not never
  - Idempotency-Key: a retried POST returns the same run instead of starting a second one
  - structured JSON logs with a request id; /healthz and /readyz for the platform
  - graceful shutdown: stop accepting, let in-flight runs finish
Standard library only.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

# ---------------------------------------------------------------- the agent (unchanged from the notebook)

def run_agent(task: str, llm: Callable, tools: dict, max_steps: int, deadline: float) -> dict:
    messages = [{"role": "user", "content": task}]
    for step in range(1, max_steps + 1):
        if time.monotonic() > deadline:
            return {"status": "timeout", "answer": None, "steps": step - 1}
        reply = llm(messages)
        messages.append(reply)
        if not reply.get("tool_calls"):
            return {"status": "succeeded", "answer": reply["content"], "steps": step}
        for c in reply["tool_calls"]:
            fn = tools.get(c["name"])
            out = fn(**c["args"]) if fn else f"error: unknown tool {c['name']}"
            messages.append({"role": "tool", "content": str(out)})
    return {"status": "failed", "answer": None, "steps": max_steps, "error": "max_steps"}


def scripted_llm(messages: list) -> dict:
    """Offline model: look something up once, then answer. Tasks containing 'slow' use the slow tool."""
    task = messages[0]["content"]
    if len(messages) == 1:
        tool = "slow_lookup" if "slow" in task else "lookup"
        return {"content": None, "tool_calls": [{"name": tool, "args": {"q": task}}]}
    return {"content": f"Answer for {task!r}: {messages[-1]['content']}"}


TOOLS = {"lookup": lambda q: f"found {len(q)} chars of context",
         "slow_lookup": lambda q: time.sleep(1.5) or "slow result"}

# ---------------------------------------------------------------- the service

@dataclass
class Run:
    id: str
    task: str
    max_steps: int
    status: str = "queued"
    answer: str | None = None
    steps: int = 0
    error: str | None = None
    created: float = field(default_factory=time.time)
    seconds: float | None = None


class AgentService:
    def __init__(self, llm=scripted_llm, tools=TOOLS, workers: int = 2, max_queue: int = 2, run_timeout: float = 5.0):
        self.llm, self.tools, self.run_timeout = llm, tools, run_timeout
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.slots = threading.BoundedSemaphore(workers + max_queue)   # running + waiting
        self.runs: dict[str, Run] = {}
        self.idempotency: dict[str, str] = {}
        self.lock = threading.Lock()
        self.accepting = True
        self.logs: list[dict] = []

    def log(self, **event) -> None:
        event = {"ts": round(time.time(), 3), **event}
        with self.lock:
            self.logs.append(event)

    # ---- API operations, independent of HTTP so they're easy to test
    def submit(self, body: dict, idem_key: str | None) -> tuple[int, dict, dict]:
        if not self.accepting:
            return 503, {"error": "shutting down"}, {"Retry-After": "5"}
        task = body.get("task")
        if not isinstance(task, str) or not task.strip():
            return 400, {"error": "`task` must be a non-empty string"}, {}
        if len(task) > 4000:
            return 400, {"error": "`task` is longer than 4000 characters"}, {}
        max_steps = body.get("max_steps", 8)
        if not isinstance(max_steps, int) or isinstance(max_steps, bool) or not 1 <= max_steps <= 20:
            return 400, {"error": "`max_steps` must be an integer from 1 to 20"}, {}
        extra = set(body) - {"task", "max_steps"}
        if extra:
            return 400, {"error": f"unknown field(s): {', '.join(sorted(extra))}"}, {}
        with self.lock:
            if idem_key and idem_key in self.idempotency:
                run = self.runs[self.idempotency[idem_key]]
                return 200, {"id": run.id, "status": run.status, "idempotent_replay": True}, {}
        if not self.slots.acquire(blocking=False):
            return 503, {"error": "busy: all workers and queue slots are taken"}, {"Retry-After": "2"}
        run = Run(id="run_" + uuid.uuid4().hex[:10], task=task, max_steps=max_steps)
        with self.lock:
            self.runs[run.id] = run
            if idem_key:
                self.idempotency[idem_key] = run.id
        accepted = {"id": run.id, "status": "queued"}        # a snapshot: the run may finish before we reply
        self.pool.submit(self._execute, run)
        return 202, accepted, {"Location": f"/v1/runs/{run.id}"}

    def _execute(self, run: Run) -> None:
        t0 = time.monotonic()
        run.status = "running"
        self.log(event="run.started", run=run.id)
        try:
            out = run_agent(run.task, self.llm, self.tools, run.max_steps, deadline=t0 + self.run_timeout)
            run.status, run.answer, run.steps, run.error = out["status"], out["answer"], out["steps"], out.get("error")
        except Exception as e:  # noqa: BLE001 - one bad run must not take the worker down
            run.status, run.error = "failed", f"{type(e).__name__}: {e}"
        finally:
            run.seconds = round(time.monotonic() - t0, 2)
            self.slots.release()
            self.log(event="run.finished", run=run.id, status=run.status, seconds=run.seconds)

    def get(self, run_id: str) -> tuple[int, dict]:
        run = self.runs.get(run_id)
        return (200, asdict(run)) if run else (404, {"error": f"no run {run_id}"})

    def ready(self) -> tuple[int, dict]:
        return (200, {"status": "ready"}) if self.accepting else (503, {"status": "draining"})

    def shutdown(self, timeout: float = 10) -> None:
        self.accepting = False                       # new POSTs get 503
        self.log(event="shutdown.draining", in_flight=sum(r.status in ("queued", "running") for r in self.runs.values()))
        self.pool.shutdown(wait=True, cancel_futures=False)
        self.log(event="shutdown.done")


def make_handler(svc: AgentService):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: dict, headers: dict | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Request-Id", self.rid)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
            svc.log(event="http", rid=self.rid, method=self.command, path=self.path, status=code)

        def do_GET(self) -> None:
            self.rid = self.headers.get("X-Request-Id") or uuid.uuid4().hex[:8]
            if self.path == "/healthz":
                return self._send(200, {"status": "ok"})
            if self.path == "/readyz":
                return self._send(*svc.ready())
            if self.path.startswith("/v1/runs/"):
                return self._send(*svc.get(self.path.rsplit("/", 1)[1]))
            self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            self.rid = self.headers.get("X-Request-Id") or uuid.uuid4().hex[:8]
            if self.path != "/v1/runs":
                return self._send(404, {"error": "not found"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > 64_000:
                return self._send(413, {"error": "body too large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError as e:
                return self._send(400, {"error": f"invalid JSON: {e.msg}"})
            if not isinstance(body, dict):
                return self._send(400, {"error": "body must be a JSON object"})
            self._send(*svc.submit(body, self.headers.get("Idempotency-Key")))

        def log_message(self, *args) -> None:       # our structured log replaces the default stderr line
            pass
    return Handler


def serve(svc: AgentService, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(svc))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

# ---------------------------------------------------------------- a client, for the demo

def http(method: str, url: str, body=None, headers: dict | None = None) -> tuple[int, dict, dict]:
    data = (body if isinstance(body, bytes) else json.dumps(body).encode()) if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e), dict(e.headers)


def wait(base: str, run_id: str, timeout: float = 10) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        _, run, _ = http("GET", f"{base}/v1/runs/{run_id}")
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.05)
    raise TimeoutError(run_id)


def demo() -> None:
    svc = AgentService(workers=2, max_queue=2, run_timeout=1.0)
    server = serve(svc)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    show = lambda label, r: print(f"  {label:<34} {r[0]}  {json.dumps(r[1])[:96]}")

    print("health and readiness")
    show("GET /healthz", http("GET", f"{base}/healthz"))
    show("GET /readyz", http("GET", f"{base}/readyz"))

    print("\nbad requests get a 400 and a reason")
    show("POST invalid JSON", http("POST", f"{base}/v1/runs", b"{task:"))
    show("POST missing task", http("POST", f"{base}/v1/runs", {"max_steps": 3}))
    show("POST max_steps=500", http("POST", f"{base}/v1/runs", {"task": "x", "max_steps": 500}))
    show("POST unknown field", http("POST", f"{base}/v1/runs", {"task": "x", "temperature": 2}))

    print("\nasync run: 202, then poll")
    code, body, headers = http("POST", f"{base}/v1/runs", {"task": "What is our refund window?"},
                               {"Idempotency-Key": "order-991"})
    print(f"  POST /v1/runs                      {code}  {json.dumps(body)}  Location: {headers.get('Location')}")
    done = wait(base, body["id"])
    print(f"  GET  {headers.get('Location')}   {done['status']}  steps={done['steps']}  answer={done['answer']!r}")
    show("POST again, same Idempotency-Key", http("POST", f"{base}/v1/runs", {"task": "What is our refund window?"},
                                                 {"Idempotency-Key": "order-991"}))

    print("\noverload: 2 workers + 2 queue slots, 6 slow requests at once")
    results = queue.Queue()
    threads = [threading.Thread(target=lambda i=i: results.put(http("POST", f"{base}/v1/runs", {"task": f"slow report {i}"})))
               for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    answers = [results.get() for _ in range(6)]
    codes = sorted(a[0] for a in answers)
    print(f"  status codes: {codes}  (503s carry Retry-After: {[a[2].get('Retry-After') for a in answers if a[0] == 503]})")
    accepted = [a[1]["id"] for a in answers if a[0] == 202]
    finals = [wait(base, rid) for rid in accepted]
    print(f"  accepted runs ended as: {sorted(r['status'] for r in finals)}  (each slow tool call takes 1.5s; the deadline is 1.0s)")

    print("\ngraceful shutdown")
    code, body, _ = http("POST", f"{base}/v1/runs", {"task": "one more slow one"})
    svc.shutdown()
    print(f"  in-flight run finished before shutdown returned: {svc.runs[body['id']].status} after {svc.runs[body['id']].seconds}s")
    show("POST after shutdown", http("POST", f"{base}/v1/runs", {"task": "late"}))
    show("GET /readyz after shutdown", http("GET", f"{base}/readyz"))
    server.shutdown()

    print("\nlast 4 structured log lines:")
    for e in svc.logs[-4:]:
        print("  " + json.dumps(e))


if __name__ == "__main__":
    demo()
