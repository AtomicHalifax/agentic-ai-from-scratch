# Paged at night for an agent incident

> You're setting up on-call for a fleet of production agents. Error rates look normal during most of their worst incidents: an agent emailing data to an attacker "succeeds", and a looping release passes health checks. Design detection, automatic first actions and playbooks.

**Level:** 4
**Type:** Design
**Time:** ~20 minutes
**Taught in:** 13-production-agents/10-incident-playbooks, 13-production-agents/05-cost-control-at-scale, 11-evaluation-and-observability/06-tracing-with-opentelemetry

## Short answer

Agent incidents don't show up as errors, so detect them at the level where each cause shows. Provider failure shows in model-call errors. Exfiltration shows in external sends from tool calls. A bad release shows in steps and cost per run. A slow dependency shows in that tool's span latency. A cost runaway shows in spend. Compare each signal with a baseline. Each playbook has a severity, a detector, an automatic first action that's reversible and safe to take wrongly, a human checklist and an exit condition. Safe actions are failing over, blocking an outbound channel, rolling back a release, enabling a cache, or a kill switch. Deleting data, emailing customers and refunding are for humans. Shared symptoms like "runs are slow" should page a human, never trigger an automatic fix.

## Full answer

### Incidents and signals

| Incident | Signal | Level | Safe automatic action |
|----------|--------|-------|-----------------------|
| Provider failing | 503s ↑ | Model calls | Fail over |
| Injection / exfiltration | External sends ↑ | Tool calls | Block the tool for external targets |
| Bad release | p95 steps ↑, cost per run ↑ | Runs | Roll back the release |
| Slow dependency | That tool's p95 ↑ | Spans | Cache or fallback tool |
| Cost runaway | Spend or stopped-run share ↑ | Runs | Kill switch |

### Why level matters

A single "run latency" detector fires for a looping release and for a slow search tool alike. If its playbook enables the search cache, it applies the wrong fix for the loop, and the cache then hides the real slow-search incident later. Detect each cause on its own signal, and test that each injected incident fires only its own detector.

### A playbook

| Field | Example |
|-------|---------|
| Severity | SEV1: possible data exfiltration |
| Detector | > 3× baseline external sends in 5 minutes, and at least 3 |
| Automatic action | Block email to external domains |
| Human checklist | Page security; pull traces; preserve audit logs; notify customers if data left |
| Exit | Detector clear, cause identified, follow-ups filed |

Keep detectors open while the *attempts* continue, even after the channel is blocked. Blocking doesn't mean the attack stopped.

### Prerequisites

Traces with run, model-call, tool-call and span levels. Switches the system reads at runtime: provider, release pointer, outbound policy, caches, kill switch. A timeline for each incident, which also drafts the postmortem.

## Follow-ups

- **L3.** Why must automatic actions be safe to take wrongly? *Expected:* Detectors will have false positives; a wrong failover or rollback is cheap, a wrong mass email or refund is not.
- **L4.** How do you test playbooks before a real incident? *Expected:* Inject incidents in staging or simulation (game days) and check that each fires the right detector and only that one.
- **L4.** Real data is seasonal and noisy. How do detectors cope? *Expected:* Baselines by time of day and week, minimum counts, anomaly detection; accept slower detection over flapping alerts.

## Wrong answers

- "Alert on error rate and latency like any service." Exfiltration and loops can have normal error rates.
- "Let an agent diagnose and fix incidents automatically." Automatic actions must be pre-approved, reversible switches; diagnosis can assist the human.
- "One detector for slow runs, with an automatic fix." Many causes share that symptom; a single fix will be wrong for most of them.
