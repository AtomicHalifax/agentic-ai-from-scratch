# Durable Execution

> A process can die between any two lines. Write the agent so that dying is boring: the next process picks up the journal and carries on, and nothing in the world happens twice.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** 13.01 · From notebook to service; Phase 3 · The agent loop in 120 lines
**Time:** ~55 minutes

## Learning Objectives

- Record every model call and tool call as a step in a journal, and replay completed steps instead of running them again.
- Explain the gap between "the side effect happened" and "the journal recorded it", and close it with idempotency keys derived from the step.
- Detect non-determinism: on replay, the code must ask for the same steps in the same order.
- Crash real worker processes at chosen points and show what each design does to refunds, emails and model calls.

## The Problem

An agent refunds an order and then emails the customer. Halfway through, the container is evicted, or the deploy from Lesson 1 runs past its grace period, or the machine runs out of memory. The orchestrator restarts the job from the beginning. The agent looks up the order, sees it still needs a refund (it doesn't check, or the model decides differently this time), and refunds again.

Long agent runs make this likely, not rare. They take minutes, they make many calls to slow external APIs, and they run on infrastructure that restarts things. Retrying the whole run is only safe if every step is safe to repeat, and "refund 40 EUR" isn't.

## The Concept

### The journal

| Step | Recorded | On replay |
|------|----------|-----------|
| Model call | The decision (tool + args, or answer) | Returned from the journal: no new model call, and the same decision as last time |
| Tool call | The result | Returned from the journal: the tool isn't called |

Recording the model's decisions matters as much as recording tool results. A fresh model call on restart can choose differently, and the journal would no longer match the code's path. Replay means returning recorded answers until the journal runs out, then continuing live.

### The gap

```text
fn(...)            <- the payment API has charged
   ... crash here ...
journal.write(...) <- never happens
```

After a restart the journal doesn't have the step, so it runs again. Two protections cover this:

| Protection | Covers |
|------------|--------|
| Journal | Every completed, recorded step |
| Idempotency key = `run_id:step_number`, passed to the external API | The gap: the API sees the same key again and returns the first result |

If the external API doesn't accept a key (the email API here), you get **at-least-once** delivery for that step. The demo shows exactly that, and it's why you should prefer APIs that accept idempotency keys for anything that matters.

### Determinism

On replay, the step at position *n* must have the same name and the same inputs as when it was recorded. If someone changes the code between the crash and the restart, the journal and the code disagree, and continuing would mix two programs. The journal raises `NonDeterminism` instead. Temporal and other workflow engines enforce the same rule.

## Build It

```bash
cd code
python3 main.py
```

### Step 1: `Journal.step`

```python
def step(self, name, fn, inputs):
    self.seq += 1
    row = db.execute("SELECT name, input_hash, output FROM journal WHERE run_id=? AND seq=?", ...)
    if row:
        if (row.name, row.input_hash) != (name, hash(inputs)):
            raise NonDeterminism(...)
        return json.loads(row.output)              # replay
    key = f"{self.run_id}:{self.seq}"              # same key on every retry of this step
    out = fn(key)
    db.execute("INSERT INTO journal ...", ...)     # then commit
    return out
```

### Step 2: wrap the loop's two kinds of call

```python
decision = journal.step("model", lambda key: model(messages), {"n": len(messages)})
...
out = journal.step(decision["tool"], lambda key: tool(**args, key=key), args)
```

The agent loop is the same loop. Only the calls are wrapped.

### Step 3: crash for real

`crash_point(label)` calls `os._exit(137)` when `CRASH_AT` matches: no exception, no `finally`, like a `SIGKILL`. Each attempt is a separate Python process, sharing one SQLite file that holds both the journal and the stand-ins for the payment and email systems.

### Output

```text
NAIVE: crash right after the refund, then rerun from the start
  attempt 1 (crash at after:refund):
    !! process killed at after:refund
  attempt 2 (the platform restarts the job):
    finished: Refunded 40 EUR for order 991 and emailed the customer.
  in the world: {'refunds': 2, 'emails': 1, 'model_calls': 6}

DURABLE: crash after the refund was journaled
  attempt 1 (crash at journaled:refund):
    !! process killed at journaled:refund
  attempt 2 (the platform restarts the job):
    finished: Refunded 40 EUR for order 991 and emailed the customer. (replayed 4 steps, executed 3)
  in the world: {'refunds': 1, 'emails': 1, 'model_calls': 4}

DURABLE: crash in the gap (refund done, journal not written yet)
  attempt 1 (crash at after:refund):
    !! process killed at after:refund
  attempt 2 (the platform restarts the job):
    finished: Refunded 40 EUR for order 991 and emailed the customer. (replayed 3 steps, executed 4)
  in the world: {'refunds': 1, 'emails': 1, 'model_calls': 4}

DURABLE: crash in the gap after the email (email API has no idempotency keys)
  attempt 1 (crash at after:email):
    !! process killed at after:email
  attempt 2 (the platform restarts the job):
    finished: Refunded 40 EUR for order 991 and emailed the customer. (replayed 5 steps, executed 2)
  in the world: {'refunds': 1, 'emails': 2, 'model_calls': 4}
```

Reading it:

- **Naive.** Two refunds, and 6 model calls for a 4-call task.
- **Durable, after the journal write.** One refund, one email, 4 model calls in total across both processes. The restart didn't call the model again for steps it had already done.
- **Durable, crash in the gap.** The refund step ran again, but with the same key (`run-991:4`), so the payment API returned the first refund. Still one refund.
- **Durable, gap after the email.** Two emails. The email API ignores keys, so the journal can't help in the gap. That's at-least-once delivery, made visible.

The first version of the naive scenario showed no crash at all: the crash point was only called inside the journal. The demo now calls it in both paths.

### Run the tests

```bash
python3 -m unittest -v
```

`test_crashes_in_real_processes` runs all four scenarios as real subprocesses.

## Use It

| Concern | Here | Production |
|---------|------|------------|
| Journal | SQLite table, `(run_id, seq)` | Temporal event history, DBOS, Restate, AWS Step Functions, Inngest |
| Determinism check | Name + input hash per position | Temporal's non-determinism errors on replay |
| Side effects | Idempotency key `run:seq` | Stripe-style `Idempotency-Key`, outbox pattern |
| Agent frameworks | Wrap model and tool calls | LangGraph checkpointers, OpenAI Agents SDK with Temporal, Pydantic AI durable execution |

Check how your framework records model calls before relying on it. If it records only tool results, a restart re-calls the model and may take a different path.

## Ship It

`outputs/skill-durable-agent-review.md` is a skill for reviewing an agent for crash safety. For every side-effecting tool it asks what happens if the process dies before, during and after the call, and it lists which steps are at-least-once.

## Exercises

1. **Easy.** Add a `journal show run-991` command that prints each step's name, a short output, and whether it was replayed or executed in the last attempt.
2. **Medium.** Make the email step exactly-once with the **outbox pattern**: the step writes "email pending" to the database in the same transaction as the journal entry, and a separate sender delivers outbox rows and marks them sent.
3. **Medium.** Change the scripted model between attempt 1 and attempt 2 so that it asks for a different refund amount. Confirm that `NonDeterminism` stops the run, and write down how you would migrate an in-flight run to new code.
4. **Medium. Recover a notification after a timeout.** Read `run_notification`, predict what
   happens on restart, then extend the test. The simulated provider accepts `notice-991`, and
   the client times out waiting for the response. A timeout alone cannot tell you whether the
   provider accepted the message. This is the same at-least-once problem as the email step:
   the notification API has no idempotency keys, so an automatic retry can send twice.
   Follow how the code saves `uncertain` before sending and reuses the reference for lookup.
   The simulated provider records every send call.

   | Lookup after restart | Saved status | Next action |
   |----------------------|--------------|-------------|
   | Confirms acceptance | `accepted` | Record acceptance. Delivery is a separate outcome. |
   | Unavailable or inconclusive | `uncertain` | Set `needs_review` for human review. |

   Before running the test, predict the saved status and send count for each lookup result. Then run
   `python3 -m unittest -v test_main.NotificationTests` from `code/`. The first Python process
   sends the notification and exits after the timeout. A different process resumes from the same
   SQLite file and checks that the provider received exactly one send.

   Extend the test with one more restart after the inconclusive lookup. This time, let the provider
   confirm acceptance. Check that the outcome becomes `accepted`, the review flag clears, and the
   send count stays at one. Then explain what the agent would do if the first process stopped
   after saving `uncertain` but before making the send call.
5. **Hard.** Add a timer step, `journal.sleep("wait-for-approval", hours=24)`, that records a wake-up time instead of sleeping, and a scheduler that resumes runs whose time has come. That's how durable agents wait for humans.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Durable execution | "Resumable runs" | Running code so that a restart continues from recorded progress instead of starting again |
| Journal | "Event history" | The ordered record of each step's result for a run |
| Replay | "Resume" | Re-running the code with recorded results returned instead of re-executed |
| Idempotency key | "Dedup key" | An identifier an external API uses to recognise a repeat of the same request |
| At-least-once | "Might duplicate" | A step that may run more than once after a crash |
| Non-determinism | "The code changed" | Replayed code asking for different steps than the journal recorded |

## Further Reading

- [Temporal, Workflow execution and determinism](https://docs.temporal.io/workflows)
- [DBOS, Durable execution](https://docs.dbos.dev/)
- [LangGraph, Persistence and checkpointers](https://langchain-ai.github.io/langgraph/concepts/persistence/)
- [Stripe, Designing robust and predictable APIs with idempotency](https://stripe.com/blog/idempotency)
- [microservices.io, Transactional outbox pattern](https://microservices.io/patterns/data/transactional-outbox.html)
