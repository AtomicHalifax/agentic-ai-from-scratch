"""Model routing & fallbacks: pick the cheapest model that will do, and keep working when a provider doesn't.

    python3 main.py

A seeded simulation: 300 requests over 10 simulated minutes. Provider A has a 3-minute outage and
occasional 429s; provider B is the backup. Models and numbers are made up, labelled as such:

  a-large   strong, slow, expensive       a-small   weaker, fast, cheap        b-large   backup, similar to a-large

Five strategies are compared on success, correct answers, latency (simulated ms) and cost (illustrative units):
  1. a-large only, no retries
  2. a-large with retries (backoff, honours Retry-After)
  3. + fallback to b-large, with a circuit breaker on each provider
  4. + routing: easy tasks to a-small first
  5. + cascade: if a-small's answer fails validation, escalate to a large model
Standard library only.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

MODELS = {   # name: (provider, cost per call, latency ms mean, P(correct | easy), P(correct | hard))
    "a-large": ("A", 1.00, 1800, 0.98, 0.93),
    "a-small": ("A", 0.08, 500, 0.96, 0.55),
    "b-large": ("B", 1.10, 2100, 0.97, 0.91),
}
OUTAGE = (180_000, 360_000)          # provider A returns 503 from minute 3 to minute 6 (simulated ms)


class CallError(Exception):
    def __init__(self, status: int, retry_after_ms: int = 0):
        super().__init__(f"HTTP {status}")
        self.status, self.retry_after_ms = status, retry_after_ms


@dataclass
class World:
    rng: random.Random
    now: int = 0                     # simulated milliseconds
    calls: int = 0
    cost: float = 0.0

    def call(self, model: str, hard: bool) -> bool:
        """One model call. Returns whether the answer is correct; raises CallError on failure."""
        provider, price, lat, p_easy, p_hard = MODELS[model]
        self.calls += 1
        if provider == "A" and OUTAGE[0] <= self.now < OUTAGE[1]:
            self.now += 300
            raise CallError(503)
        if provider == "A" and self.rng.random() < 0.06:
            self.now += 100
            raise CallError(429, retry_after_ms=1000)
        if self.rng.random() < 0.01:
            self.now += 10_000
            raise CallError(504)                                      # a timeout after 10 s
        self.now += int(self.rng.gauss(lat, lat * 0.2))
        self.cost += price
        return self.rng.random() < (p_hard if hard else p_easy)


@dataclass
class Breaker:
    """Open after 3 consecutive failures; stay open 30 s; then let one probe through (half-open)."""
    failures: int = 0
    open_until: int = -1
    trips: int = 0

    def allow(self, now: int) -> bool:
        return now >= self.open_until

    def record(self, ok: bool, now: int) -> None:
        if ok:
            self.failures = 0
            return
        self.failures += 1
        if self.failures >= 3:
            self.open_until, self.failures = now + 30_000, 0
            self.trips += 1


@dataclass
class Strategy:
    name: str
    retries: int = 0
    fallback: bool = False
    route: bool = False
    cascade: bool = False
    breakers: dict = field(default_factory=lambda: {"A": Breaker(), "B": Breaker()})

    def call_with_retries(self, w: World, model: str, hard: bool) -> bool | None:
        provider = MODELS[model][0]
        breaker = self.breakers[provider]
        for attempt in range(self.retries + 1):
            if self.fallback and not breaker.allow(w.now):
                return None                                           # breaker open: skip this provider fast
            try:
                ok = w.call(model, hard)
                breaker.record(True, w.now)
                return ok
            except CallError as e:
                breaker.record(False, w.now)
                if e.status in (400, 401, 403):
                    return None                                       # never retry these
                if attempt < self.retries:
                    w.now += max(e.retry_after_ms, 250 * 2 ** attempt)   # backoff, honouring Retry-After
        return None

    def handle(self, w: World, task: dict) -> tuple[str, bool]:
        """Returns (outcome, correct). outcome is the model that answered, or 'failed'."""
        hard = task["hard"]
        chain = ["a-large"] + (["b-large"] if self.fallback else [])
        if self.route and looks_easy(task):
            chain = ["a-small"] + chain
        for model in chain:
            ok = self.call_with_retries(w, model, hard)
            if ok is None:
                continue                                              # this model failed: next in the chain
            if model == "a-small" and self.cascade and not validate(w, ok):
                continue                                              # answer looks wrong: escalate
            return model, ok
        return "failed", False


def looks_easy(task: dict) -> bool:
    """A cheap router: short tasks without risky words go to the small model. It's wrong sometimes."""
    risky = any(word in task["text"] for word in ("refund", "contract", "legal", "migrate"))
    return len(task["text"]) < 60 and not risky


def validate(w: World, correct: bool) -> bool:
    """A check on the small model's answer (schema, citations, a self-consistency vote).
    Catches 75% of wrong answers; passes every correct one."""
    return True if correct else w.rng.random() > 0.75


def make_tasks(rng: random.Random, n: int = 300) -> list[dict]:
    easy = ["What's the status of order 1042?", "Translate 'thank you' to Spanish.", "When does the store open?",
            "Summarise this one-line ticket.", "What's our return window?"]
    hard = ["Draft a refund decision for order 991 under the damaged-goods policy, citing the clause.",
            "Plan how to migrate the billing tables without downtime and list the risks.",
            "Compare these two contract clauses and say which one exposes us to liability."]
    tasks = []
    for i in range(n):
        is_hard = rng.random() < 0.35
        text = rng.choice(hard if is_hard else easy)
        if not is_hard and rng.random() < 0.1:
            text += " Also check whether the attached spreadsheet totals match."   # easy-looking, actually hard
            is_hard = True
        tasks.append({"id": i, "text": text, "hard": is_hard, "at": i * 2000})
    return tasks


def simulate(strategy: Strategy, seed: int = 11) -> dict:
    rng = random.Random(seed)
    tasks = make_tasks(random.Random(3))
    w = World(rng)
    latencies, outcomes, correct = [], [], 0
    for t in tasks:
        w.now = max(w.now, t["at"])                    # requests arrive over 10 minutes
        start = w.now
        outcome, ok = strategy.handle(w, t)
        latencies.append(w.now - start)
        outcomes.append(outcome)
        correct += ok
    q = statistics.quantiles(latencies, n=20)
    return {"name": strategy.name, "success": sum(o != "failed" for o in outcomes) / len(tasks),
            "correct": correct / len(tasks), "p50": statistics.median(latencies), "p95": q[18],
            "cost": w.cost, "calls": w.calls, "mix": {m: outcomes.count(m) for m in sorted(set(outcomes))},
            "trips": {p: b.trips for p, b in strategy.breakers.items()}}


STRATEGIES = [
    Strategy("1 a-large only"),
    Strategy("2 + retries", retries=2),
    Strategy("3 + fallback, breaker", retries=2, fallback=True),
    Strategy("4 + route easy to small", retries=2, fallback=True, route=True),
    Strategy("5 + cascade on bad answer", retries=2, fallback=True, route=True, cascade=True),
]


def demo() -> None:
    print("300 requests, 10 simulated minutes, provider A down from 3:00 to 6:00 (all numbers simulated)\n")
    print(f"  {'strategy':<27} {'success':>7} {'correct':>7} {'p50 ms':>7} {'p95 ms':>7} {'cost':>7} {'calls':>5}  answered by")
    for s in STRATEGIES:
        r = simulate(s)
        mix = ", ".join(f"{k} {v}" for k, v in r["mix"].items())
        print(f"  {r['name']:<27} {r['success']:>7.0%} {r['correct']:>7.0%} {r['p50']:>7.0f} {r['p95']:>7.0f} "
              f"{r['cost']:>7.1f} {r['calls']:>5}  {mix}")
    r = simulate(STRATEGIES[2])
    print(f"\n  circuit breaker trips in strategy 3: {r['trips']}")


if __name__ == "__main__":
    demo()
