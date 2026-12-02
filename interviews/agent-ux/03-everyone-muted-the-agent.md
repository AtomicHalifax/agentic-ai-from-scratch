# Everyone muted the background agent

> Your background agents run refactors, nightly dependency updates and weekly reports. They push a notification for every progress update, completion and retry. Within a week people muted them, and an approval waited from 9:20 until the end of the day. Separately, the agent tells the billing system "refund approved" by webhook. Design notifications for both people and machines.

**Level:** 2
**Type:** Design
**Time:** ~12 minutes
**Taught in:** 14-agent-ux/06-background-agents-notifications, 13-production-agents/03-queues-workers-long-jobs

## Short answer

Notify by state, not by event. Progress stays in the app only. `needs_input` pushes now, because someone is blocking the agent; in quiet hours, defer it unless there's a deadline today. `failed` pushes now, or defers to the morning in quiet hours. `done` goes into a digest sent after completions go quiet. Deduplicate on (run, state), because retries and at-least-once queues produce repeats. For machines, sign webhooks with an HMAC over the timestamp and the body. The receiver recomputes it with a constant-time compare, rejects old timestamps, and answers a duplicate event id with 200 without processing it again. The sender retries on 5xx with backoff and stops on 4xx.

## Full answer

### Which states notify

| State | Default | Why |
|-------|---------|-----|
| progress | In app only | Nobody needs to act |
| needs_input | Push now; quiet hours: defer unless due today | Someone is blocking the agent |
| failed | Push now; quiet hours: morning | Someone should look, rarely at midnight |
| done | Digest after a quiet period | Good news can wait and be grouped |

Too quiet and approvals rot; too loud and people mute, then miss the approval. One push at night, for the payment with a deadline today, is the right amount.

### Signed webhooks

| Receiver check | Stops |
|----------------|-------|
| HMAC over timestamp + body, constant-time compare | Forgery and tampering |
| Timestamp within a few minutes | Replays of captured requests |
| Seen event id → 200, don't process | Double processing on sender retries |
| 5xx → sender retries with backoff | Lost events during receiver outages |
| 4xx → sender stops | Retrying the unacceptable |

Sign the timestamp with the body, or an attacker can attach a fresh timestamp to an old signature. Answer duplicates with 200, not 400. If the first 2xx was lost in transit, a 400 on the retry looks like a failure to the sender.

## Follow-ups

- **L2.** Where do user preferences fit? *Expected:* Per-user channels, quiet hours and digest settings override defaults; `needs_input` with a deadline may still escalate.
- **L3.** The receiver is down for an hour. What happens? *Expected:* The sender retries with backoff, then dead-letters; the agent's run shows "waiting on delivery" rather than "done".
- **L3.** Why HMAC and not just HTTPS plus a secret URL? *Expected:* HTTPS protects transit, not who sent it; URLs leak in logs. A signature proves origin and integrity per message.

## Wrong answers

- "Let users configure everything." Defaults decide what most people experience; bad defaults get muted before anyone configures them.
- "Return 400 for duplicates so the sender knows." The sender treats it as failure even though the event was processed.
- "Verify the signature over the body only." A captured request can be replayed indefinitely.
