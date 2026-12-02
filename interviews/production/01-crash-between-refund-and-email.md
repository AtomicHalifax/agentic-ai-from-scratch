# The worker died between the refund and the email

> Your support agent refunds an order and then emails the customer. A container is evicted halfway through, the orchestrator restarts the job from the beginning, and the customer is refunded twice. Make agent runs survive crashes without repeating side effects.

**Level:** 3
**Type:** Design
**Time:** ~15 minutes
**Taught in:** 13-production-agents/02-durable-execution, 13-production-agents/03-queues-workers-long-jobs, 02-tool-use/07-idempotency-and-side-effects

## Short answer

Retrying a whole run is only safe if every step is safe to repeat, and "refund 40 EUR" isn't. Journal the run: record each model decision and each tool result under `(run_id, step)`. On restart, replay returns recorded answers instead of calling the model or the tool, then continues live where the journal ends. That covers completed steps. For the gap, where the step ran but the crash came before the journal write, pass an idempotency key like `run_id:step` to the external API so a repeat returns the first result. If an API doesn't accept keys, that step is at-least-once, and you should know which steps those are.

## Full answer

### What the journal records

| Step | Recorded | On replay |
|------|----------|-----------|
| Model call | The decision (tool + args, or the answer) | Returned from the journal, so the model can't choose differently this time |
| Tool call | The result | Returned from the journal; the tool isn't called |

Recording model decisions matters as much as tool results. A fresh model call after a restart can take a different path, and then the journal no longer matches the run.

### Covering the gap

| Protection | Covers |
|------------|--------|
| Journal | Every completed, recorded step |
| Idempotency key `run_id:step` passed to the API | A step that ran but wasn't recorded |
| Neither (API ignores keys) | At-least-once: may happen twice. Prefer APIs with keys for anything that matters |

### Determinism

On replay, step *n* must have the same name and inputs as when it was recorded. If the code changed between the crash and the restart, continuing would mix two programs, so raise a non-determinism error instead. Pin in-flight runs to the release they started on.

### Where the run lives

Put runs on a queue with leased workers. A heartbeat extends the lease; a dead worker's job comes back when the lease expires. A fencing token per lease stops a worker that froze, then woke up, from overwriting the real result. Retry transient errors with backoff and jitter; send permanent ones (400, bad input, bugs) straight to a dead-letter queue.

## Follow-ups

- **L3.** Your framework says it has "checkpoints". What do you check? *Expected:* Whether it records model calls or only tool results; if only tool results, a restart re-calls the model and may diverge.
- **L3.** Leases give at-least-once processing. Why isn't that a problem here? *Expected:* The fencing token makes only one result count, and the journal plus idempotency keys make side effects safe to repeat.
- **L4.** Build this or use Temporal, DBOS, Restate, Step Functions? *Expected:* The pattern is the same; managed engines give history, determinism checks and tooling. Build only for simple cases.

## Wrong answers

- "Retry the whole run; the agent will see the refund was done." It might not check, or the model may decide differently this time.
- "Catch the exception and skip the refund on retry." An eviction or SIGKILL doesn't raise anything; no `finally` runs.
- "Store only tool results." Then a restart calls the model again, which may choose a different tool, and replay breaks.
