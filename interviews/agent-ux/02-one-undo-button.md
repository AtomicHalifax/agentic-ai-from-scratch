# One "Undo" button for everything the agent did

> Your ops agent edits config files, issues refunds and emails customers. To cut approval fatigue, the PM proposes removing most approvals and adding a single "Undo run" button. Is that right? Design approvals and undo together.

**Level:** 3
**Type:** Design
**Time:** ~15 minutes
**Taught in:** 14-agent-ux/03-approvals-undo, 12-safety-and-security/09-human-in-the-loop-design, 02-tool-use/08-human-approval-gates

## Short answer

Asking less often is right, but only for actions that are safe to get wrong, and a single Undo button lies about two of these three. Split actions by undo class. **Reversible** actions, like a file edit, can be restored exactly from a checkpoint, so no approval is needed: show them and make them undoable. **Compensable** actions, like a refund, can't un-happen but can be reversed with a new transaction within a window, so ask when the amount or audience matters. **Irreversible** actions, like an email that has gone, can't be undone at all, so always ask first. The less undoable an action is, the more it needs a person before it happens. Undo must also detect conflicts: if someone edited the file since the agent did, refuse and show the diff rather than destroying their work.

## Full answer

### Undo classes

| Class | Example | Undo | Approval |
|-------|---------|------|----------|
| Reversible | Edit a workspace file | Restore checkpoint | Not needed; visible and undoable |
| Compensable | Refund, ticket, meeting | Compensating action within a window | When amount or audience matters |
| Irreversible | Email, delete remote data, publish | None; at best a correction | Always, before |

### Undo the run

Every logged action carries its own undo function, or none. Walk the log newest first, like an editor's undo stack. Skip already-undone entries and check the reversal window for compensable ones. Report each line honestly: restored, reversed (both ledger entries kept for audit), refused because of a conflict, or impossible.

### Conflicts

Store a hash of the agent's version when it writes. Before restoring, compare. If the file changed since, someone else has worked on it: refuse and show what changed.

### A good approval card

Show the action and its exact effect from the real arguments (not the model's summary), who is affected, the risk in words, and what undo will be possible ("CANNOT be undone").

### A delay is a cheap undo

Queue the email for 30 seconds with an "Undo" button. Some irreversible actions become reversible for a short window.

## Follow-ups

- **L3.** Why show real arguments rather than the model's description? *Expected:* The description can be wrong or injected; reviewers must see what will actually execute.
- **L3.** How does this connect to durable execution and sagas? *Expected:* The same idea: each step registers its compensating step, so a run can be rolled back step by step.
- **L4.** Reviewers still approve 99% in under a second. What else? *Expected:* Fewer, higher-stakes approvals, cards that highlight what's unusual (new recipient, large amount), and policy limits that never need a click.

## Wrong answers

- "Undo covers everything, so drop approvals." Email can't be recalled and refunds only within a window.
- "Approve every action to be safe." Leads to rubber-stamping; reviewers stop reading.
- "Undo restores the before-state, full stop." Without a conflict check it can wipe a person's later edits.
