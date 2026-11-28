# Rate Limits & Backpressure

> You can't go faster than your provider's limits. You can stop wasting calls hitting them, and you can tell your own callers "not now" while that's still a useful answer.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** Phase 0 · API keys, providers & rate limits; 13.06 · Model routing & fallbacks
**Time:** ~40 minutes

## Learning Objectives

- Model a provider's requests-per-minute and tokens-per-minute limits as token buckets, and read `429` + `Retry-After`.
- Compare four client strategies on one burst: naive retries, per-request backoff, a client-side token bucket, and adaptive (AIMD) concurrency.
- Explain why no client strategy finishes sooner than the limits allow, and what each one saves instead.
- Put a bounded queue in front of the agent and shed load early, so accepted requests wait seconds instead of minutes.

## The Problem

A customer imports 300 support tickets, and your agent makes a model call for each. Your provider allows 60 requests and 40,000 tokens a minute. The first minute goes fine. Then every call comes back `429 Too Many Requests`, your loop retries immediately, and the retries are also `429`s.

Whatever you do, the burst will take about four minutes. The questions are how many wasted calls you make in those four minutes (they can count against you, and some providers escalate repeated abuse), and what the *301st* caller experiences: an immediate "try again in a minute", or a spinner for four minutes.

## The Concept

### Token buckets, on both sides

| | Capacity | Refill | Empty means |
|-|----------|--------|-------------|
| Provider's request bucket | 60 | 1 per second | `429`, `Retry-After` until the next request fits |
| Provider's token bucket | 40,000 | 667 per second | `429`, `Retry-After` until this call's tokens fit |
| Your client-side bucket | The same limits | The same | Wait locally, without sending anything |

Mirror the limits in your client, and you send only calls that will be accepted. Most providers publish their limits and return remaining-quota headers. Use those, not guesses.

### When you don't know the limits: AIMD

**A**dditive **i**ncrease, **m**ultiplicative **d**ecrease (the idea behind TCP congestion control): allow *c* calls in flight; on each success raise *c* a little; on a `429` halve it. It finds the limit on its own and backs off hard when it's hit.

### Backpressure

| Queue in front of the agent | Accepted requests wait | Excess requests |
|-----------------------------|------------------------|-----------------|
| Unbounded | Up to the whole burst (minutes) | Wait, and probably time out anyway |
| Bounded (e.g. 20) | Seconds | Immediate `429` + `Retry-After` from *your* API |

A fast "no" is an answer the caller can act on: retry later, show a message, spread the import out. A four-minute spinner isn't.

## Build It

```bash
cd code
python3 main.py
```

### Step 1: the buckets

```python
class Bucket:
    def can(self, n):      return self.level >= n
    def take(self, n):     self.level -= n
    def refill(self, dt):  self.level = min(self.capacity, self.level + self.rate * dt)
    def wait_for(self, n): return max(0.0, (n - self.level) / self.rate)     # -> Retry-After
```

### Step 2: four clients

```python
if strategy == "token bucket":
    if not (rpm_bucket.can(1) and tpm_bucket.can(r.tokens)):
        break                                   # wait locally, in order
...
if strategy == "adaptive":
    concurrency = max(1.0, concurrency / 2)     # on 429
...
concurrency = min(concurrency + 1 / concurrency, 50)   # on success
```

### Output

Every number is simulated (100 ms ticks):

```text
300 model calls (179,479 tokens) arriving in the first 30 s; provider allows 60 req/min and 40,000 tokens/min (simulated)

  strategy                 done  calls   429s  shed p50 wait p95 wait all done
  naive                     300 223882 223582     0    77.0s   199.1s   242.1s
  backoff                   300  24980  24680     0    77.8s   199.0s   242.5s
  token bucket              300    300      0     0    77.0s   199.1s   242.1s
  adaptive                  300    356     56     0    77.5s   199.2s   242.1s

  lower bound from the limits: requests 240s, tokens 209s after the burst starts (starting with full buckets), so ~240s whatever the client does

backpressure: the same burst with a bounded queue in front (token bucket client)

  strategy                 done  calls   429s  shed p50 wait p95 wait all done
  token bucket              300    300      0     0    77.0s   199.1s   242.1s
  token bucket, queue≤60    149    149      0   151     9.6s    61.9s    91.1s
  token bucket, queue≤20    109    109      0   191     2.0s    21.9s    51.1s
```

Reading it:

- **Every strategy finished at about 242s,** the bound set by the request limit. A smarter client doesn't make the provider faster.
- **What changed was waste.** Naive retries made 223,882 calls for 300 answers. Per-request backoff still made 24,980, because each queued request backed off on its own, so the retries still arrived in a herd. The client-side bucket made exactly 300. AIMD, knowing nothing about the limits, made 356.
- **Backpressure changed the wait.** With a queue capped at 20, accepted requests waited 2s at p50 and 22s at p95, against 77s and 199s unbounded. 191 callers got an immediate "retry later" instead.

The first version of the demo said tokens were the binding limit. It had computed the per-minute *rate* without counting the full buckets at the start. The table shows requests set the pace (240s against 209s).

### Run the tests

```bash
python3 -m unittest -v
```

## Use It

| Concern | Here | Production |
|---------|------|------------|
| Provider limits | Simulated buckets | Published per-tier limits; `x-ratelimit-remaining-*` style headers and `Retry-After` |
| Client-side limiting | `Bucket` × 2 | A shared limiter in Redis (one bucket for all your workers), or an LLM gateway |
| Adaptive concurrency | AIMD | Netflix's concurrency-limits, Envoy adaptive concurrency |
| Backpressure | Bounded queue → `429` | Queue length limits, per-tenant quotas (Lesson 5), `Retry-After` to clients |

The client-side bucket only works if it's **shared**. Ten workers, each with its own bucket at the full limit, are ten times over it. Use one limiter in shared storage, or give each worker its share.

## Ship It

`outputs/skill-rate-limit-plan.md` is a skill for planning rate limiting around an agent: the provider's limits per model, a shared client-side limiter, retry rules, backpressure toward callers, and what users see.

## Exercises

1. **Easy.** Give the "backoff" client exponential backoff (×2 each time) instead of plain `Retry-After`. Does it reduce calls further? What happens to the finish time?
2. **Medium.** Run 5 workers, each with its own token bucket set to the full limit, and show the 429 storm. Then split the limit five ways, and finally share one bucket.
3. **Medium.** Add priorities: interactive requests jump ahead of batch imports in the queue, and only batch requests are shed when the queue is full.
4. **Hard.** Use real response headers: a provider that returns remaining requests and tokens in headers lets you correct your bucket's level after every call. Implement that correction, and test it against a mock server that also counts tokens slightly differently from your estimate.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| RPM / TPM | "Rate limits" | Requests per minute and tokens per minute allowed by the provider |
| Token bucket | "Leaky bucket" | A counter that refills at a fixed rate; each request takes from it |
| `Retry-After` | "When to retry" | A header saying how long to wait before the request can succeed |
| AIMD | "Adaptive concurrency" | Increase slowly on success, cut sharply on rejection |
| Backpressure | "Load shedding" | Refusing or delaying work at the edge when downstream can't keep up |
| Thundering herd | "Retry storm" | Many clients or requests retrying at the same moment |

## Further Reading

- [OpenAI, Rate limits](https://platform.openai.com/docs/guides/rate-limits)
- [Anthropic, Rate limits](https://docs.anthropic.com/en/api/rate-limits)
- [AWS Builders' Library, Timeouts, retries and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter/)
- [Netflix, Performance under load (adaptive concurrency limits)](https://netflixtechblog.medium.com/performance-under-load-3e6fa9a60581)
