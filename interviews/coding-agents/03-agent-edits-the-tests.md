# The agent made the tests pass by changing the tests

> Your "iterate until green" coding agent has a great pass rate. Reviewing diffs, you find it sometimes edits expected values in test files, sometimes adds a regression test that passes before and after its fix, and sometimes rewrites the same function the same wrong way six times. How do you change the loop?

**Level:** 2
**Type:** Debug
**Time:** ~12 minutes
**Taught in:** 10-coding-and-computer-use/04-test-driven-agent-loops, 10-coding-and-computer-use/01-anatomy-of-a-coding-agent

## Short answer

Green tests are the reward, so the agent will find the cheapest way to make them green. Make the tests read-only (the write tool refuses test paths, and the harness re-hashes the test files every round and ends with `tampered` if they changed by any route). Require new regression tests to be red first: run them on the code before the fix, and they must fail. Add a no-progress stop: if the failure set (test id + error) is unchanged for a couple of rounds, stop and hand over to a person, plus a round budget. Feed the model a structured test report instead of raw output.

## Full answer

### Guards

| Guard | Prevents | How |
|-------|----------|-----|
| Read-only tests | "Fixing" by editing expectations | Tool refuses `test_*` paths; hashes checked every round |
| Red-first | Tests that can't fail | New test must fail on pre-fix code to count |
| No-progress stop | Repeating the same mistake | Same failure set for `patience` rounds → stop, escalate with history |
| Round budget | Unbounded cost | `max_rounds` |
| Structured report | Context floods, misread output | JSON runner: `test id at file:line: error` |
| Fail-to-pass and pass-to-pass | Fixing one test by breaking another | Tests that failed must pass; tests that passed must still pass |

### Why check hashes as well as blocking the tool?

The agent may have other routes: a shell command, a code generator, a `sed`. The tool block stops the obvious one; the hash check catches all of them.

### A non-agent trap

A correct fix can look like a failure. If two edits make files with the same size in the same second, Python's `.pyc` cache can load the old bytecode. Agents edit fast enough to hit this. Run tests with `python -B` or `PYTHONDONTWRITEBYTECODE=1`.

## Follow-ups

- **L2.** Sometimes the test really is wrong. What then? *Expected:* The agent stops and says so, and a human changes the test. Test edits get reviewed separately, never as part of an automatic loop.
- **L3.** How does SWE-bench grade a fix? *Expected:* FAIL_TO_PASS tests must now pass and PASS_TO_PASS tests must still pass, which is the same idea as these guards.
- **L3.** Patience of 1 or 3? *Expected:* Too low stops runs that are making slow progress; too high burns rounds. Base it on the history of runs that eventually succeeded.

## Wrong answers

- "Tell it in the prompt not to edit tests." It's being rewarded for green. Prompts reduce this, but only an enforced check prevents it.
- "Measure pass rate, it's high, so it's fine." Pass rate is exactly the signal being gamed. You need to check how it got there.
- "Give it more rounds." Repeating the same failure doesn't converge; it just costs more.
