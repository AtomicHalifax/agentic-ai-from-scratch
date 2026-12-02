# The prompt cache hit rate fell to zero

> Your agent sends a 1,500-token system prompt and 2,000 tokens of tool schemas on every step. Prompt caching kept costs and time-to-first-token low. After last week's deploy, the cached-token count in usage is near zero, cost per run is up and responses start slower. Nothing in the prompt text changed meaningfully. What happened, and how do you prevent it?

**Level:** 2
**Type:** Debug
**Time:** ~10 minutes
**Taught in:** 13-production-agents/04-prompt-caching-latency, 01-llm-foundations/08-token-budgets-cost-math

## Short answer

Provider caches reuse the longest previously seen prefix. One value that changes near the top makes every prompt new from that point on. The usual culprits are a timestamp, user name or request id moved into the system prompt; tool schemas serialised in an unstable order (built from a set or a plugin scan); or code that rewrites early history, like redaction or re-summarising a little on every step. Find the first byte where consecutive prompts differ. Fix the layout: stable content first, dynamic content last, tools in a fixed order, append-only history. Then track hit rate per agent as a metric so the next change is caught.

## Full answer

### Layout rules

| Do | Don't |
|----|-------|
| System prompt → tool schemas → history → anything dynamic | Date, user name or request id in the system prompt |
| Tools serialised in a fixed order (`sort_keys=True`, sorted names) | Tool list from a set, a dict of plugins, a directory scan |
| Append to history | Rewrite or redact early messages if avoidable |
| Compact rarely, in big steps | Re-summarise a bit every step: each moves the cache boundary |

### How to find it

1. Log two consecutive requests of one run.
2. Diff them; the first differing token is where the cache breaks.
3. Check `git log` for that deploy: prompt template, tool registration, middleware.

### Prefix caching, generally

Providers differ (explicit breakpoints vs automatic, minimum lengths, lifetimes, prices), so check yours. Common to all: reuse is by prefix, cached input is discounted, and time to first token drops because less input has to be processed. Moving one dynamic line to the end of an otherwise identical prompt can cut cost and waiting substantially.

### Other latency levers

| Lever | Saves |
|-------|-------|
| Parallel independent tool calls | Sum of tool times → slowest one |
| Cache for read-only tool results, with a TTL | Whole repeat tool calls (never cache `refund`) |
| Smaller model for easy steps | Generation time and cost |
| Streaming | Time until the user sees something, not total time |

## Follow-ups

- **L2.** The agent needs today's date. Where does it go? *Expected:* After the stable prefix: in the latest user message or a tool result, not in the system prompt.
- **L3.** Compaction will change early history. How do you keep the cache useful? *Expected:* Compact rarely and in large steps so the new prefix stays stable for many turns.
- **L3.** What alert would have caught this? *Expected:* Cached-token share per agent from the usage field, alert on a sudden drop after a deploy.

## Wrong answers

- "The provider's cache must be broken." Possible, but a layout change in your own deploy is far more likely. Diff the prompts first.
- "Shorten the system prompt." Lowers cost slightly but doesn't fix the cache; a stable long prefix is cheap when cached.
- "Cache all tool results too." Read-only ones with a TTL, yes. Caching side-effecting tools is a bug.
