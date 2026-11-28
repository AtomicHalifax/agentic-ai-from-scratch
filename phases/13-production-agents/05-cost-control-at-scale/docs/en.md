# Cost Control at Scale

> One looping agent costs a few cents. A looping release costs whatever it can reach before someone notices. Put limits at every level, and make the last one automatic.

**Type:** Build
**Languages:** Python 3.10+ (stdlib only)
**Prerequisites:** 13.01 · From notebook to service; Phase 3 · Cost and step budgets
**Time:** ~40 minutes

## Learning Objectives

- Meter every model call and attribute it to a run, user, customer (tenant) and agent version.
- Enforce budgets at four levels: per run, per user per day, per tenant per month (alert at 80%, stop at 100%), and per agent version.
- Detect a bad release from its behaviour (runs hitting limits) and switch it off automatically.
- Report cost per successful task, the number that tells you whether a change made the product cheaper or just made it fail cheaply.

## The Problem

At 14:00 a new agent version ships. It's fine on most tasks, but on about a third of them it loops: search, read, search again. Each run that loops makes 40 model calls with a growing prompt. Nobody notices until finance asks why the bill jumped.

Rate limits (Lesson 9) protect the provider, and dashboards show the damage afterwards. What you need is a set of limits that act while it's happening, each catching a different failure:

| Failure | Caught by |
|---------|-----------|
| One run loops | Per-run token budget |
| One user (or script) hammers the service | Per-user daily quota |
| One customer's usage outgrows their plan | Per-tenant monthly budget, with an alert first |
| One release makes runs expensive | Per-version kill switch |

## The Concept

### Admit, then charge

```text
request ──▶ admit?  (version killed? tenant over budget? user over quota?)  ──▶ refuse with a reason
              │
              ▼
           run, with a per-run token budget  ──▶ charge(tenant, user, version, cost, outcome)
                                                    └─▶ update alerts, quotas, version health
```

Admission is checked *before* a run starts, so a run already in progress can take a user slightly over their quota. That's usually the right trade-off: stopping a run halfway is worse than overshooting by one run. Note it in the docs for your plans and pricing.

### Kill on behaviour, not just spend

The first version of the kill switch tripped on spend per 30 minutes, and it never fired on the bad release. Per-run budgets capped each looping run, and the traffic was lighter that afternoon, so v2's spend rate looked normal. What was abnormal was that runs kept hitting limits. The switch now watches the share of a version's last 20 runs that were stopped by a limit, and trips above 25% (once there are at least 10 runs).

### The metric that matters

**Cost per successful task** = spend ÷ tasks that succeeded. A change that halves the cost per run but doubles the failure rate shows up here and not in total spend.

## Build It

```bash
cd code
python3 main.py
```

### Step 1: price and meter

```python
PRICES = {"large": (3.0, 15.0), "small": (0.25, 1.25)}   # units per 1M tokens (input, output), illustrative

def cost(model, inp, out):
    pi, po = PRICES[model]
    return (inp * pi + out * po) / 1_000_000
```

Use the provider's reported usage (input, cached input, output) per call, not estimates, when you have it.

### Step 2: limits

```python
def admit(self, t, tenant, user, version):
    if version in self.killed:                                  return "version kill switch"
    if self.tenant[tenant] >= self.lim.tenant_monthly[tenant]:  return f"tenant budget ({tenant})"
    if self.user_day[user] >= self.lim.user_daily:              return f"user daily quota ({user})"
```

`charge()` raises the 80% alert and the 100% stop once each, and updates the version's health window.

### Output

A seeded day, 08:00 to 20:00, one run request every two minutes, v2 shipping at 14:00:

```text
one day: 360 run requests, 297 ran, 63 refused, 290 succeeded, spend 18.34 units

events:
  12:34 STOP  tenant initech reached 100%: new runs refused
  15:16 KILL  version v2: 6 of its last 20 runs hit a limit (30% > 25%); traffic falls back to the previous version
  16:02 ALERT tenant acme passed 80% of its monthly budget

spend by version:
  v1: 270 runs, 16.593 spent, 0 stopped by limits, cost per successful task 0.0615
  v2: 27 runs, 1.752 spent, 7 stopped by limits, cost per successful task 0.0876

heaviest user today: acme-u0 at 1.622 (daily quota 1.5)
refusals: {'tenant budget (initech)': 43, 'user daily quota (acme-u0)': 20}
most expensive runs: 14:00 v2 8 steps 0.175 (stopped: run budget), 14:54 v2 8 steps 0.175 (stopped: run budget), ...
```

Reading it:

- **The run budget** turned a 40-step loop into an 8-step, 0.175-unit run, about three times a normal one. Unbounded, the same 40-step run would have cost about 2.6 units, roughly forty times a normal one.
- **The kill switch** took v2 out of service after 27 runs and 76 minutes. Cost per successful task was 42% higher on v2, which is the number to check before rolling a version back in.
- **The tenant stop** refused 43 runs for initech. That's a product decision as much as an engineering one: an upsell email, a grace allowance, or a hard stop.
- **acme-u0 ended at 1.622 against a quota of 1.5,** because admission is checked before a run, not during it.

Two bugs came out of writing this lesson:
- **The first price table was per 1,000 tokens,** so one run cost 115 units and every limit tripped at 08:02.
- **The first kill switch watched spend rate,** and never tripped on the bad release.

### Run the tests

```bash
python3 -m unittest -v
```

## Use It

| Concern | Here | Production |
|---------|------|------------|
| Metering | `Meter.charge` | Usage events from each API response into your data warehouse; LLM gateways (LiteLLM, Portkey, Helicone) |
| Provider-side caps | — | Spend limits and usage alerts in provider consoles, per project or key |
| Per-tenant budgets | In memory | A ledger table, updated in the same transaction as the run record |
| Kill switch | A set of versions | Feature flags (LaunchDarkly, Unleash, your own table) checked at admission |
| Cost per task | Report | A dashboard metric next to success rate and latency |

## Ship It

`outputs/skill-agent-cost-controls.md` is a skill for designing cost controls for an agent product: which limits at which level, the alert and stop thresholds, what users see when refused, and the metrics to watch.

## Exercises

1. **Easy.** Add a per-tenant *daily* limit of 10% of the monthly budget, so one bad day can't use up a month.
2. **Medium.** Route 30% of traffic to the small model only for tasks a classifier marks "easy" (Lesson 6). How do total spend and cost per successful task change?
3. **Medium.** Add a forecast: from spend so far this month and the last 7 days' daily average, predict the month-end spend per tenant, and alert when the forecast passes 100%.
4. **Hard.** Make the kill switch a gradual rollout: v2 starts at 5% of traffic, rises to 25%, 50% and 100% while its stopped-share stays below v1's plus a margin, and rolls back automatically if it doesn't.

## Key Terms

| Term | What people say | What it actually means |
|------|-----------------|------------------------|
| Metering | "Usage tracking" | Recording the tokens and cost of every call, with who and what it was for |
| Quota | "Limit" | An allowance per user or tenant per period, checked before work starts |
| Budget alert | "Spend warning" | A notification at a threshold below the hard stop |
| Kill switch | "Disable flag" | A switch that takes a version or feature out of service immediately |
| Cost per successful task | "Unit cost" | Total spend divided by tasks that actually succeeded |

## Further Reading

- [OpenAI, Production best practices](https://platform.openai.com/docs/guides/production-best-practices)
- [Anthropic, Usage and cost API](https://docs.anthropic.com/en/api/usage-cost-api)
- [LiteLLM, Budgets and rate limits](https://docs.litellm.ai/docs/proxy/users)
- [Google SRE Workbook, Canarying releases](https://sre.google/workbook/canarying-releases/)
