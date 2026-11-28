---
name: agent-event-stream
description: >
  Design the event stream between an agent backend and its UI: event types and payloads, ids and
  resume with Last-Event-ID, keep-alives, the transport (SSE or WebSocket), and what the UI renders
  for each event. Use when building a UI for an agent, or when users stare at spinners or lose
  progress on reconnect.
---

# Agent event stream

## Procedure

1. **List the events the user should notice:** run start, each step, each tool call start and finish (with a short preview), answer text, approvals needed, errors, completion. Leave out internal events the user can't act on.
2. **Define each payload.** Include ids, a timestamp, the step number, and only what the UI renders. Previews should be short, and secrets must be redacted.
3. **Store events in an append-only log per run,** with sequential ids, and stream from the log.
4. **Resume.** Honour `Last-Event-ID`, replay everything after it, and test a drop mid-run for duplicates and gaps.
5. **Transport.** Use SSE for server-to-client. Use WebSocket if the client must send during the run (approvals, cancel), or keep those on separate POST endpoints.
6. **Infrastructure.** Keep-alive comments every 15–30 s, disable proxy buffering, and set the `retry:` delay.
7. **Rendering.** Map every event type to a UI change: a step list, tool status with duration, answer text, and a clear final state.

## Rules

- The agent must never block on a slow or missing client.
- A dropped connection must never restart or cancel the run.
- Measure time to first progress, not just total time.
