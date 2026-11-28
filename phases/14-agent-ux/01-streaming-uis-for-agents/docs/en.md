# Streaming UIs for Agents

> An agent that works for thirty seconds in silence feels broken, even when it isn't. Stream what it's doing as typed events, and make the stream survive a dropped connection.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** Phase 0 · Streaming responses with SSE; Phase 3 · Streaming an agent's steps; 13.01 · From notebook to service
**Time:** ~45 minutes

## Learning Objectives

- Design an event protocol for agent runs (`run.started`, `step.started`, `tool.started`, `tool.finished`, `text.delta`, `run.completed`) that a UI can render without knowing the agent's internals.
- Serve it as server-sent events from an append-only event log, with ids, `retry`, and keep-alive comments.
- Resume after a dropped connection with `Last-Event-ID`: no duplicates, no gaps.
- Measure what streaming changes: time until the user sees progress, compared with total run time.

## The Problem

Phase 0 streamed tokens from one model call. An agent run is different: it's several model calls and tool calls, and most of the waiting happens *between* tokens, while a tool runs. Streaming only the final answer's tokens still leaves the user watching a spinner for most of the run.

And connections drop. A user on a train, a proxy that kills idle connections after 60 seconds, a laptop that sleeps. If the UI has to restart the run (or loses its place in it) every time, long runs become unusable.

## The Concept

### Events, not tokens

| Event | Carries | The UI shows |
|-------|---------|--------------|
| `run.started` | task | The task, a working indicator |
| `step.started` | step number | A new row in the step list |
| `tool.started` | tool, arguments | "… searching orders" |
| `tool.finished` | ok, duration, a short preview | "✓ search_orders 400 ms: ..." |
| `text.delta` | a few words | The answer, growing |
| `run.completed` / `run.failed` | steps / error | Done, or a clear error |

The UI depends only on these types. You can change the agent's model or tools without changing the UI, which is the same separation the hooks gave you in Phase 15.

### Why an event log

The server appends every event to a per-run log with sequential ids, and streams *from* the log. That gives you three things:
- **Resume.** A reconnecting client sends `Last-Event-ID: 6` and gets events 7 onwards.
- **Late joiners.** A second tab, or a page reload, gets the whole run so far.
- **Decoupling.** The agent never waits on a slow client. It appends and moves on.

### SSE details that matter

| Line | Purpose |
|------|---------|
| `id: 7` | Lets the browser's `EventSource` send `Last-Event-ID` automatically on reconnect |
| `event: tool.finished` | The event type the client listens for |
| `data: {...}` | JSON on one line |
| `retry: 1000` | How long the browser waits before reconnecting |
| `: keep-alive` | A comment every few seconds, so idle proxies don't close the connection |

## Build It

```bash
cd code
python3 main.py
```

### Step 1: the log

```python
class RunEvents:
    def emit(self, type_, **data):
        with self.cond:
            self.events.append({"id": len(self.events) + 1, "type": type_, ...})
            self.cond.notify_all()

    def after(self, last_id, timeout):          # block until there's something after last_id
```

### Step 2: the stream

```python
last = int(self.headers.get("Last-Event-ID") or 0)
while True:
    events, closed = run.after(last, timeout=2.0)
    if not events and not closed:
        self.wfile.write(b": keep-alive\n\n")
    for e in events:
        self.wfile.write(sse(e))
        last = e["id"]
    if closed and last >= len(run.events):
        return
```

If the client disconnects, the write raises, the handler returns, and the run carries on. The UI can come back later.

### Step 3: a client that drops once

The demo's client reads six events, closes the connection, and reconnects with `Last-Event-ID: 6`.

### Output

```text
what the user sees, with timestamps:

   0.01s  ▶ Why did order 991's refund fail?
   0.01s    … search_orders({"order_id": "991"})
   0.41s    ✓ search_orders 400 ms: order 991: refund REJECTED by bank, code 51 (insufficient fu
   0.41s    … lookup_code({"code": "51"})
   0.41s    (connection dropped after event 6; reconnecting with Last-Event-ID: 6)
   0.71s    ✓ lookup_code 300 ms: code 51: the merchant account had insufficient funds at the
   0.71s    first words of the answer on screen
   1.34s  ■ done in 3 steps

  events received: 40 of 40; duplicates: 0; gaps: []
  streamed: first tool shown at 0 ms, first answer words at 0.71 s; without streaming, nothing until 1.33 s
```

The run is short here. With real tools and models, a 30-second run streams its first tool call at once, while a non-streaming UI shows nothing for 30 seconds. The reconnect lost nothing: 40 of 40 events, in order.

### Run the tests

```bash
python3 -m unittest -v
```

The tests stream over real HTTP: a full run, a drop and resume, a reconnect after the run has finished, and the screen built from the events.

## Use It

| Concern | Here | Production |
|---------|------|------------|
| Transport | SSE over `http.server` | SSE (`EventSource` in browsers), or WebSockets when the client also sends (approvals, Lesson 3) |
| Event log | A list in memory | Redis Streams, Postgres, or the durable journal (Phase 13, Lesson 2) |
| Event types | Your own | Protocols like AG-UI define standard agent event types; vendor SDKs stream their own run events |
| Proxies | `X-Accel-Buffering: no`, keep-alive comments | Disable response buffering on the proxy or CDN for the stream route |

## Ship It

`outputs/skill-agent-event-stream.md` is a skill for designing an agent's event stream: the event types, the payload for each, resume semantics, and what the UI renders for each event.

## Exercises

1. **Easy.** Add a `tool.progress` event for long tools (for example "page 3 of 10") and render it as a progress bar.
2. **Medium.** Batch `text.delta` events: send one every 50 ms with all the words since the last, instead of one per word. Measure the event count and how smooth it looks.
3. **Medium.** Open the stream in a browser with `EventSource` (serve a small HTML page), kill the server's connection mid-run, and watch the browser reconnect with `Last-Event-ID` by itself.
4. **Hard.** Keep the event log in SQLite so a client can resume even after the *server* restarts, and combine it with the durable runs from Phase 13 so the run itself also resumes.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Server-sent events | "SSE" | A one-way stream of text events over a normal HTTP response |
| Event log | "Run events" | An append-only, ordered list of a run's events with ids |
| `Last-Event-ID` | "Resume" | The header a reconnecting client sends so the server can continue after that event |
| Keep-alive comment | "Heartbeat" | An SSE comment line sent so idle connections stay open |
| Time to first progress | "Perceived latency" | How long until the user sees the agent doing something |

## Further Reading

- [WHATWG HTML Standard, Server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
- [MDN, Using server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
- [AG-UI protocol](https://docs.ag-ui.com/)
- [OpenAI Agents SDK, Streaming](https://openai.github.io/openai-agents-python/streaming/)
