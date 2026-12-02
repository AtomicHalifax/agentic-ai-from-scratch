# Confident, cited, and wrong

> Your support agent answers: "Unused items can be returned within 30 days for a full refund [policy#returns]. Confidence: 95%." The citation is a real policy page. The claim is wrong: 30 days applies to damaged items, unused ones get 14. Users trust it because of the citation and the number. How do you make these trust signals honest?

**Level:** 3
**Type:** Trade-off
**Time:** ~15 minutes
**Taught in:** 14-agent-ux/08-trust-and-explainability, 11-evaluation-and-observability/04-llm-as-judge-carefully

## Short answer

Each signal is only worth something if it's checkable. **Citations:** verify each claim against a single sentence of the source, not the whole passage. "Unused" and "30" both appear in the policy, but not in the same sentence, and every number in the claim must appear in that sentence. Drop unsupported claims from the answer. **Confidence:** calibrate it. Grade a sample of real answers, measure accuracy per band of stated confidence, map stated to observed (histogram binning or isotonic regression), and evaluate on a different set. Show it in words, and abstain below a threshold. **Explanations:** build "how I got this" from the trace, not from the model narrating afterwards.

## Full answer

### Three signals

| Signal | Honest when | How |
|--------|-------------|-----|
| Citation | The cited sentence supports the claim | Sentence-level check; strict numeric match; NLI or a careful judge for meaning |
| Confidence | Stated matches observed accuracy | Reliability table, ECE, calibration on held-out answers |
| Explanation | It describes what actually happened | Generated from recorded steps |

### Why sentence-level

Checking against the whole passage passes the wrong claim, since every piece is somewhere in the source. Against the best-matching single sentence, it fails. Keep a strict numeric check in front of any semantic judge, because numbers are where wrong claims do the most damage.

### Calibration in practice

- A reliability table per confidence band shows, for example, "95%" answers being right far less often.
- With only tens of answers per band, the mapping is noisy and may not even be monotonic. Use isotonic regression and more graded answers.
- Calibrate on one set and measure on another, or you're grading your own homework.

### The answer card

Only supported claims, each with its source. Confidence in words ("very likely", "likely", "uncertain"). Abstain and hand over to a person below the threshold. The steps from the trace go behind "how I got this". Dropped claims go in the step view and logs for reviewers, not in the answer.

### The trade-off

Stricter checks drop some true claims and abstain more often. Choose the threshold from the accuracy you need on answered questions (selective prediction), and measure how often it hands over.

## Follow-ups

- **L3.** Where does confidence come from at all? *Expected:* Model-stated numbers are often overconfident; agreement across samples (self-consistency) or a verifier score, then calibrated.
- **L3.** Why not ask the model to explain its reasoning after answering? *Expected:* That's a plausible story, not a record; the trace shows what it actually retrieved and called.
- **L4.** How do you keep calibration valid over time? *Expected:* Keep grading a sample of live answers; recalibrate when the model, prompt or data changes, and alert on drift.

## Wrong answers

- "It has a citation, so it's grounded." A real source doesn't mean the source says this claim.
- "Remove the confidence number." Then users guess. A calibrated signal plus abstention is more useful than none.
- "Use an LLM judge for everything." Useful for meaning, but a cheap strict number check catches the most damaging errors and the judge needs its own validation.
