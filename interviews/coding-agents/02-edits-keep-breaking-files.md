# Edits that fail, or succeed and break the file

> Your coding agent's edit tool takes a file path and the full new contents. Reviewers complain that edits drop unrelated lines, re-introduce code someone else just changed, and occasionally truncate files. When you switch to search-and-replace edits, the agent loops on "not found" errors. Design the file tools.

**Level:** 2
**Type:** Design
**Time:** ~12 minutes
**Taught in:** 10-coding-and-computer-use/02-file-read-edit-search-tools, 02-tool-use/05-tool-errors-as-observations

## Short answer

These are tool design failures, not model failures. Replace whole-file writes with an exact-replace edit: `old` must match exactly and occur once (or `replace_all`), and the tool returns a unified diff. Refuse edits to files the agent hasn't read, or that changed since it read them (store a hash on read). Make reads paged with line numbers, and cap search results with a count of what was hidden. Then make every failure message say what to do next: where the near-match is, which lines are ambiguous, which file it probably meant. That's what stops the "not found" loops.

## Full answer

### Tools and their guards

| Tool | Design | Why |
|------|--------|-----|
| `read_file` | Line numbers, offset + limit, "N more lines, call with offset=…"; truncate very long lines; refuse binary | The model can cite lines and page instead of flooding context |
| `search` | Regex + glob; skip `.git`, `node_modules`, build output; cap hits and say how many more | Vendored code is noise; the model learns to narrow |
| `edit_file` | Exact, unique match; must have read the file, unchanged since; returns a diff | Small, reviewable edits; no edits from memory or a stale view |
| `create_file` | Refuse to overwrite unless asked | No accidental clobbering |
| `undo_edit` | Keep previous versions | Cheap recovery |

### Errors as instructions

| Bad | Good |
|-----|------|
| `not found` | "`old` not found in pricing.py. Line 1 matches if you ignore indentation. Copy whitespace exactly." |
| `ambiguous` | "`old` appears 2 times (lines 1, 5). Include more surrounding lines, or pass replace_all=true." |
| `no such file` | "carts.py does not exist. Did you mean cart.py?" |

### The trap exact matching doesn't catch

An `old` that's too short can match a *substring* of a different line. Two spaces plus `return sum` matches inside four spaces plus `return sum`, and the "successful" edit breaks indentation. So: include whole lines from their first character, add a context line when the text is common, and show the diff in the response so the model and the reviewer can see it.

## Follow-ups

- **L2.** Why does read-before-edit matter if the edit has to match exactly anyway? *Expected:* Without it the model edits from memory or from a view a human has since changed; the hash check catches files that changed after the read.
- **L3.** Exact replace or patch formats like `apply_patch`? *Expected:* Both are fine; both need the same guards: exact and unique context, clear failure reasons. Line-range edits additionally need line numbers from a fresh read.
- **L3.** How would you measure that the new tools are better? *Expected:* Edit failure rate, retries per successful edit, unrelated-line diffs in review, on a fixed set of tasks with the same model.

## Wrong answers

- "Whole-file writes are simpler and the model is good at reproducing files." It costs output tokens for the whole file and silently drops or reverts lines it didn't mean to touch.
- "Use fuzzy matching so edits never fail." Fuzzy matches edit the wrong place quietly; a clear failure plus a hint is safer.
- "Just return `error: not found`; the model will figure it out." That's what causes the loops: it has no information about what to change.
