# Incident Playbooks

> At 3 a.m. nobody reasons well. Decide now which signal means which incident, what the system does about it on its own, and what the human on call checks next.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** 13.05 · Cost control at scale; 13.06 · Model routing & fallbacks; Phase 12 · Audit logs
**Time:** ~35 minutes

## Learning Objectives

- Name the incident types that are specific to agents (provider failure, injection-driven exfiltration, a looping release, a slow tool) and the signal that reveals each.
- Build detectors that compare a recent window with a baseline, at the right level: run outcomes, tool calls, or spans.
- Write playbooks: severity, an automatic first action that's safe to take without a human, and a checklist for the person on call.
- Generate a postmortem draft from the incident timeline.

## The Problem

Agent incidents don't look like web-service incidents. Error rates can be normal while the agent emails customer data to an attacker, because each send "succeeded". A release can pass every health check while a third of its runs loop for 40 steps. And one symptom (slow runs) can have three different causes, each needing a different fix.

When something goes wrong at night, the person paged needs three things in the first five minutes: what kind of incident it is, what has already been done automatically, and what to check next. That's a playbook.

## The Concept

### Agent incident types

| Incident | Signal | Level | Safe automatic action |
|----------|--------|-------|-----------------------|
| Provider failing | Error rate ↑ (503s) | Model calls | Fail over to the fallback provider (Lesson 6) |
| Injection / exfiltration | External sends ↑ | Tool calls | Block the tool for external targets (Phase 12) |
| Bad release | p95 steps ↑, cost per run ↑ | Runs | Roll back to the previous release (Lesson 7) |
| Slow dependency | That tool's p95 latency ↑ | Spans | Enable a cache, or a fallback tool |
| Cost runaway | Spend or stopped-run share ↑ | Runs | Kill switch (Lesson 5) |

**Automatic actions must be reversible and safe to take wrongly.** Switching to a fallback, blocking an outbound channel and rolling back are all safe. Deleting data, emailing customers and refunding are not: those are for humans.

### Detect at the right level

The first version of this demo had a single *run latency* detector. When release r7 started looping, runs got slow, the latency detector fired, and its playbook enabled the search cache: the wrong fix for that cause. Worse, turning on the cache then hid the real slow-search incident later on. The detector now watches the *search tool's span latency*, which only the slow tool moves. Symptoms that many causes share (slow runs, high cost) are good for alerting a human, not for choosing an automatic fix.

### What a playbook holds

| Field | Example |
|-------|---------|
| Severity | SEV1: possible data exfiltration |
| Detector and threshold | More than 3× the baseline external sends in 5 minutes, and at least 3 |
| Automatic first action | Block email to external domains |
| Human checklist | Page security; pull traces; preserve audit logs; notify customers if data left |
| Exit condition | Detector clear, cause identified, follow-ups filed |

## Build It

```bash
cd code
python3 main.py
```

### Step 1: detectors against a baseline

```python
("search_latency", lambda c, b: f"search tool p95 {c['p95_search']:.1f}s (baseline {b['p95_search']:.1f}s)"
    if c["p95_search"] > 3 * b["p95_search"] else None),
```

Each detector compares the last 5 minutes with the first 15. A detector fires once, stays open while its condition holds, and closes when the condition clears.

### Step 2: the playbook acts

```python
"runaway_steps": {"severity": "SEV2", "title": "Agent runs looping after a release",
                  "auto": lambda sw: setattr(sw, "release", "r6") or "rolled back release r7 -> r6",
                  "human": ["Diff r6 and r7 (Lesson 7)", "Add the failing trajectories to the eval suite", ...]},
```

The actions flip *switches* that the simulated system reads: the provider, the email policy, the live release, the cache. That's the same shape as real feature flags.

### Output

Two simulated hours, with four injected incidents:

```text
  detector         sev   began detected clear  evidence -> automatic action
  provider_errors  SEV2     20       20    25  error rate 11% (baseline 0%) -> switched model traffic to the fallback provider
  external_email   SEV1     50       50    64  5 external email attempts in 5 min (baseline 0) -> blocked email to external domains (tool policy)
  runaway_steps    SEV2     80       80    85  p95 steps 29 (baseline 7), cost/run 0.095 -> rolled back release r7 -> r6
  search_latency   SEV3    105      105   110  search tool p95 4.7s (baseline 0.7s); run p95 21s -> enabled the read-only search result cache
```

Each incident was caught by its own detector and got its own fix. "Began" is only known because the incidents were injected. Real data is noisier, and real detection takes longer than the same-minute detection here.

The exfiltration detector stayed open until minute 64 even though sends were blocked at minute 50. The attack *attempts* continued until 59, and the detector counts attempts. That's deliberate: blocking the channel doesn't mean the attack stopped, and the human needs to know it's still going on.

The generated postmortem draft:

```text
# Postmortem draft: Possible prompt-injection exfiltration (SEV1)

## Timeline (minutes from start)
- 50: problem began (known here because it was injected; in real life, from the data)
- 50: detected by `external_email`: 5 external email attempts in 5 min (baseline 0)
- 50: automatic action: blocked email to external domains (tool policy)
- 64: detector back below threshold

Time to detect: 0 min. Time to first mitigation: 0 min (automatic). Detector clear after 14 min.

## Follow-ups (from the playbook)
- [ ] Page security
- [ ] Pull traces of affected runs; find the injected content (Phase 12)
...
```

### Run the tests

```bash
python3 -m unittest -v
```

One test checks that each injected incident fires *only* its own detector. That's the test that would have caught the first version.

## Use It

| Concern | Here | Production |
|---------|------|------------|
| Metrics and windows | `stats()` over 5-minute windows | Prometheus or Datadog queries on run, tool-call and span metrics (Phase 11 traces) |
| Detectors | Lambdas vs a baseline | Alert rules; anomaly detection on seasonal baselines |
| Automatic actions | Switches | Feature flags, gateway routing rules, deploy rollbacks |
| Paging and comms | Checklist | PagerDuty or Opsgenie, a status page, incident channels |
| Postmortems | Generated draft | A blameless postmortem template, reviewed in a meeting |

## Ship It

`outputs/skill-agent-incident-playbook.md` is a skill for writing and running agent incident playbooks: detectors per incident type, safe automatic actions, the on-call checklist, and the postmortem.

## Exercises

1. **Easy.** Add a cost-runaway playbook that uses Lesson 5's stopped-run share, with the kill switch as its automatic action.
2. **Medium.** Group correlated alerts: when `runaway_steps` is open, suppress a generic run-latency alert with "probably caused by runaway_steps", instead of paging twice.
3. **Medium.** Add a "detector clear for 10 minutes" rule before automatic actions are reversed: switch back to the primary provider, re-enable external email after review. Which ones should never reverse automatically?
4. **Hard.** Make the baseline seasonal: compare with the same hour last week instead of the first 15 minutes, and show a Monday-morning traffic spike that the fixed baseline misreads as an incident.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Playbook | "Runbook" | Severity, detector, automatic first action and human checklist for one incident type |
| Severity | "SEV1/2/3" | How bad it is, which sets who's paged and how fast |
| Time to detect | "TTD" | From the start of the problem to the alert |
| Time to mitigate | "TTM" | From the alert to the first action that limits the damage |
| Blameless postmortem | "Incident review" | A write-up of what happened and how to prevent it, focused on systems, not people |

## Further Reading

- [Google SRE Book, Managing incidents](https://sre.google/sre-book/managing-incidents/)
- [Google SRE Book, Postmortem culture](https://sre.google/sre-book/postmortem-culture/)
- [PagerDuty, Incident response documentation](https://response.pagerduty.com/)
- [OWASP, Top 10 for LLM applications](https://genai.owasp.org/llm-top-10/)
