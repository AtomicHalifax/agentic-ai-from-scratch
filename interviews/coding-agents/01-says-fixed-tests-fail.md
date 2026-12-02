# The agent says "Fixed!" and the tests still fail

> You ask a coding agent to fix a failing test. It reads the file, edits it, and replies "Fixed! All tests should pass now." You merge. CI is red. What is a coding agent made of, and which part was missing here?

**Level:** 1
**Type:** Concept
**Time:** ~8 minutes
**Taught in:** 10-coding-and-computer-use/01-anatomy-of-a-coding-agent, 10-coding-and-computer-use/04-test-driven-agent-loops

## Short answer

A coding agent is the ordinary agent loop with six parts: a model, tools (explore, read, edit, run), the loop with a step budget, context about the repo, permissions, and verification. The missing part was verification. The model either never ran the tests or ran them before its last edit. The rule: every edit invalidates earlier test results, so the task counts as done only if the most recent test run came after the most recent edit and passed. The harness checks that, not the model's final message.

## Full answer

### The six parts

| # | Part | Job |
|---|------|-----|
| 1 | Model | Decide the next action |
| 2 | Tools | List files, read, edit, run tests or commands |
| 3 | Loop | Act, observe, repeat, with a step budget |
| 4 | Context | What it knows about the repo and its rules (file list, CLAUDE.md / AGENTS.md) |
| 5 | Permissions | Which actions need a human, enforced in the tool, not the prompt |
| 6 | Verification | Evidence the task is done |

### Why "should pass" isn't evidence

Models are fluent at describing success. "Should pass" is a prediction. The only thing separating a coding agent from a code-flavoured chatbot is that it checks, and that the harness decides whether the check counts.

### The verification rule, in code

- Track the step index of the last successful edit and the last test run.
- `verified = last_test_step > last_edit_step and last_test_passed`.
- Any edit, even to a README after green tests, resets it.
- If the model answers without verification, don't accept the answer. Return an observation ("Run the tests first") and let it continue, up to a limit.

### Reproduce first

A good run starts by running the failing test before touching code. That confirms the bug exists, so the later passing run actually means the fix worked.

## Follow-ups

- **L2.** The agent ran the tests, they passed, then it "tidied" a file and finished. Verified? *Expected:* No. The tidy edit came after the test run, so the result no longer applies; run the tests again.
- **L2.** Why enforce permissions in the tool instead of telling the model "ask before editing"? *Expected:* A prompt asks the model to behave; a check in the tool makes it behave. A declined action comes back as an observation the model can react to.
- **L3.** Where do Claude Code, Aider and SWE-agent put these six parts? *Expected:* All have them; they differ in how much is built in (e.g. sandboxes, repo maps, hooks that can enforce test runs) versus left to your prompt.

## Wrong answers

- "Add 'always run the tests' to the system prompt." Helps, but a model can still skip it or run them before the last edit; only a harness check makes it a guarantee.
- "Use a stronger model." Stronger models still claim success they didn't check. This is a missing check, not a capability gap.
- "Run CI after merge." That catches it after the damage is done. The check belongs inside the loop, before the agent says it's done.
