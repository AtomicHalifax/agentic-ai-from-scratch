"""Prompt caching & latency: lay out prompts so the provider can reuse work, and stop waiting in series.

    python3 main.py

Part 1 runs one 8-step agent task against a SIMULATED provider with automatic prefix caching, modelled on
how hosted APIs describe it: the longest previously-seen prefix is reused, in 128-token blocks, once the
prompt reaches 1,024 tokens. Cached input costs 10% of normal input, and time-to-first-token grows with the
uncached part. Prices and latencies are made-up units, not any provider's real numbers. The point is the
relative difference between three prompt layouts.

Part 2 measures real wall-clock time for independent tool calls run in series vs in parallel.
Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

BLOCK, MIN_CACHEABLE = 128, 1024
PRICE_INPUT, PRICE_CACHED, PRICE_OUTPUT = 1.0, 0.1, 4.0        # units per 1,000 tokens (illustrative)
TTFT_BASE_MS, TTFT_PER_1K_UNCACHED_MS = 150, 120               # illustrative


def tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class CallStats:
    prompt_tokens: int
    cached_tokens: int
    ttft_ms: float
    cost: float


class SimulatedProvider:
    """Remembers prefixes of earlier prompts (as hashes of whole 128-token blocks)."""

    def __init__(self):
        self.seen: set[str] = set()

    def call(self, prompt: str, output_tokens: int = 60) -> CallStats:
        toks = tokens(prompt)
        cached = 0
        if toks >= MIN_CACHEABLE:
            chars_per_block = BLOCK * 4
            for n in range(1, toks // BLOCK + 1):               # longest seen prefix, block by block
                if self._key(prompt[: n * chars_per_block]) in self.seen:
                    cached = n * BLOCK
                else:
                    break
            for n in range(1, toks // BLOCK + 1):
                self.seen.add(self._key(prompt[: n * chars_per_block]))
        uncached = toks - cached
        cost = (uncached * PRICE_INPUT + cached * PRICE_CACHED + output_tokens * PRICE_OUTPUT) / 1000
        ttft = TTFT_BASE_MS + uncached / 1000 * TTFT_PER_1K_UNCACHED_MS
        return CallStats(toks, cached, ttft, cost)

    @staticmethod
    def _key(prefix: str) -> str:
        return hashlib.sha256(prefix.encode()).hexdigest()

# ---------------------------------------------------------------- the agent's prompt, three ways

SYSTEM = ("You are the support agent for Northwind Outdoor. Follow the refund policy exactly. " * 40).strip()
TOOLS = {name: {"description": f"{name} tool. " + "Detailed usage notes. " * 30,
                "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}}}
         for name in ("lookup_order", "refund", "email_customer", "search_kb", "escalate")}


def history_for(step: int) -> list[dict]:
    msgs = [{"role": "user", "content": "Order 991 arrived broken, I want my money back."}]
    for i in range(step):
        msgs.append({"role": "assistant", "content": f"calling tool {i}"})
        msgs.append({"role": "tool", "content": f"result {i}: " + "order details and notes. " * 25})
    return msgs


def render(layout: str, step: int, rng: random.Random) -> str:
    now = f"Current time: 2026-11-28T10:{step:02d}:{rng.randint(0, 59):02d}Z"
    hist = history_for(step)
    if layout == "timestamp first":           # a dynamic value at the very top: every prefix is new
        parts = [now, SYSTEM, json.dumps(TOOLS, sort_keys=True), json.dumps(hist)]
    elif layout == "unstable tool order":     # e.g. tools collected from a set or a plugin scan
        names = list(TOOLS)
        rng.shuffle(names)
        parts = [SYSTEM, json.dumps({n: TOOLS[n] for n in names}), json.dumps(hist), now]
    else:                                     # stable first, dynamic last
        parts = [SYSTEM, json.dumps(TOOLS, sort_keys=True), json.dumps(hist), now]
    return "\n\n".join(parts)


def part1() -> None:
    print("PART 1: one 8-step agent run, three prompt layouts (simulated provider, illustrative units)\n")
    print(f"  {'layout':<22} {'prompt tok':>10} {'cached tok':>10} {'hit rate':>8} {'cost':>7} {'sum TTFT':>9}")
    for layout in ("timestamp first", "unstable tool order", "stable prefix"):
        provider, rng = SimulatedProvider(), random.Random(1)
        calls = [provider.call(render(layout, step, rng)) for step in range(8)]
        p, c = sum(x.prompt_tokens for x in calls), sum(x.cached_tokens for x in calls)
        print(f"  {layout:<22} {p:>10,} {c:>10,} {c / p:>8.0%} {sum(x.cost for x in calls):>7.2f} "
              f"{sum(x.ttft_ms for x in calls):>7.0f}ms")
    provider, rng = SimulatedProvider(), random.Random(1)
    for step in range(6):
        provider.call(render("stable prefix", step, rng))
    edited = render("stable prefix", 6, rng).replace("result 0:", "result 0 [redacted]:")
    s = provider.call(edited)
    print(f"\n  editing one early tool result at step 7 (e.g. redaction or compaction): cached {s.cached_tokens:,} "
          f"of {s.prompt_tokens:,} tokens; everything after the edit is a miss")


def tool(name: str, seconds: float) -> str:
    time.sleep(seconds)
    return f"{name} done"


def part2() -> None:
    print("\nPART 2: three independent tool calls the model asked for in one turn (real time)\n")
    calls = [("lookup_order", 0.30), ("search_kb", 0.45), ("get_shipping_status", 0.25)]
    t0 = time.perf_counter()
    for name, sec in calls:
        tool(name, sec)
    serial = time.perf_counter() - t0
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        list(pool.map(lambda c: tool(*c), calls))
    parallel = time.perf_counter() - t0
    print(f"  in series:   {serial:.2f}s  (the sum)")
    print(f"  in parallel: {parallel:.2f}s  (the slowest one)")
    cache: dict[str, tuple[float, str]] = {}

    def cached_tool(name: str, seconds: float, ttl: float = 60.0) -> str:
        hit = cache.get(name)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        out = tool(name, seconds)
        cache[name] = (time.time(), out)
        return out
    t0 = time.perf_counter()
    cached_tool("search_kb", 0.45)
    first = time.perf_counter() - t0
    t0 = time.perf_counter()
    cached_tool("search_kb", 0.45)
    again = time.perf_counter() - t0
    print(f"  read-only result cache: first call {first:.2f}s, repeat within TTL {again * 1000:.2f}ms")


if __name__ == "__main__":
    part1()
    part2()
