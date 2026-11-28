---
name: agent-job-queue
description: >
  Design or review the job queue that runs long agent tasks: leasing, heartbeats, fencing,
  retry classification, backoff, dead-letter handling, priorities and progress. Use when moving
  agent runs off the request path, or when jobs run twice, get stuck, or retry forever.
---

# Agent job queue

## Decide

| Setting | Rule of thumb |
|---------|---------------|
| Lease length | Longer than one agent step (one model call + one tool call) at p99, much shorter than the whole run |
| Heartbeat | Every step, or every lease/3 seconds, whichever comes first |
| Retryable errors | Timeouts, connection errors, 429, 5xx |
| Permanent errors | Validation errors, 400/401/403, exceptions from your own code: dead-letter at once |
| Backoff | `base · 2^(attempt-1)`, with ±50% jitter, capped |
| Max attempts | 3–5 for model or API errors; count the cost of each attempt |

## Check

- [ ] Claiming a job is atomic (a single write transaction, or `SKIP LOCKED`).
- [ ] Every lease gets a new token, and completion and heartbeats require it.
- [ ] Workers stop when a heartbeat says the lease was lost.
- [ ] Side effects inside a job are idempotent or journaled, because leases mean at-least-once.
- [ ] The dead-letter queue is visible (dashboard or endpoint) with the error per job, and can be requeued.
- [ ] Priorities can't starve low-priority work forever (aging or fairness per tenant).
- [ ] Progress is reported through heartbeats, so users and the UI can see long jobs moving.

## Rules

- Never retry an error you can't explain as transient.
- A job that keeps dying at the same step is a bug, not bad luck. Look at the dead-letter queue before raising max attempts.
