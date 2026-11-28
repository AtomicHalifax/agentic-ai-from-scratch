---
name: agent-notification-policy
description: >
  Design how a background agent notifies people and other systems: the run-state table, channels,
  quiet hours and deadline exceptions, digests, deduplication, escalation, and signed webhooks with
  replay protection. Use when launching background or scheduled agents, or when users either miss
  approvals or mute the agent.
---

# Agent notification policy

## Procedure

1. **List run states,** and for each decide: notify or not, the channel, urgency, and whether it can wait for a digest or the morning.

   | State | Notify? | Channel | In quiet hours | Grouping |
   |-------|---------|---------|----------------|----------|

2. **Exceptions.** Which events justify waking someone (deadlines today, security, money above a threshold)? Write them down explicitly.
3. **Deduplicate** on (run, state). Queues and retries will repeat events.
4. **Escalation.** For unanswered approvals: who's next, after how long, and how that's recorded.
5. **Webhooks to systems:**
   - Sign HMAC-SHA256 over the timestamp and the body.
   - Send an event id.
   - Retry 5xx with backoff, and don't retry 4xx.
   - The receiver verifies with a constant-time compare, enforces a timestamp tolerance, and acknowledges duplicates with 2xx without reprocessing.
   - Plan secret rotation.
6. **Measure:**
   - notifications per user per day;
   - time from `needs_input` to response;
   - mute or unsubscribe rate;
   - approvals that missed their deadline.

## Rules

- Progress is never a push notification.
- If users mute the agent, the policy is wrong, not the users.
