---
name: agent-incident-playbook
description: >
  Write or run incident playbooks for an agent product: incident types (provider failure, injection
  or exfiltration, looping release, slow tool, cost runaway), detectors at the right level, safe
  automatic first actions, the on-call checklist, and a postmortem draft. Use when setting up on-call
  for an agent, or during and after an agent incident.
---

# Agent incident playbook

## Writing playbooks

For each incident type, fill in:

| Field | Guidance |
|-------|----------|
| Signal | The most specific one that exists: a tool-call or span metric beats run latency |
| Threshold | Relative to a baseline (×N) **and** an absolute floor, over a window |
| Severity | SEV1 if data may leave, money may move, or users are harmed |
| Automatic action | Only reversible, low-risk actions: failover, block an outbound channel, roll back, kill a version |
| Human checklist | Who to page, which traces and audit logs to pull, what to tell customers |
| Exit | Detector clear for N minutes, cause known, follow-ups filed |

Test every playbook: inject the incident (in staging or a simulation) and check that only its detector fires, and that the action helps.

## During an incident

1. State what's known: detector, evidence, actions already taken automatically.
2. Confirm or rule out the cause with traces (Phase 11) and audit logs (Phase 12).
3. Keep a timeline as you go: times, actions and their effect.
4. Don't reverse automatic mitigations until the cause is understood.

## After

Generate the postmortem draft from the timeline. Then fill in impact, root cause, why detection wasn't earlier, and what changes. Turn failing trajectories into eval tasks.
