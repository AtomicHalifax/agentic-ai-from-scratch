# From Notebook to Service

> The agent loop doesn't change when it goes to production. Everything around it does: input you don't trust, traffic you don't control, runs that take too long, and a platform that restarts you whenever it likes.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** Phase 3 · The agent loop in 120 lines; Phase 0 · Calling an LLM over raw HTTP
**Time:** ~45 minutes

## Learning Objectives

- Put an agent behind an HTTP API with asynchronous runs: `POST` returns `202` and a run id; `GET` polls the status.
- Validate every request and return a `400` with a reason. Bound the work with a worker pool and a queue, and shed load with `503` + `Retry-After`.
- Give every run a deadline, make retries safe with an `Idempotency-Key`, and write structured logs with a request id.
- Add health and readiness endpoints, and shut down gracefully: stop accepting, finish what's running.

## The Problem

The notebook version works: `answer = run_agent("What is our refund window?")`. Then you wrap it in a web framework, one route, `return run_agent(request.json["task"])`, and deploy it.

Here's what goes wrong next:
- **Long runs hit a timeout.** An agent run takes 40 seconds, and the load balancer times out at 30. The client retries, and now two runs are doing the same work.
- **A missing field crashes the request.** Someone posts `{"prompt": ...}` instead of `{"task": ...}`, and the traceback goes back as a 500.
- **A burst starts too many runs.** Fifty requests arrive at once, each run calls a model, and you hit the provider's rate limit with fifty runs in flight.
- **Deploys cut runs off.** The platform deploys a new version and sends your process `SIGTERM`, killing a run halfway through a refund.

None of this is about the agent. It's about the service around it.

## The Concept

### Synchronous vs asynchronous runs

| | `POST` returns the answer | `POST` returns `202` + run id |
|-|---------------------------|-------------------------------|
| Long runs | Hit proxy and client timeouts | Fine: the client polls (or streams, Phase 14) |
| Client retries | Start duplicate runs | `Idempotency-Key` returns the same run |
| Overload | Requests pile up in threads | Bounded queue; extra requests get `503` + `Retry-After` |
| Status | Gone if the connection drops | `GET /v1/runs/{id}` any time |

### The checklist

| Concern | Here | Status code |
|---------|------|-------------|
| Malformed or invalid input | Check JSON, types, ranges and unknown fields | 400 |
| Oversized body | `Content-Length` cap | 413 |
| Overload | Worker pool + bounded queue (a semaphore) | 503 + `Retry-After` |
| Duplicate submissions | `Idempotency-Key` → existing run | 200 with `idempotent_replay` |
| Runaway runs | A deadline per run, checked between steps | run ends `timeout` |
| One run crashes | Caught per run, so the slot is released | run ends `failed` |
| Tracing a request | `X-Request-Id`, structured JSON logs | — |
| Platform probes | `/healthz` (alive), `/readyz` (should get traffic) | 200 / 503 |
| Deploys | Stop accepting, drain in-flight runs, then exit | 503 while draining |

**Liveness vs readiness.** `/healthz` says "don't restart me". `/readyz` says "send me traffic". While draining, the service is alive but not ready, so the load balancer stops routing to it before it exits.

## Build It

```bash
cd code
python3 main.py
```

### Step 1: keep the agent a plain function

`run_agent(task, llm, tools, max_steps, deadline)` knows nothing about HTTP. The service calls it from a worker thread. That keeps the agent testable on its own, and lets you swap in a queue (Lesson 3) or durable execution (Lesson 2) later.

### Step 2: validate, then admit

```python
if not isinstance(task, str) or not task.strip():
    return 400, {"error": "`task` must be a non-empty string"}, {}
...
if not self.slots.acquire(blocking=False):          # workers + queue slots
    return 503, {"error": "busy: ..."}, {"Retry-After": "2"}
accepted = {"id": run.id, "status": "queued"}       # snapshot before the worker can change it
self.pool.submit(self._execute, run)
return 202, accepted, {"Location": f"/v1/runs/{run.id}"}
```

The semaphore counts running *and* waiting runs. When it's full, the service says no immediately, which a client can retry, instead of queueing work it will never get to.

The `accepted` snapshot fixed a real bug. The first version returned `run.status` after submitting, and the fast run had already finished, so the `202` said `"succeeded"`.

### Step 3: deadlines and failures

The worker wraps every run in `try/finally`, so a crash marks that run `failed` and always releases its slot. The deadline is checked between steps.

### Step 4: shutdown

```python
def shutdown(self):
    self.accepting = False                  # new POSTs get 503, /readyz says draining
    self.pool.shutdown(wait=True)           # in-flight runs finish
```

### Output

```text
bad requests get a 400 and a reason
  POST invalid JSON                  400  {"error": "invalid JSON: Expecting property name enclosed in double quotes"}
  POST missing task                  400  {"error": "`task` must be a non-empty string"}
  POST max_steps=500                 400  {"error": "`max_steps` must be an integer from 1 to 20"}
  POST unknown field                 400  {"error": "unknown field(s): temperature"}

async run: 202, then poll
  POST /v1/runs                      202  {"id": "run_f83775637d", "status": "queued"}  Location: /v1/runs/run_f83775637d
  GET  /v1/runs/run_f83775637d   succeeded  steps=2  answer="Answer for 'What is our refund window?': found 26 chars of context"
  POST again, same Idempotency-Key   200  {"id": "run_f83775637d", "status": "succeeded", "idempotent_replay": true}

overload: 2 workers + 2 queue slots, 6 slow requests at once
  status codes: [202, 202, 202, 202, 503, 503]  (503s carry Retry-After: ['2', '2'])
  accepted runs ended as: ['timeout', 'timeout', 'timeout', 'timeout']  (each slow tool call takes 1.5s; the deadline is 1.0s)

graceful shutdown
  in-flight run finished before shutdown returned: timeout after 1.51s
  POST after shutdown                503  {"error": "shutting down"}
  GET /readyz after shutdown         503  {"status": "draining"}
```

Look at "timeout after 1.51s" with a 1.0s deadline. The deadline is checked *between* steps, so it can't interrupt a tool call that's already blocking. A deadline bounds the number of steps. Each tool still needs its own timeout (the sandbox in Phase 12 had one), and the model call needs an HTTP timeout.

### Run the tests

```bash
python3 -m unittest -v
```

## Use It

| Concern | Here | Typical production stack |
|---------|------|--------------------------|
| HTTP server | `http.server.ThreadingHTTPServer` | FastAPI/Starlette on uvicorn, or a Node server |
| Worker pool | `ThreadPoolExecutor` + semaphore | A queue and separate workers (Lesson 3) |
| Run state | A dict in memory | Postgres or Redis, so it survives restarts (Lesson 2) |
| Probes | `/healthz`, `/readyz` | Kubernetes liveness and readiness probes |
| Idempotency | In-memory key map | A unique constraint on the key in the database, with expiry |
| Status updates | Polling | Server-sent events or websockets (Phase 14) |

Everything in memory here disappears on restart. That's the problem Lesson 2 fixes.

## Ship It

`outputs/skill-agent-service-review.md` is a skill for reviewing an agent's HTTP service against this lesson's checklist: validation, admission control, deadlines, idempotency, probes, logs and shutdown.

## Exercises

1. **Easy.** Add `DELETE /v1/runs/{id}` to cancel a run. Where does the agent loop check for cancellation, and what happens to a tool call already in progress?
2. **Medium.** Add per-caller quotas: an `X-Api-Key` header, at most 2 concurrent runs per key, `429` beyond that.
3. **Medium.** Give each tool call a hard timeout by running tools in a separate thread with `future.result(timeout=...)`. What happens to the thread after the timeout?
4. **Hard.** Run two copies of the service behind a tiny round-robin proxy. Which features break (idempotency, `GET` by id)? What would you need to share between them?

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Asynchronous run | "Background job" | The request returns a run id at once; the work continues and is polled or streamed |
| Admission control | "Rate limiting" | Deciding at the door whether to accept work, based on capacity |
| Load shedding | "503s" | Refusing work you can't do soon, with a hint about when to retry |
| Idempotency key | "Dedup key" | A client-chosen key that makes a retried request return the original result |
| Readiness | "Health check" | Whether an instance should receive traffic now, distinct from whether it's alive |
| Graceful shutdown | "Draining" | Stop accepting, finish in-flight work, then exit |

## Further Reading

- [Stripe, Idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [Kubernetes, Liveness, readiness and startup probes](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)
- [MDN, 202 Accepted](https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/202)
- [The Twelve-Factor App, Disposability](https://12factor.net/disposability)
