# Which prompt and tool version produced this run?

> On Tuesday someone tidied the refunds prompt. On Wednesday someone changed the `refund` tool to take integer cents instead of euros. On Thursday refunds stopped citing policy and a few in-flight runs crashed with "missing argument". Nobody can say which prompt and schema any given run used. Design versioning and promotion for an agent.

**Level:** 3
**Type:** Design
**Time:** ~15 minutes
**Taught in:** 13-production-agents/07-versioning-prompts-and-tools, 11-evaluation-and-observability/07-replay-and-regression, 13-production-agents/02-durable-execution

## Short answer

Version everything that changes behaviour, and record the combination on every run. Identify prompts by content hash, so any edit is a new prompt. Give tool schemas semver computed from the diff: removed, renamed, retyped or newly required parameters are major. Pin the model to the provider's dated id, never "latest". A release is a hash of the model, prompt and tool versions, and every run stores it. Before promotion, run two gates. **Replay** validates recorded production tool calls against the new schemas, which catches breaking schema changes your evals don't exercise. **Evals** must score at least as well as the live release, which catches behaviour changes like a dropped rule. Roll back by moving one pointer. In-flight runs finish on the release they started with.

## Full answer

### What's versioned

| Artifact | Identity |
|----------|----------|
| Prompt | Content hash |
| Tool schema | Name + semver from the schema diff |
| Model | Provider's dated id, pinned |
| Release | Hash of all of the above; recorded on every run |

### Schema diff → bump

| Change | Bump |
|--------|------|
| Parameter removed, renamed or retyped; became required; enum narrowed; tool renamed | Major |
| New optional parameter; enum widened; became optional | Minor |
| Description changed | Patch for the schema, but it's prompt for the model: still run evals |

### Each gate catches what the other can't

- The cents change passes every eval if no eval task calls `refund` with the old arguments. Replay catches it: yesterday's real calls no longer validate.
- The "be concise" prompt passes replay because no schema changed. The evals catch it: no more clause citations.

Sanity-check the evals on the known-good release first. An eval that scores the current prompt badly is a broken gate.

### Rollback and in-flight runs

Rollback is flipping the release pointer (a flag or config), not a redeploy. Durable runs keep their pinned release, or are migrated deliberately. Otherwise replay meets a different schema halfway through.

## Follow-ups

- **L3.** Integer cents really is better. How do you ship a major schema change? *Expected:* Add the new parameter or a new tool version, support both for a while, migrate callers, then remove the old one.
- **L3.** Prompts in the repo or a prompt registry? *Expected:* Either, as long as they're reviewed, versioned and the run records which version; a registry helps non-engineers but needs the same gates.
- **L4.** How do you roll out a release safely beyond the gates? *Expected:* Canary a percentage of traffic, compare success, cost and steps per run with the live release, then promote.

## Wrong answers

- "Keep prompts in code; git history is versioning." Git knows what changed, but not which version a given run used. Record the release on the run.
- "Our evals pass, so the tool change is safe." Evals only cover the calls they make; replaying real traffic catches what they miss.
- "Use the model alias so we get improvements automatically." Then behaviour changes without a release, and nothing can explain why.
