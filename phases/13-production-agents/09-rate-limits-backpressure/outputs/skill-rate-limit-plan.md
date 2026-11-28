---
name: rate-limit-plan
description: >
  Plan rate limiting around an agent: the provider's request and token limits per model, a shared
  client-side limiter, retry rules for 429s, adaptive concurrency when limits are unknown, and
  backpressure toward your own callers. Use before batch imports or launches, or when 429s or long
  queues appear.
---

# Rate limit plan

## Procedure

1. **Collect the limits.** For each model and tier: requests/min, input and output tokens/min, and any daily caps. Note which headers report what's remaining.
2. **Estimate demand.** Calls per agent run × runs per minute at peak, and tokens per call (p50/p95). Find which limit binds first.
3. **Client-side limiter.** One shared limiter (Redis or a gateway), not one per process. Reserve tokens using an estimate, and correct from the response.
4. **Retries.** On `429`, wait `Retry-After` plus jitter, with a cap on attempts. Never retry immediately. Make sure retries of many requests don't line up.
5. **Unknown limits.** AIMD concurrency: +1 per success window, halve on `429`.
6. **Backpressure.** A bounded queue with a per-tenant share; beyond it, return `429` + `Retry-After` to your caller. Separate interactive from batch traffic, and shed batch first.
7. **Say what users see.** Interactive users get "busy, retry in N seconds"; batch jobs get progress and an ETA from the limit math.
8. **Monitor.** 429 rate from the provider (should be near zero), queue length, wait time p95, and shed count.

## Rules

- No client strategy beats the provider's limits. If the math says the batch takes 4 minutes, plan for 4 minutes or ask for a higher tier.
- Per-process limiters multiply your real rate by the number of processes.
