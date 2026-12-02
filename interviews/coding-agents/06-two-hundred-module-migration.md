# A 200-module migration that outlives the context window

> "Migrate all 200 modules from print to logging." The agent starts well. By module 40 quality drops and it re-edits files it already did. At module 73 the process dies, and on restart nobody knows what's done, half-done or skipped. Design the harness for this kind of task.

**Level:** 3
**Type:** Design
**Time:** ~15 minutes
**Taught in:** 10-coding-and-computer-use/10-long-horizon-tasks, 10-coding-and-computer-use/01-anatomy-of-a-coding-agent, 04-memory-and-context/09-context-compaction

## Short answer

Long tasks fail for two separate reasons: context (one window can't hold the history) and lifetime (one process won't survive). The fix for both is to keep the task's state in files, not in the transcript. Use a `todo.json` with per-item status, a `PROGRESS.md` for decisions and patterns, and checkpoints per item for rollback. An item is `done` only when its check passes after its last edit. On start, every session re-checks `in_progress` items first. The harness, not the model, enforces a per-session context budget: when it's crossed, the agent writes a handoff note and stops, and a fresh session starts from the files. Write state atomically (temp file, then rename).

## Full answer

### State

| State | File | Written | Read |
|-------|------|---------|------|
| Left, done, half-done | `todo.json` | Item started, item verified | Every session start |
| Decisions, patterns, gotchas | `PROGRESS.md` | Handoffs, discoveries | Every session start |
| How to undo an item | `.checkpoints/<item>/` or a git commit | Item started | Rollback |

### Item lifecycle

| Status | Next session does |
|--------|-------------------|
| `pending` | Start it |
| `in_progress` | Run the check first; maybe the edit finished, maybe not |
| `done` + verified | Skip |

### Why the harness forces handoffs

The model can't see its own context size, so it won't notice when it's full. The harness counts and says "write a note and stop". The model decides what to write; the harness decides when. Context per session then stays flat however many modules there are, while a single session's context keeps growing.

### Handoff vs compaction

Compaction keeps one session going by summarising it. Handoff ends the session and starts clean from files. Handoff is more robust to crashes and drift because the files are the source of truth, not a summary of a transcript.

### Small details that matter

- Atomic writes, so a crash never leaves half a `todo.json`.
- Distinguish "not planned yet" from "nothing left", or a finished agent re-plans from its original list and loops.
- A `blocked` status after N failed checks, so one bad module doesn't stop the other 199.

## Follow-ups

- **L3.** You want 4 workers in parallel. What changes? *Expected:* Claiming an item must be atomic (a lease or a lock), so two workers never take the same one; per-item checkpoints keep rollback independent.
- **L3.** How small should sessions be? *Expected:* Small enough that quality doesn't degrade; each session pays to re-read instructions and state, so too small wastes tokens.
- **L4.** How does this relate to durable execution engines? *Expected:* Same idea, state outside the process; Temporal or LangGraph checkpointers give it generally, the todo file gives it cheaply for item-shaped work.

## Wrong answers

- "Use a model with a bigger context window." Postpones the context problem and does nothing about the process dying.
- "Have the model keep a list of what it's done in its messages." The list is lost with the process, and old diffs still fill the window.
- "Mark an item done when the agent says it's done." Then a crash mid-item, or an edit after the check, leaves wrong state that nobody re-checks.
