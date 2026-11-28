"""Cost control at scale: meter every call, enforce budgets at four levels, and catch a runaway release.

    python3 main.py

A seeded simulation of one day of agent traffic from three customers. Prices are illustrative units
per million tokens, not any provider's real price list. At 14:00 a new agent version ships with a bug that
makes some runs loop. Four limits act on the traffic:

  run       a hard token budget per run: a looping run is stopped, not billed forever
  user      a daily quota per user: one heavy user can't use up the tenant's budget
  tenant    a monthly budget per customer, with an alert at 80% and a stop at 100%
  version   a kill switch per agent version, tripped when too many recent runs hit the run budget
Standard library only.
"""
from __future__ import annotations

import random
from collections import defaultdict, deque
from dataclasses import dataclass, field

PRICES = {"large": (3.0, 15.0), "small": (0.25, 1.25)}       # (input, output) units per 1M tokens, illustrative


def cost(model: str, inp: int, out: int) -> float:
    pi, po = PRICES[model]
    return (inp * pi + out * po) / 1_000_000


@dataclass
class Limits:
    run_tokens: int = 60_000
    user_daily: float = 1.5
    tenant_monthly: dict = field(default_factory=lambda: {"acme": 260.0, "globex": 100.0, "initech": 30.0})
    tenant_spent_so_far: dict = field(default_factory=lambda: {"acme": 200.0, "globex": 60.0, "initech": 28.5})
    version_window_runs: int = 20         # look at a version's last 20 runs
    version_max_stopped: float = 0.25     # trip if more than 25% of them were stopped by a limit


class Meter:
    def __init__(self, limits: Limits):
        self.lim = limits
        self.user_day = defaultdict(float)
        self.tenant = dict(limits.tenant_spent_so_far)
        self.version_recent: dict[str, deque] = defaultdict(deque)
        self.killed: dict[str, int] = {}
        self.alerts: list[str] = []
        self.rows: list[dict] = []

    def admit(self, t: int, tenant: str, user: str, version: str) -> str | None:
        """Checked before a run starts. Returns which limit refused it, or None."""
        if version in self.killed:
            return "version kill switch"
        if self.tenant[tenant] >= self.lim.tenant_monthly[tenant]:
            return f"tenant budget ({tenant})"
        if self.user_day[user] >= self.lim.user_daily:
            return f"user daily quota ({user})"
        return None

    def charge(self, t: int, tenant: str, user: str, version: str, amount: float, outcome: str) -> None:
        before = self.tenant[tenant] / self.lim.tenant_monthly[tenant]
        self.user_day[user] += amount
        self.tenant[tenant] += amount
        after = self.tenant[tenant] / self.lim.tenant_monthly[tenant]
        if before < 0.8 <= after:
            self.alerts.append(f"{clock(t)} ALERT tenant {tenant} passed 80% of its monthly budget")
        if before < 1.0 <= after:
            self.alerts.append(f"{clock(t)} STOP  tenant {tenant} reached 100%: new runs refused")
        q = self.version_recent[version]
        q.append(outcome.startswith("stopped"))
        if len(q) > self.lim.version_window_runs:
            q.popleft()
        share = sum(q) / len(q)
        if len(q) >= 10 and share > self.lim.version_max_stopped and version not in self.killed:
            self.killed[version] = t
            self.alerts.append(f"{clock(t)} KILL  version {version}: {sum(q)} of its last {len(q)} runs hit a limit "
                               f"({share:.0%} > {self.lim.version_max_stopped:.0%}); traffic falls back to the previous version")


def clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def simulate_run(rng: random.Random, version: str, lim: Limits) -> tuple[int, int, int, str]:
    """One agent run: steps of (input grows each step, ~150 output). Returns tokens, steps and outcome."""
    looping = version == "v2" and rng.random() < 0.35            # the bug: some runs never converge
    max_steps = 40 if looping else rng.randint(2, 7)
    inp = out = 0
    for step in range(1, max_steps + 1):
        step_in = 2_500 + step * 900
        if inp + out + step_in + 150 > lim.run_tokens:
            return inp, out, step - 1, "stopped: run budget"
        inp, out = inp + step_in, out + 150
    return inp, out, max_steps, ("stopped: max steps" if looping else "succeeded")


def demo() -> None:
    rng, lim = random.Random(42), Limits()
    meter = Meter(lim)
    users = {"acme": [f"acme-u{i}" for i in range(12)], "globex": [f"globex-u{i}" for i in range(5)],
             "initech": ["initech-u0", "initech-u1"]}
    weights = {"acme": 6, "globex": 3, "initech": 2}
    refused = defaultdict(int)
    for minute in range(8 * 60, 20 * 60, 2):                       # 08:00 to 20:00, a run every 2 minutes
        tenant = rng.choices(list(weights), list(weights.values()))[0]
        user = rng.choice(users[tenant]) if rng.random() > 0.15 else users[tenant][0]   # one heavy user per tenant
        version = "v2" if minute >= 14 * 60 else "v1"
        if version in meter.killed:
            version = "v1"                                          # the fallback after the kill switch
        reason = meter.admit(minute, tenant, user, version)
        if reason:
            refused[reason] += 1
            meter.rows.append({"t": minute, "tenant": tenant, "user": user, "version": version, "cost": 0,
                               "outcome": "refused: " + reason, "steps": 0})
            continue
        model = "small" if rng.random() < 0.3 else "large"
        inp, out, steps, outcome = simulate_run(rng, version, lim)
        c = cost(model, inp, out)
        meter.charge(minute, tenant, user, version, c, outcome)
        meter.rows.append({"t": minute, "tenant": tenant, "user": user, "version": version, "cost": c,
                           "outcome": outcome, "steps": steps, "model": model})

    rows = meter.rows
    ran = [r for r in rows if not r["outcome"].startswith("refused")]
    ok = [r for r in ran if r["outcome"] == "succeeded"]
    total = sum(r["cost"] for r in ran)
    print(f"one day: {len(rows)} run requests, {len(ran)} ran, {len(rows) - len(ran)} refused, "
          f"{len(ok)} succeeded, spend {total:.2f} units\n")
    print("events:")
    for a in meter.alerts:
        print(f"  {a}")
    print("\nspend by version:")
    for v in ("v1", "v2"):
        vr = [r for r in ran if r["version"] == v]
        vok = [r for r in vr if r["outcome"] == "succeeded"]
        stopped = sum(r["outcome"].startswith("stopped") for r in vr)
        print(f"  {v}: {len(vr)} runs, {sum(r['cost'] for r in vr):.3f} spent, {stopped} stopped by limits, "
              f"cost per successful task {sum(r['cost'] for r in vr) / max(len(vok), 1):.4f}")
    print("\nspend by tenant (month to date / budget):")
    for t in lim.tenant_monthly:
        print(f"  {t:<8} {meter.tenant[t]:7.2f} / {lim.tenant_monthly[t]:.0f}  ({meter.tenant[t] / lim.tenant_monthly[t]:.0%})")
    heavy = max(meter.user_day, key=meter.user_day.get)
    print(f"\nheaviest user today: {heavy} at {meter.user_day[heavy]:.3f} (daily quota {lim.user_daily})")
    print("refusals:", dict(sorted(refused.items())))
    top = sorted(ran, key=lambda r: -r["cost"])[:3]
    print("most expensive runs:", ", ".join(f"{clock(r['t'])} {r['version']} {r['steps']} steps {r['cost']:.3f} ({r['outcome']})" for r in top))


if __name__ == "__main__":
    demo()
