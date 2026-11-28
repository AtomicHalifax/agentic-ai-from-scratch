"""Rate limits & backpressure: respect the provider's limits, and push back on your own callers in time.

    python3 main.py

A discrete-time simulation (100 ms ticks, all numbers simulated). A provider allows 60 requests and 40,000
tokens per minute, and answers 429 with Retry-After beyond that. 300 agent model calls arrive in a burst over
the first 30 seconds. Four client strategies:

  naive          send everything at once; on 429, retry on the next tick
  backoff        on 429, wait Retry-After (+ jitter) before that request retries
  token bucket   a client-side limiter matching the provider's RPM and TPM: almost no 429s
  adaptive       limits unknown: AIMD concurrency (add 1 on success, halve on 429)

Then the same burst against a bounded vs an unbounded queue in front of the agent: with a bound, excess
callers get an immediate 429 + Retry-After from *us* instead of waiting minutes.
Standard library only.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

TICK = 0.1


class Bucket:
    """A token bucket: capacity C, refilled at C per 60 s. take(n) succeeds if n tokens are available."""

    def __init__(self, per_minute: float):
        self.capacity = self.level = per_minute
        self.rate = per_minute / 60

    def refill(self, dt: float) -> None:
        self.level = min(self.capacity, self.level + self.rate * dt)

    def can(self, n: float) -> bool:
        return self.level >= n

    def take(self, n: float) -> None:
        self.level -= n

    def wait_for(self, n: float) -> float:
        return max(0.0, (n - self.level) / self.rate)


class Provider:
    def __init__(self, rpm=60, tpm=40_000):
        self.req, self.tok = Bucket(rpm), Bucket(tpm)
        self.calls = self.rejected = 0

    def tick(self) -> None:
        self.req.refill(TICK)
        self.tok.refill(TICK)

    def call(self, tokens: int) -> float | None:
        """None = accepted. Otherwise a 429 with the Retry-After in seconds."""
        self.calls += 1
        if self.req.can(1) and self.tok.can(tokens):
            self.req.take(1)
            self.tok.take(tokens)
            return None
        self.rejected += 1
        return round(max(self.req.wait_for(1), self.tok.wait_for(tokens)), 1) + 0.1


@dataclass
class Req:
    id: int
    tokens: int
    arrived: float
    not_before: float = 0.0
    done_at: float | None = None
    rejected_by_us: bool = False


@dataclass
class Result:
    name: str
    done: int = 0
    calls: int = 0
    r429: int = 0
    shed: int = 0
    waits: list = field(default_factory=list)
    finished_at: float = 0.0


def workload(seed: int = 5, n: int = 300) -> list[Req]:
    rng = random.Random(seed)
    return [Req(i, rng.randint(300, 900), arrived=round(rng.uniform(0, 30), 1)) for i in range(n)]


def simulate(strategy: str, max_queue: int | None = None, horizon: float = 900.0, seed: int = 5) -> Result:
    rng = random.Random(seed + 1)
    provider, reqs = Provider(), workload(seed)
    rpm_bucket, tpm_bucket = Bucket(60), Bucket(40_000)        # the client-side limiter (strategy 3)
    concurrency, in_flight = 2.0, []                            # AIMD state (strategy 4)
    queue: list[Req] = []
    res = Result(strategy + (f", queue≤{max_queue}" if max_queue else ""))
    t, pending = 0.0, sorted(reqs, key=lambda r: r.arrived)
    while t < horizon and (pending or queue or in_flight):
        while pending and pending[0].arrived <= t:              # arrivals
            r = pending.pop(0)
            if max_queue is not None and len(queue) >= max_queue:
                r.rejected_by_us = True                         # backpressure: tell the caller now
                res.shed += 1
            else:
                queue.append(r)
        provider.tick()
        rpm_bucket.refill(TICK)
        tpm_bucket.refill(TICK)
        in_flight = [x for x in in_flight if x > t]             # each call takes 2 s once accepted
        for r in list(queue):
            if r.not_before > t:
                continue
            if strategy == "token bucket":
                if not (rpm_bucket.can(1) and tpm_bucket.can(r.tokens)):
                    break                                       # FIFO: wait for capacity, don't skip ahead
                rpm_bucket.take(1)
                tpm_bucket.take(r.tokens)
            if strategy == "adaptive" and len(in_flight) >= int(concurrency):
                break
            retry_after = provider.call(r.tokens)
            res.calls += 1
            if retry_after is None:
                queue.remove(r)
                r.done_at = t + 2.0
                in_flight.append(r.done_at)
                res.done += 1
                res.waits.append(r.done_at - r.arrived)
                concurrency = min(concurrency + 1 / max(concurrency, 1), 50)   # additive increase
                continue
            res.r429 += 1
            if strategy == "naive":
                r.not_before = t + TICK
            elif strategy in ("backoff", "token bucket"):
                r.not_before = t + retry_after * rng.uniform(1.0, 1.3)
            elif strategy == "adaptive":
                concurrency = max(1.0, concurrency / 2)                       # multiplicative decrease
                r.not_before = t + retry_after
                break
        t = round(t + TICK, 1)
    res.finished_at = t
    return res


def row(r: Result) -> str:
    p50 = statistics.median(r.waits) if r.waits else 0
    p95 = statistics.quantiles(r.waits, n=20)[18] if len(r.waits) > 1 else 0
    return (f"  {r.name:<24} {r.done:>4} {r.calls:>6} {r.r429:>6} {r.shed:>5} {p50:>7.1f}s {p95:>7.1f}s "
            f"{r.finished_at:>7.1f}s")


def demo() -> None:
    reqs = workload()
    total_tokens = sum(r.tokens for r in reqs)
    print(f"300 model calls ({total_tokens:,} tokens) arriving in the first 30 s; provider allows 60 req/min "
          f"and 40,000 tokens/min (simulated)\n")
    print(f"  {'strategy':<24} {'done':>4} {'calls':>6} {'429s':>6} {'shed':>5} {'p50 wait':>8} {'p95 wait':>8} {'all done':>8}")
    for s in ("naive", "backoff", "token bucket", "adaptive"):
        print(row(simulate(s)))
    by_req = (300 - 60) / 60 * 60                       # the buckets start full: 60 requests at once, then 1/s
    by_tok = (total_tokens - 40_000) / 40_000 * 60
    print(f"\n  lower bound from the limits: requests {by_req:.0f}s, tokens {by_tok:.0f}s after the burst starts "
          f"(starting with full buckets), so ~{max(by_req, by_tok):.0f}s whatever the client does\n")
    print("backpressure: the same burst with a bounded queue in front (token bucket client)\n")
    print(f"  {'strategy':<24} {'done':>4} {'calls':>6} {'429s':>6} {'shed':>5} {'p50 wait':>8} {'p95 wait':>8} {'all done':>8}")
    for q in (None, 60, 20):
        print(row(simulate("token bucket", max_queue=q)))


if __name__ == "__main__":
    demo()
