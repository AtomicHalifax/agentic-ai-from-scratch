---
name: prompt-cache-audit
description: >
  Audit how an agent assembles its prompts for prefix-cache breakers (dynamic values early, unstable
  tool order, history edits) and for avoidable serial waits. Use when agent costs or latency are
  higher than expected, or the cached-token count in API responses is low or suddenly dropped.
---

# Prompt cache audit

## Procedure

1. **Measure.** From real responses, collect input tokens and cached input tokens per call (the provider's usage field). Compute the hit rate per agent and per step.
2. **Diff two consecutive prompts** from the same run. Find the first character that differs. Everything after it is a cache miss.
3. **Classify the cause:**
   - A dynamic value early on (date, time, request id, user name): move it to the end, after the history.
   - Unstable serialisation (tool order, dict order, whitespace, JSON key order): sort and fix the formatting.
   - History edits (redaction, compaction, re-summarising): batch them, or do them less often.
   - Per-user system prompts: move per-user details out of the shared prefix.
4. **Check serial waits.** Look for turns where the model asked for several independent tools and they ran one after another. Run them in parallel.
5. **Check result caching.** Find read-only tools called repeatedly with identical arguments. Cache them with a TTL, and never cache tools with side effects.
6. **Report** the expected change in hit rate and the main cost and latency drivers, then re-measure after the fix.

## Rules

- Never trade correctness for cache hits. A stale date in the prompt is a bug.
- Pricing and minimum lengths differ by provider. Quote their docs, not assumptions.
