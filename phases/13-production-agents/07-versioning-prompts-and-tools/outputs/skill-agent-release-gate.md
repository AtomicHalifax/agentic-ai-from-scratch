---
name: agent-release-gate
description: >
  Review an agent change before release: what changed among the model, prompts, tool schemas and
  settings; the semver of each schema change; a replay of recorded production tool calls; an eval
  comparison with the live release; and the rollback plan. Use for every prompt edit, tool change or model upgrade.
---

# Agent release gate

## Procedure

1. **Inventory the change.** List the model id, prompt hash, each tool's schema version, and sampling settings, for both the live release and the candidate. Anything unpinned ("latest") is a finding in itself.
2. **Classify schema changes.** Removed, renamed or retyped parameters, new required parameters and narrowed enums are major. New optional parameters and widened enums are minor. Description edits are patch, but they still need evals.
3. **Replay.** Validate a sample of recorded production tool calls (at least a few hundred, if you have them) against the candidate's schemas. Any failure blocks the release, or needs a migration that translates old arguments.
4. **Evals.** Run the suite against both releases on the same tasks. Block on regressions. For real models, run each task several times.
5. **Prompt diff.** Read removed sentences carefully, especially ones with always, never or must.
6. **In-flight runs.** Durable runs keep their release. Confirm the old release stays available until they finish.
7. **Rollback.** Name the exact pointer or flag to flip, and who can flip it.

## Output

A table with columns artifact, live, candidate, change, and gate result. Then a verdict of PROMOTE or BLOCK, with reasons.
