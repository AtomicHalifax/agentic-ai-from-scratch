# The model provider is down for three minutes

> Your agent calls one model at one provider. During a three-minute outage every request fails, and the retries make them fail more slowly. Leadership asks for "no customer-visible failures from a single provider outage". Design it, and say what it changes besides availability.

**Level:** 2
**Type:** Design
**Time:** ~12 minutes
**Taught in:** 13-production-agents/06-model-routing-fallbacks, 13-production-agents/09-rate-limits-backpressure

## Short answer

Classify errors first. Wait and retry 429s on the same provider (respect `Retry-After`). Retry 5xx and timeouts with backoff a few times, then fail over. Never retry 400s; fix the request. Don't retry 401 or 403 either; alert. Add a fallback chain to a second provider and a circuit breaker per provider. After repeated failures the breaker opens, and requests go straight to the fallback instead of spending retries on a provider known to be down. The cost is that the fallback model behaves differently: different tool-call formats, refusals, price and latency. So every model in the chain needs its own prompt testing and must pass your eval suite before you rely on it.

## Full answer

### Error classes

| Error | Meaning | Action |
|-------|---------|--------|
| 429 | Rate limited | Wait `Retry-After`, retry same provider |
| 500–504, timeout | Server or network | Backoff, a few times; then fail over |
| 400 | Your request is wrong | Don't retry anywhere |
| 401, 403 | Credentials or permissions | Don't retry; alert |

### The chain

1. Primary, with its breaker. If open, skip it.
2. Fallback provider, with its own breaker.
3. If everything is down, fail fast with a clear message, or queue the run for later.

The breaker closes again after a cooldown with a trial request (half-open).

### What a simulation of this shows

Retries alone mostly wait during an outage: many extra calls for little gain. A fallback plus a breaker gets success back to full while making far fewer extra calls, at the price of the fallback's higher cost and latency while it's in use.

### What changes besides availability

- **Behaviour.** The fallback formats tool calls differently and refuses different things. Run evals per model in the chain.
- **Cost and latency.** Track them per provider; the fallback may be pricier or slower.
- **Rate limits.** The fallback has its own limits; a sudden full failover can hit them. Use a shared client-side limiter.

## Follow-ups

- **L3.** Where should this logic live? *Expected:* Usually in a gateway (LiteLLM, OpenRouter, Portkey, a cloud gateway) so every service gets the same chains, breakers and metrics.
- **L3.** A durable run fails over mid-run. Any problem? *Expected:* The journal recorded decisions from model A; continuing on B is fine, but the run should record which model made each step, and B's prompts must be tested.
- **L3.** Could you also route easy requests to a cheaper model? *Expected:* Yes, but that's cost, not availability; check that accuracy didn't drop, e.g. with a cascade that validates and escalates.

## Wrong answers

- "Increase retries to 10 with backoff." During an outage, retries mostly wait and users see slow failures instead of fast ones.
- "Fail over on any error." Failing over on a 400 sends a broken request to a second provider, which fails too.
- "Same prompt, different model, it'll be fine." Fallbacks change behaviour; untested, they fail in new ways exactly when you need them.
