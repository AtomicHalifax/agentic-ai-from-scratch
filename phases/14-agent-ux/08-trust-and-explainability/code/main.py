"""Trust and explainability: show where each claim comes from, how sure the agent really is, and how it got there.

    python3 main.py

Part 1, citations you can check. Each claim in an answer cites a source. A verifier checks that the cited
passage supports the claim: every number in the claim must appear in the passage, and most of its key words.
That's a cheap lexical stand-in for an entailment model, and it's strict on numbers on purpose.

Part 2, confidence you can believe. 1,000 SIMULATED answers with the confidence the agent stated, and whether
they were right. The agent is overconfident. We measure calibration (reliability table and expected
calibration error), fit a histogram-binning correction on half, and check it on the other half.

Part 3, the answer card: verified claims only, calibrated confidence in words, abstain below a threshold,
and "how I got this" from the run's trace. Standard library only.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass

# ---------------------------------------------------------------- part 1: citations

SOURCES = {
    "policy#returns": "Customers may return unused items within 14 days of delivery for a full refund. "
                      "Damaged items can be returned within 30 days.",
    "policy#shipping": "Standard shipping takes 3 to 5 working days. Express shipping costs 9.90 EUR.",
    "order#1042": "Order 1042: kettle, delivered on 18 November, marked damaged by the courier.",
}
STOP = set("the a an of to for in on and or is are be can may with within your you it this that by was".split())


def numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text))


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP and len(w) > 2}


def verify(claim: str, source_id: str | None) -> tuple[str, str]:
    if not source_id:
        return "unsupported", "no citation"
    passage = SOURCES.get(source_id)
    if passage is None:
        return "unsupported", f"cites {source_id}, which doesn't exist"
    # Judge the claim against the single best-matching sentence, not the whole passage: otherwise a number
    # from one sentence and words from another can "support" a claim neither sentence makes.
    best = max(re.split(r"(?<=[.!?])\s+", passage), key=lambda sent: len(words(claim) & words(sent)))
    overlap = len(words(claim) & words(best)) / max(len(words(claim)), 1)
    if overlap < 0.5:
        return "unsupported", f"only {overlap:.0%} of the claim's key words appear in any sentence of {source_id}"
    missing_nums = numbers(claim) - numbers(best)
    if missing_nums:
        return "contradicted", f"{', '.join(sorted(missing_nums))} not in the matching sentence: \"{best[:60]}\""
    return "supported", f"{overlap:.0%} key-word overlap with one sentence, numbers match"

# ---------------------------------------------------------------- part 2: calibration

def simulate_answers(n: int = 1000, seed: int = 4) -> list[tuple[float, bool]]:
    """Stated confidence vs correctness for an overconfident agent (simulated)."""
    rng, out = random.Random(seed), []
    for _ in range(n):
        stated = rng.choice([0.6, 0.7, 0.8, 0.9, 0.95, 0.99])
        p_true = 0.35 + 0.55 * (stated - 0.6) / 0.39          # 0.99 stated is right ~90% of the time; 0.6 only ~35%
        out.append((stated, rng.random() < p_true))
    return out


BINS = [0.0, 0.65, 0.75, 0.85, 0.925, 0.97, 1.01]


def bin_of(c: float) -> int:
    return next(i for i in range(len(BINS) - 1) if BINS[i] <= c < BINS[i + 1])


def reliability(data: list[tuple[float, bool]]) -> list[tuple[str, int, float, float]]:
    rows = []
    for i in range(len(BINS) - 1):
        items = [(c, ok) for c, ok in data if bin_of(c) == i]
        if items:
            rows.append((f"{BINS[i]:.2f}-{min(BINS[i + 1], 1):.2f}", len(items),
                         sum(c for c, _ in items) / len(items), sum(ok for _, ok in items) / len(items)))
    return rows


def ece(data: list[tuple[float, bool]]) -> float:
    return sum(n / len(data) * abs(conf - acc) for _, n, conf, acc in reliability(data))


def fit_binning(train: list[tuple[float, bool]]) -> dict[int, float]:
    """Histogram binning: map each stated-confidence bin to the accuracy observed in it."""
    return {i: acc for i, (_, n, _, acc) in enumerate(reliability(train))}


def calibrate(stated: float, table: dict[int, float]) -> float:
    return table.get(bin_of(stated), stated)

# ---------------------------------------------------------------- part 3: the answer card

def confidence_words(p: float) -> str:
    return "very likely" if p >= 0.85 else "likely" if p >= 0.7 else "uncertain"


@dataclass
class Claim:
    text: str
    source: str | None


def answer_card(question: str, claims: list[Claim], stated: float, table: dict[int, float],
                trace: list[str], abstain_below: float = 0.6) -> str:
    checked = [(c, *verify(c.text, c.source)) for c in claims]
    kept = [(c, why) for c, verdict, why in checked if verdict == "supported"]
    dropped = [(c, verdict, why) for c, verdict, why in checked if verdict != "supported"]
    p = calibrate(stated, table)
    lines = [f"Q: {question}"]
    if p < abstain_below or not kept:
        lines.append(f"I'm not confident enough to answer this (estimated {p:.0%} chance of being right). "
                     "I've passed it to a person.")
    else:
        lines.append(f"A ({confidence_words(p)}, ~{p:.0%} by past accuracy at this stated confidence):")
        for n, (c, _) in enumerate(kept, 1):
            lines.append(f"  {c.text} [{n}]")
        lines.append("  Sources: " + "  ".join(f"[{n}] {c.source}" for n, (c, _) in enumerate(kept, 1)))
    if dropped:
        lines.append("  Not shown (failed verification): " + "; ".join(f"\"{c.text}\" ({v}: {w})" for c, v, w in dropped))
    lines.append("  How I got this: " + " → ".join(trace))
    return "\n".join(lines)


def demo() -> None:
    print("PART 1: verifying citations\n")
    claims = [Claim("Damaged items can be returned within 30 days.", "policy#returns"),
              Claim("Unused items can be returned within 30 days for a full refund.", "policy#returns"),
              Claim("Your kettle was delivered on 18 November and marked damaged.", "order#1042"),
              Claim("Express shipping is free for loyalty members.", "policy#shipping"),
              Claim("Refunds reach your card in 2 days.", None)]
    for c in claims:
        verdict, why = verify(c.text, c.source)
        print(f"  {verdict:<12} {c.text}  [{c.source}]  ({why})")

    print("\nPART 2: is the agent's stated confidence believable? (simulated answers)\n")
    data = simulate_answers()
    train, test = data[:500], data[500:]
    print(f"  {'stated':<10} {'n':>4} {'avg stated':>10} {'actually right':>14}")
    for label, n, conf, acc in reliability(test):
        print(f"  {label:<10} {n:>4} {conf:>10.0%} {acc:>14.0%}")
    table = fit_binning(train)
    calibrated = [(calibrate(c, table), ok) for c, ok in test]
    print(f"\n  expected calibration error on held-out answers: stated {ece(test):.3f} -> calibrated {ece(calibrated):.3f}")
    print(f"  mapping learned on the first 500: " + ", ".join(f"{BINS[i]:.2f}+ -> {v:.0%}" for i, v in table.items()))

    print("\nPART 3: the answer card\n")
    trace = ["read order 1042 (delivered 18 Nov, damaged)", "searched the returns policy", "matched 'damaged' rule (30 days)"]
    print(answer_card("Can I still return my broken kettle?", claims[:3], stated=0.95, table=table, trace=trace))
    print()
    print(answer_card("Will my refund arrive before Friday?", [claims[4]], stated=0.7, table=table,
                      trace=["no refund timing in policy", "guessed from typical bank times"]))


if __name__ == "__main__":
    demo()
