---
name: model-routing-plan
description: >
  Design the model routing and fallback plan for an agent: which errors retry, the fallback chain,
  circuit breaker settings, a routing rule for cheaper models, a cascade check, and the evals each
  path needs. Use before going live on one provider, after an outage, or when model costs are too high.
---

# Model routing plan

## Procedure

1. **Error policy.** Write the table: 429 → wait `Retry-After`, then retry; 5xx and timeouts → up to N retries with backoff, then fail over; 400/401/403 → no retry. Set a total time budget per request.
2. **Chain.** Primary, then a fallback at a *different provider*. For each model in the chain, note its tool-call format, context window and refusal behaviour.
3. **Breakers.** Per provider: the failure count to open, the open duration, and the half-open probe. Alert when a breaker opens.
4. **Routing.** Start with a simple rule, and log features and outcomes so you can replace it with a learned router. Never route by guessing: measure correctness per route.
5. **Cascade.** Define the check on cheap answers: schema, citations, a verifier, or agreement between two samples. Escalate when it fails.
6. **Evals.** Run the eval suite against every model that can answer, including fallbacks. A fallback that has never been tested is a second outage waiting to happen.
7. **Report.** Success, correctness, p50/p95 latency and cost per strategy, on the same workload.

## Rules

- Retries without a fallback don't help during an outage. They only delay the failure.
- Routing saves money only if correctness is held. Report both, side by side.
- Mid-run fallback changes the model under an agent: test it explicitly, or pin a model for each run.
