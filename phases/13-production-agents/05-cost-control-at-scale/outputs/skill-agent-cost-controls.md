---
name: agent-cost-controls
description: >
  Design cost controls for an agent product: metering, per-run budgets, per-user and per-tenant
  quotas with alerts, a kill switch for bad releases, and cost-per-successful-task reporting. Use
  when launching an agent to many users, after a surprise bill, or when choosing plan limits.
---

# Agent cost controls

## Procedure

1. **Meter.** Record, for every model call: tenant, user, agent version, run id, model, input, cached input and output tokens, cost, and outcome. Use provider-reported usage.
2. **Choose limits for each level:**

   | Level | Limit | Action |
   |-------|-------|--------|
   | Run | Tokens or cost, sized at ~3× the p95 of good runs | Stop the run with reason `budget` |
   | User | Daily allowance | Refuse new runs; show when the quota resets |
   | Tenant | Monthly plan | Alert at 80%; at 100% refuse, or switch to a grace allowance |
   | Version | Share of recent runs hitting limits, or cost per success vs the previous version | Kill switch, with traffic falling back to the previous version |

3. **Decide what users see.** A refused run gets a clear reason and what to do next. Never a silent failure or a generic error.
4. **Report.** Spend, success rate and cost per successful task, by version and by tenant, every day.
5. **Test the limits.** Run a simulated bad release and confirm that each limit fires, and in what order.

## Rules

- Spend-rate alarms alone miss runaway behaviour when per-run caps hide it. Watch outcomes too.
- Admission checks happen before a run, so quotas can be overshot by one run. Size them knowing that.
- Every limit needs an owner, and a way to raise it quickly for a legitimate customer.
