---
name: trustworthy-answers
description: >
  Make an agent's answers checkable: a citation for every claim, verification of each claim against
  a single supporting sentence (with strict number matching), calibrated confidence from graded
  held-out answers, confidence wording and abstention, and explanations built from the trace. Use when
  users must rely on an agent's answers (support, policy, finance, health), or after a confident wrong answer.
---

# Trustworthy answers

## Procedure

1. **Citations.** Every factual claim names a source id and passage. Answers with uncited claims are drafts, not answers.
2. **Verify before showing.** Find the best-matching single sentence per claim. Every number must appear in it; then run a semantic check (NLI or a calibrated judge). Drop or flag contradicted and unsupported claims.
3. **Grade a sample.** Record the agent's stated confidence and whether the answer was right (people, ground truth, or a validated judge). At least a few hundred answers, refreshed when the model or prompt changes.
4. **Calibrate.** Fit histogram binning or isotonic regression on one part, and report ECE on the other. Show users the calibrated number or its word ("likely"), never the raw one.
5. **Abstain.** Pick the threshold from a target accuracy for shown answers. Below it, say so and hand over.
6. **Explain from the trace:** the steps actually taken (what was read, which rule matched), not an after-the-fact story.
7. **Monitor:** contradicted-claim rate, abstention rate, accuracy of shown answers per confidence band.

## Rules

- A real citation to a passage that doesn't say the claim is worse than no citation.
- Calibrate on data the calibrator hasn't seen.
- Numbers get exact checks; nothing else is as costly when wrong.
