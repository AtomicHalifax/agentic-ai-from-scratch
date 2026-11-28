---
name: durable-agent-review
description: >
  Review an agent for crash safety: what happens to every side effect if the process dies before,
  during or after a step, whether model decisions are recorded, and which steps are only
  at-least-once. Use before running agents that move money, send messages or change records, or
  after a "it did it twice" incident.
---

# Durable agent review

## Procedure

1. List every tool with side effects: payments, emails, tickets, writes, deploys.
2. For each one, fill in this table:

   | Tool | Crash before call | Crash after call, before record | Crash after record | Idempotency key passed? | Result |
   |------|-------------------|---------------------------------|--------------------|-------------------------|--------|

   The result is **exactly-once** if the journal plus the key cover every column, **at-least-once** if the gap column can repeat the call, and **unsafe** if a restart re-runs it from scratch.

3. Check that model decisions are recorded, not just tool results. Otherwise a restart may take a different path.
4. Check the key: it must be stable across retries of the same step (e.g. `run_id:step`) and different for different steps. A random UUID per attempt is wrong.
5. Check what happens when the code changes while runs are in flight: is there a determinism check, and a migration plan?
6. Give fixes in order:
   - pass keys to APIs that accept them;
   - use an outbox for APIs that don't;
   - add a confirmation lookup ("did refund X already happen?") before irreversible calls.

## Rules

- "We retry the whole run" is unsafe whenever any tool has a non-idempotent side effect.
- Never accept "crashes are rare" for long-running agents. Deploys and evictions make them routine.
