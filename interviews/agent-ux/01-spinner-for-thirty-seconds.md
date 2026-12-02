# Thirty seconds of spinner, then a wall of text

> Your agent's web UI shows a spinner until the run finishes, then the answer. Runs take 20–60 seconds, users think it's frozen, and when it finishes nobody can tell what it actually did. You already stream the final answer's tokens. What should the UI receive and show instead?

**Level:** 1
**Type:** Concept
**Time:** ~10 minutes
**Taught in:** 14-agent-ux/01-streaming-uis-for-agents, 14-agent-ux/02-showing-the-work-step-views

## Short answer

An agent run is several model calls and tool calls, and most of the waiting happens between tokens, while tools run. So stream run events, not just tokens: `run.started`, `step.started`, `tool.started`, `tool.finished`, `text.delta`, `run.completed` or `run.failed`. Append them to a per-run log with sequential ids and stream from the log over SSE. Then a dropped connection resumes with `Last-Event-ID`, a second tab gets the whole run so far, and the agent never waits on a slow client. Render the events as a step view: one plain-language line per action, read-only steps grouped, side effects and failures always shown on their own rows, raw details behind an expander.

## Full answer

### Events, not tokens

| Event | UI shows |
|-------|----------|
| `run.started` | Task, working indicator |
| `step.started` | New row |
| `tool.started` | "… searching orders" |
| `tool.finished` | "✓ search_orders 400 ms" |
| `text.delta` | Answer, growing |
| `run.completed` / `run.failed` | Done, or a clear error |

The UI depends only on event types, so you can change models or tools without changing it.

### SSE details that matter

`id:` on each event (enables `Last-Event-ID`), `event:` type, one-line JSON `data:`, a `retry:` hint, and a keep-alive comment every few seconds so idle proxies don't close the stream. Turn off proxy buffering for that route.

### Step view rules

| Rule | Why |
|------|-----|
| One sentence per tool ("Edited stock.py") | People read sentences, not JSON |
| Group consecutive successful read-only calls ("Read 3 files") | Reading is rarely the interesting part |
| Fold identical retries ("failed 2×, then succeeded") | Outcome first, flakiness still visible |
| Never group side effects | Each may need checking or undoing |
| Never group failures with successes | They're what someone debugging needs |
| Raw arguments and output behind "details" | Experts can verify |

Trace text is untrusted. A file containing `<img onerror=...>` runs script in your UI if rendered as HTML. Escape everything; never `innerHTML` trace text.

## Follow-ups

- **L2.** SSE or WebSockets? *Expected:* SSE for server-to-client streams with built-in reconnect; WebSockets when the client also sends a lot, such as approvals, though a separate POST works too.
- **L2.** Does streaming make the run faster? *Expected:* No. It changes the time until the user sees progress, not the total time.
- **L3.** The user closes the tab and returns later. What happens? *Expected:* The run kept going because it doesn't depend on the connection; the client replays the log from the start or from its last id.

## Wrong answers

- "Stream the final answer's tokens; that's streaming." Most of the wait is tool time before the answer starts.
- "Show the raw trace for transparency." Accurate and unreadable; users miss the one side effect that mattered.
- "Show just 'Done ✓'." Hides what changed, which is the first thing a user needs to check.
