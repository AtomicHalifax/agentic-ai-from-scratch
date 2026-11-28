---
name: approvals-and-undo
description: >
  Classify an agent's actions as reversible, compensable or irreversible; decide which need approval;
  design approval cards that show exact effects; and specify undo, including checkpoints,
  compensating actions, windows and conflict handling. Use when adding side-effecting tools to an
  agent, or when users either rubber-stamp approvals or can't undo mistakes.
---

# Approvals and undo

## Procedure

1. **List every side-effecting tool,** with its undo class:

   | Tool | Class | Undo mechanism | Window | Needs approval? |
   |------|-------|----------------|--------|-----------------|

   - Reversible: a checkpoint before the action. No approval needed; show it in the step view.
   - Compensable: a named compensating action, recorded as a new entry. Ask above a threshold (amount, audience).
   - Irreversible: always ask. Consider a send delay to make it briefly reversible.
2. **Design each card** from the real arguments: the effect, who's affected, the risk in words, and the undo available. Never use a model-written summary in place of the arguments.
3. **Undo order:** newest first. Skip entries already undone. Check windows for compensable actions.
4. **Conflicts:** store a hash of the state after the agent's action. On mismatch, don't restore; show what changed since and let the person decide.
5. **Audit:** every approval, decline, undo and conflict goes in the audit log (Phase 12).

## Rules

- One "Undo" button must not pretend to undo an email.
- Reversals add records, never delete them.
- If people approve more than 95% of a card type without changes, it's a candidate for a rule, not more prompts.
