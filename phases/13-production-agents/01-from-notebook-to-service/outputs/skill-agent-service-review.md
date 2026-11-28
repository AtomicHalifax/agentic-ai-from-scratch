---
name: agent-service-review
description: >
  Review an AI agent's HTTP service before it takes real traffic: request validation, async runs,
  admission control and load shedding, deadlines, idempotency, logs, health and readiness probes,
  and graceful shutdown. Use when someone wraps an agent in an API, or sees timeouts, duplicate runs
  or pile-ups under load.
---

# Agent service review

## Procedure

1. Find the entry points: the routes that start runs and the routes that read them.
2. Go through the checklist. For each item, quote the code that handles it, or mark it missing.
3. Report the missing items in priority order: things that lose money or data first (duplicates, killed runs), then availability, then debuggability.

## Checklist

- [ ] **Validation.** Types, ranges, lengths and unknown fields are checked. Errors are a `400` with a reason, never a traceback.
- [ ] **Body size.** Capped (`413`).
- [ ] **Async runs.** Runs that can take longer than the shortest proxy timeout return `202` + an id, with polling or streaming for status.
- [ ] **Admission control.** Running and queued work are both bounded. Overload is a `503` (or `429` per caller) with `Retry-After`.
- [ ] **Idempotency.** Starting a run accepts an `Idempotency-Key`, and a retry returns the original run.
- [ ] **Deadlines.** A per-run deadline, a timeout on every model call, and one on every tool call.
- [ ] **Isolation.** One failing run can't crash a worker or leak a slot (`try/finally`).
- [ ] **Logs.** Structured, with a request id that's also returned in a response header. No prompts or secrets at info level.
- [ ] **Probes.** Liveness and readiness are separate. Readiness goes false while draining.
- [ ] **Shutdown.** On `SIGTERM`: stop accepting, finish or checkpoint in-flight runs within the platform's grace period, then exit.
- [ ] **State.** Where run state lives. If it's in memory, say that a restart loses it.

## Rules

- Never recommend raising a proxy timeout as the fix for long runs. Make the runs asynchronous.
- Treat any side-effecting tool reachable from a retried request as a duplicate-payment risk until idempotency is proven.
