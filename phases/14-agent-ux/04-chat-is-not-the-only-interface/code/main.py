"""Chat is not the only interface: one agent core, four surfaces, each suited to a different job.

    python3 main.py

The core is a refund-decision agent with a typed contract: RefundRequest in, Decision out. Around it:
  chat      free text; the agent must ask for whatever's missing
  form      a form generated from the same schema; validated before the agent ever runs
  event     a new support ticket triggers a draft; a person accepts, edits or rejects it
  batch     a CSV of requests; one bad row doesn't stop the rest
The core's decision logic is a rule-based stand-in for the model, so the comparison is about the surfaces.
Standard library only.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import asdict, dataclass

# ---------------------------------------------------------------- the contract

SCHEMA = {
    "order_id": {"type": "string", "pattern": r"^\d{3,6}$", "label": "Order number"},
    "reason": {"type": "string", "enum": ["damaged", "late", "wrong_item", "changed_mind"], "label": "Reason"},
    "amount": {"type": "number", "min": 0.01, "max": 500, "label": "Amount (EUR)"},
    "customer_note": {"type": "string", "optional": True, "label": "Customer's message"},
}


@dataclass
class Decision:
    decision: str                 # approve | partial | reject | escalate
    amount: float
    reply_draft: str
    needs_human: bool


def validate(data: dict) -> list[str]:
    errs = []
    for name, spec in SCHEMA.items():
        if name not in data or data[name] in ("", None):
            if not spec.get("optional"):
                errs.append(f"{spec['label']} is required")
            continue
        v = data[name]
        if spec["type"] == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                errs.append(f"{spec['label']} must be a number")
                continue
            if not spec["min"] <= v <= spec["max"]:
                errs.append(f"{spec['label']} must be between {spec['min']} and {spec['max']}")
        if "enum" in spec and v not in spec["enum"]:
            errs.append(f"{spec['label']} must be one of {', '.join(spec['enum'])}")
        if "pattern" in spec and not re.match(spec["pattern"], str(v)):
            errs.append(f"{spec['label']} doesn't look right")
    return errs


def core(req: dict) -> Decision:
    """The agent. Same function behind every surface."""
    amount, reason = float(req["amount"]), req["reason"]
    if amount > 200:
        return Decision("escalate", amount, f"We're reviewing your refund for order {req['order_id']} and will reply within a day.", True)
    if reason in ("damaged", "wrong_item"):
        return Decision("approve", amount, f"We've refunded {amount:.2f} EUR for order {req['order_id']}. Sorry about that.", False)
    if reason == "late":
        return Decision("partial", round(amount * 0.2, 2), f"We've refunded {amount * 0.2:.2f} EUR for the delay on order {req['order_id']}.", False)
    return Decision("reject", 0.0, f"Order {req['order_id']} is outside the change-of-mind window, so we can't refund it.", False)

# ---------------------------------------------------------------- surface 1: chat

def extract(text: str, known: dict) -> dict:
    """What a model would pull out of free text. Deliberately literal: it doesn't guess."""
    got = dict(known)
    if m := re.search(r"\b(\d{3,6})\b", text):
        got.setdefault("order_id", m.group(1))
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(?:eur|euro|€)", text, re.I):
        got["amount"] = m.group(1)
    for word, reason in (("broken", "damaged"), ("damaged", "damaged"), ("late", "late"), ("wrong", "wrong_item")):
        if word in text.lower():
            got.setdefault("reason", reason)
    return got


def chat(user_turns: list[str]) -> tuple[Decision | None, list[str]]:
    transcript, known = [], {}
    for turn in user_turns:
        transcript.append(f"user:  {turn}")
        known = extract(turn, known)
        missing = [SCHEMA[k]["label"].lower() for k in ("order_id", "reason", "amount") if k not in known]
        if missing:
            transcript.append(f"agent: Could you tell me the {' and the '.join(missing)}?")
            continue
        d = core(known)
        transcript.append(f"agent: {d.reply_draft}")
        return d, transcript
    return None, transcript

# ---------------------------------------------------------------- surface 2: form

def render_form() -> str:
    lines = []
    for name, spec in SCHEMA.items():
        if "enum" in spec:
            widget = "( ) " + "  ( ) ".join(spec["enum"])
        elif spec["type"] == "number":
            widget = f"[______]  {spec['min']}–{spec['max']}"
        else:
            widget = "[____________]"
        lines.append(f"  {spec['label'] + ('' if spec.get('optional') else ' *'):<22} {widget}")
    return "\n".join(lines)


def submit_form(data: dict) -> Decision | list[str]:
    errs = validate(data)
    return errs or core(data)

# ---------------------------------------------------------------- surface 3: event-triggered suggestion

def on_ticket(ticket: dict, reviewer) -> dict:
    req = {"order_id": ticket["order"], "reason": ticket["category"], "amount": ticket["order_total"],
           "customer_note": ticket["body"]}
    d = core(req)
    verdict, final = reviewer(d)
    return {"ticket": ticket["id"], "suggested": d.decision, "review": verdict, "sent": final}

# ---------------------------------------------------------------- surface 4: batch

def batch(csv_text: str) -> list[dict]:
    out = []
    for i, row in enumerate(csv.DictReader(io.StringIO(csv_text)), 1):
        errs = validate(row)
        if errs:
            out.append({"row": i, "order_id": row.get("order_id"), "status": "error", "detail": "; ".join(errs)})
            continue
        d = core(row)
        out.append({"row": i, "order_id": row["order_id"], "status": d.decision, "detail": f"{d.amount:.2f} EUR"})
    return out


def demo() -> None:
    print("1. CHAT: free text, the agent has to ask\n")
    d, transcript = chat(["Hi, my kettle arrived broken, I want a refund", "it's order 1042", "it was 39.90 eur"])
    for line in transcript:
        print(f"  {line}")
    print(f"  -> {d.decision} {d.amount:.2f} EUR after {sum(1 for t in transcript if t.startswith('user'))} user turns, "
          f"{sum(1 for t in transcript if t.startswith('agent: Could'))} clarifying questions\n")

    print("2. FORM: generated from the same schema\n")
    print(render_form())
    print(f"\n  submitted with amount 'forty': {submit_form({'order_id': '1042', 'reason': 'damaged', 'amount': 'forty'})}")
    good = submit_form({"order_id": "1042", "reason": "damaged", "amount": "39.90"})
    print(f"  submitted correctly: {asdict(good)}")
    print("  -> 1 submission, 0 clarifying questions; errors caught before the agent ran\n")

    print("3. EVENT: a new ticket arrives; the agent drafts, a person reviews\n")
    tickets = [{"id": "T-88", "order": "2210", "category": "late", "order_total": 60.0, "body": "Two weeks late!"},
               {"id": "T-89", "order": "2211", "category": "damaged", "order_total": 310.0, "body": "Smashed TV."},
               {"id": "T-90", "order": "2212", "category": "wrong_item", "order_total": 25.0, "body": "Got blue, ordered red."}]
    reviews = iter([("edited", "Sorry for the delay! We've refunded 15.00 EUR."), ("accepted", None), ("accepted", None)])

    def reviewer(d):
        verdict, text = next(reviews)
        return verdict, text or d.reply_draft
    for t in tickets:
        r = on_ticket(t, reviewer)
        print(f"  {r['ticket']}: suggested {r['suggested']:<8} -> {r['review']:<8} sent: {r['sent']}")
    print()

    print("4. BATCH: a CSV from the finance team\n")
    rows = ("order_id,reason,amount\n1050,damaged,12.00\n1051,late,80\nabc,damaged,10\n1053,changed_mind,15\n"
            "1054,wrong_item,999\n")
    for r in batch(rows):
        print(f"  row {r['row']}: {str(r['order_id']):<5} {r['status']:<9} {r['detail']}")


if __name__ == "__main__":
    demo()
