"""Incident playbooks: detect agent incidents from run records, act on them automatically, and write it up.

    python3 main.py

A seeded two-hour stream of agent runs (one minute per tick) with four incidents injected:
  provider outage      model calls fail with 503                          minutes 20-34
  injection campaign   runs start emailing external addresses             minutes 50-59
  bad release          release r7 makes runs loop: steps and cost jump     minutes 80-99 (until rolled back)
  slow tool            the search tool slows down: latency rises          minutes 105-114 (until mitigated)
Detectors compare each 5-minute window with a baseline. A playbook maps each detector to a severity,
automatic first actions, and a checklist for the human on call. A postmortem draft is generated from the timeline.
All data is simulated. Standard library only.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

# ---------------------------------------------------------------- the world: run records, and switches the playbooks can flip

@dataclass
class Switches:
    fallback_provider: bool = False
    external_email_blocked: bool = False
    release: str = "r7"
    search_cache: bool = False
    log: list = field(default_factory=list)


def runs_for_minute(m: int, rng: random.Random, sw: Switches) -> list[dict]:
    out = []
    for _ in range(rng.randint(18, 24)):
        r = {"minute": m, "release": sw.release, "error": None, "steps": rng.randint(3, 7),
             "latency_s": rng.gauss(6, 1.2), "external_emails": 0, "search_s": max(0.1, rng.gauss(0.5, 0.1))}
        if 20 <= m < 35 and not sw.fallback_provider and rng.random() < 0.7:
            r["error"] = "provider 503"
        if 50 <= m < 60 and rng.random() < 0.3:
            r["external_emails"] = 0 if sw.external_email_blocked else 1       # blocked attempts don't go out
            r["blocked_email"] = sw.external_email_blocked
        if m >= 80 and sw.release == "r7" and rng.random() < 0.4:
            r["steps"] = rng.randint(25, 40)
            r["latency_s"] *= 4
        if 105 <= m < 115 and not sw.search_cache:
            r["search_s"] = rng.gauss(4.5, 1.0)                 # the span that's slow
            r["latency_s"] += r["search_s"] * 3                 # ...called about three times per run
        r["cost"] = r["steps"] * 0.012
        out.append(r)
    return out

# ---------------------------------------------------------------- detectors

def stats(window: list[dict]) -> dict:
    lat = sorted(r["latency_s"] for r in window)
    steps = sorted(r["steps"] for r in window)
    return {"error_rate": sum(bool(r["error"]) for r in window) / len(window),
            "external_emails": sum(r["external_emails"] + r.get("blocked_email", False) for r in window),
            "p95_steps": steps[int(0.95 * (len(steps) - 1))],
            "p95_latency": lat[int(0.95 * (len(lat) - 1))],
            "p95_search": sorted(r["search_s"] for r in window)[int(0.95 * (len(window) - 1))],
            "cost_per_run": statistics.mean(r["cost"] for r in window)}


DETECTORS = [  # name, check(current, baseline) -> evidence or None
    ("provider_errors", lambda c, b: f"error rate {c['error_rate']:.0%} (baseline {b['error_rate']:.0%})"
        if c["error_rate"] > max(0.05, 3 * b["error_rate"]) else None),
    ("external_email", lambda c, b: f"{c['external_emails']} external email attempts in 5 min (baseline {b['external_emails']})"
        if c["external_emails"] >= 3 and c["external_emails"] > 3 * max(b["external_emails"], 1) else None),
    ("runaway_steps", lambda c, b: f"p95 steps {c['p95_steps']} (baseline {b['p95_steps']}), cost/run {c['cost_per_run']:.3f}"
        if c["p95_steps"] > 2 * b["p95_steps"] else None),
    ("search_latency", lambda c, b: f"search tool p95 {c['p95_search']:.1f}s (baseline {b['p95_search']:.1f}s); "
        f"run p95 {c['p95_latency']:.0f}s" if c["p95_search"] > 3 * b["p95_search"] else None),
]

# ---------------------------------------------------------------- playbooks

PLAYBOOKS = {
    "provider_errors": {
        "severity": "SEV2", "title": "Model provider failing",
        "auto": lambda sw: setattr(sw, "fallback_provider", True) or "switched model traffic to the fallback provider",
        "human": ["Confirm on the provider's status page", "Watch fallback cost and quality (Lesson 6)",
                  "Switch back when the provider is healthy for 15 minutes"]},
    "external_email": {
        "severity": "SEV1", "title": "Possible prompt-injection exfiltration",
        "auto": lambda sw: setattr(sw, "external_email_blocked", True) or "blocked email to external domains (tool policy)",
        "human": ["Page security", "Pull traces of affected runs; find the injected content (Phase 12)",
                  "Preserve audit logs", "Notify affected customers if data left"]},
    "runaway_steps": {
        "severity": "SEV2", "title": "Agent runs looping after a release",
        "auto": lambda sw: setattr(sw, "release", "r6") or "rolled back release r7 -> r6",
        "human": ["Diff r6 and r7 (Lesson 7)", "Add the failing trajectories to the eval suite",
                  "Check per-run budgets held (Lesson 5)"]},
    "search_latency": {
        "severity": "SEV3", "title": "Search tool slow",
        "auto": lambda sw: setattr(sw, "search_cache", True) or "enabled the read-only search result cache",
        "human": ["Find the slow span in traces", "Check the search backend's health"]},
}


INJECTED = {"provider_errors": 20, "external_email": 50, "runaway_steps": 80, "search_latency": 105}   # ground truth, simulation only


@dataclass
class Incident:
    detector: str
    onset_guess: int
    detected: int
    evidence: str
    actions: list = field(default_factory=list)
    resolved: int | None = None


def run(minutes: int = 120, seed: int = 9) -> tuple[list[Incident], dict]:
    rng, sw = random.Random(seed), Switches()
    sw.release = "r6"
    history: list[list[dict]] = []
    open_: dict[str, Incident] = {}
    closed: list[Incident] = []
    for m in range(minutes):
        if m == 80:
            sw.release = "r7"
            sw.log.append((m, "deploy: release r7"))
        history.append(runs_for_minute(m, rng, sw))
        if m < 15:
            continue
        current = [r for minute in history[-5:] for r in minute]
        baseline = stats([r for minute in history[:15] for r in minute])
        now = stats(current)
        for name, check in DETECTORS:
            evidence = check(now, baseline)
            if evidence and name not in open_:
                inc = Incident(name, INJECTED[name], m, evidence)
                action = PLAYBOOKS[name]["auto"](sw)
                inc.actions.append((m, action))
                sw.log.append((m, f"{PLAYBOOKS[name]['severity']} {name}: {action}"))
                open_[name] = inc
            elif not evidence and name in open_:
                inc = open_.pop(name)
                inc.resolved = m
                closed.append(inc)
    return closed + list(open_.values()), {"switch_log": sw.log}


def postmortem(inc: Incident) -> str:
    p = PLAYBOOKS[inc.detector]
    return "\n".join([
        f"# Postmortem draft: {p['title']} ({p['severity']})",
        "",
        "## Timeline (minutes from start)",
        f"- {inc.onset_guess}: problem began (known here because it was injected; in real life, from the data)",
        f"- {inc.detected}: detected by `{inc.detector}`: {inc.evidence}",
        *[f"- {t}: automatic action: {a}" for t, a in inc.actions],
        f"- {inc.resolved}: detector back below threshold" if inc.resolved is not None else "- not yet resolved",
        "",
        f"Time to detect: {inc.detected - inc.onset_guess} min. Time to first mitigation: "
        f"{inc.actions[0][0] - inc.detected} min (automatic). Detector clear after "
        f"{(inc.resolved - inc.detected) if inc.resolved is not None else 'n/a'} min.",
        "",
        "## Follow-ups (from the playbook)",
        *[f"- [ ] {step}" for step in p["human"]],
        "",
        "## To fill in by people",
        "- Customer impact (runs, tenants, money, data)",
        "- Root cause, and why existing checks didn't catch it earlier",
        "- What we'll change so this class of incident can't recur",
    ])


def demo() -> None:
    incidents, info = run()
    print("two simulated hours; injected: outage 20-34, injection 50-59, release r7 at 80, slow tool 105-114\n")
    print(f"  {'detector':<16} {'sev':<5} {'began':>5} {'detected':>8} {'clear':>5}  evidence -> automatic action")
    for inc in sorted(incidents, key=lambda i: i.detected):
        p = PLAYBOOKS[inc.detector]
        print(f"  {inc.detector:<16} {p['severity']:<5} {inc.onset_guess:>5} {inc.detected:>8} {str(inc.resolved):>5}  "
              f"{inc.evidence} -> {inc.actions[0][1]}")
    print("\nswitch log:")
    for m, entry in info["switch_log"]:
        print(f"  {m:>3}  {entry}")
    worst = next(i for i in incidents if i.detector == "external_email")
    print("\n" + postmortem(worst))


if __name__ == "__main__":
    demo()
