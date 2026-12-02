# 300 tickets and a wall of 429s

> A customer imports 300 support tickets; your agent makes one model call per ticket. The provider allows 60 requests and 40,000 tokens per minute. After the first minute every call returns 429, and your loop retries immediately. How long should the import take, what should your client do, and what should the 301st caller see?

**Level:** 2
**Type:** Estimate
**Time:** ~10 minutes
**Taught in:** 13-production-agents/09-rate-limits-backpressure, 13-production-agents/03-queues-workers-long-jobs

## Short answer

At 60 requests a minute, 300 calls take about four minutes whatever you do. Check the token limit too and use whichever binds first. A smarter client doesn't make the provider faster; it cuts waste. Immediate retries can make hundreds of thousands of calls for 300 answers. Per-request backoff still sends retries in herds. A client-side token bucket that mirrors the provider's limits sends only calls that will be accepted, so 300 calls. If you don't know the limits, AIMD finds them with a little waste. For new callers, put a bounded queue in front of the agent and answer excess requests at once with your own 429 and `Retry-After`, instead of a four-minute spinner.

## Full answer

### The estimate

- Requests: the bucket starts full (60), then refills at 1 per second, so the last of 300 goes out after about 240 seconds.
- Tokens: estimate tokens per call × 300 against 40,000 per minute plus the initial bucket. Whichever limit gives the longer time sets the pace.

### Client strategies

| Strategy | Wasted calls | Notes |
|----------|-------------|-------|
| Immediate retry | Enormous | Can count against you; some providers escalate abuse |
| Per-request backoff | Still many | Each request backs off on its own; retries arrive in herds |
| Client-side bucket (same limits) | None | Waits locally; only sends what fits |
| AIMD (unknown limits) | Few | +1 concurrency on success, halve on 429 |

The client bucket only works if it's shared. Ten workers each with a full-size bucket are ten times over the limit. Use one limiter in shared storage (e.g. Redis) or split the limit across workers.

### Backpressure

| Queue in front of the agent | Accepted requests wait | Excess requests |
|-----------------------------|------------------------|-----------------|
| Unbounded | Up to the whole burst (minutes) | Wait, and probably time out |
| Bounded | Seconds | Immediate 429 + `Retry-After` from your API |

A fast "no" is something the caller can act on: retry later, show a message, spread the import out.

## Follow-ups

- **L2.** Where do you get the real limits? *Expected:* The provider's published tier limits and its remaining-quota response headers, not guesses.
- **L3.** One tenant's import shouldn't block everyone else. How? *Expected:* Per-tenant quotas and fair queuing; bulk imports go to a lower-priority queue.
- **L3.** Why not just raise the provider tier? *Expected:* It may be right for steady load, but bursts still need a limiter and backpressure; a higher tier only moves the wall.

## Wrong answers

- "Use exponential backoff and it'll finish faster." It finishes at about the same time; backoff only reduces waste, and per-request backoff doesn't reduce it much.
- "Run more workers in parallel." More concurrency against the same limit means more 429s, not more throughput.
- "Queue everything and let callers wait." Unbounded queues turn a burst into minutes of waiting for everyone, and most of those requests time out anyway.
