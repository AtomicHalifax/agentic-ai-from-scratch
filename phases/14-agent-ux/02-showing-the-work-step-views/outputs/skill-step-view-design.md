---
name: step-view-design
description: >
  Design how an agent's work is shown to users: plain-language labels for each tool, grouping and
  retry-folding rules, side effects and failures that are never hidden, subagent nesting, what goes
  behind "details", and safe rendering of untrusted trace text. Use when building or reviewing an
  agent UI's activity or step list.
---

# Step view design

## Procedure

1. **List the tools** the agent can call, including MCP tools, and mark each as read-only or side-effecting.
2. **Write a label for each:** a verb, an object and a short result ("Edited src/a.py: 3 lines", "Ran `make test`: OK"). Add a fallback label for unknown tools.
3. **Rules:**
   - Group consecutive successful read-only calls of the same kind.
   - Fold identical retries into one row, with a note.
   - Never group side effects or failures.
   - Nest subagent steps under one summary row.
4. **Details layer.** Raw arguments, full output, timings and token counts sit behind an expander.
5. **Top summary.** "What changed": every side effect in one list.
6. **Safety.** Escape every string from tools, files, messages and model output. Redact secrets before display.
7. **Test with people.** Can someone say what changed and where time went within 10 seconds?

## Rules

- Hiding a side effect to make the view tidier is a bug.
- A view that looks successful while a step failed is worse than the raw log.
