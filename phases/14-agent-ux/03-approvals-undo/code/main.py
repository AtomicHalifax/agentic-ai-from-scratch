"""Approvals & undo: ask before what can't be taken back, and make everything else easy to take back.

    python3 main.py

Every action the agent can take has an undo class:
  reversible     file edits: a checkpoint is taken first, so undo restores the exact old content
  compensable    a refund: undo runs a compensating action (reverse the refund), within a time window
  irreversible   an email: it can't be unsent, so it needs approval *before*, and undo says so honestly

Approval cards show the exact effect (a diff, an amount and recipient, the message text), the risk, and
what undo will be possible. Undo checks for conflicts: if someone changed the file after the agent did,
undo refuses rather than destroy their work. Standard library only.
"""
from __future__ import annotations

import difflib
import hashlib
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

UNDO = {"edit_file": "reversible", "refund": "compensable", "send_email": "irreversible"}
NEEDS_APPROVAL = {"refund", "send_email"}          # reversible edits run, and show up in the undo list


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


@dataclass
class Entry:
    id: int
    action: str
    summary: str
    undo_class: str
    undo: Callable[[], str] | None
    at: float = field(default_factory=time.time)
    undone: bool = False


class World:
    """Files in a workspace, plus stand-ins for a payment system and an outbox."""

    def __init__(self, root: Path):
        self.root = root
        self.refunds: list[dict] = []
        self.sent: list[dict] = []


class Agent:
    def __init__(self, world: World, approve: Callable[[str], bool], reversal_window_s: float = 30 * 86400):
        self.w, self.approve, self.window = world, approve, reversal_window_s
        self.log: list[Entry] = []
        self.cards: list[str] = []

    # ---- approval cards
    def card(self, action: str, effect: str, risk: str) -> bool:
        undo = {"reversible": "can be undone exactly", "compensable": "can be reversed for 30 days (a reversal is recorded)",
                "irreversible": "CANNOT be undone once done"}[UNDO[action]]
        text = f"┌ {action} · risk: {risk}\n" + "\n".join(f"│ {line}" for line in effect.splitlines()) + f"\n└ undo: {undo}"
        self.cards.append(text)
        return self.approve(text)

    # ---- actions
    def edit_file(self, path: str, old: str, new: str) -> str:
        p = self.w.root / path
        before = p.read_text()
        after = before.replace(old, new, 1)
        p.write_text(after)
        after_hash = sha(after)

        def undo() -> str:
            current = p.read_text()
            if sha(current) != after_hash:                      # someone changed it since: don't clobber their work
                return (f"CONFLICT: {path} changed after the agent's edit; not restored. Their changes since:\n"
                        + diff(after, current, path).rstrip())
            p.write_text(before)
            return f"restored {path}"
        self.log.append(Entry(len(self.log) + 1, "edit_file", f"edited {path}", "reversible", undo))
        return f"edited {path}"

    def refund(self, order: str, amount: float) -> str:
        if not self.card("refund", f"refund {amount:.2f} EUR to the card used for order {order}", "money moves"):
            return "not approved"
        rid = len(self.w.refunds) + 1
        self.w.refunds.append({"id": rid, "order": order, "amount": amount})

        def undo() -> str:
            self.w.refunds.append({"id": len(self.w.refunds) + 1, "order": order, "amount": -amount, "reverses": rid})
            return f"recorded reversal of refund #{rid} ({-amount:.2f} EUR)"
        self.log.append(Entry(len(self.log) + 1, "refund", f"refunded {amount:.2f} EUR for {order}", "compensable", undo))
        return f"refund #{rid}"

    def send_email(self, to: str, body: str) -> str:
        if not self.card("send_email", f"to: {to}\n{body}", "leaves the company; can't be recalled"):
            return "not approved"
        self.w.sent.append({"to": to, "body": body})
        self.log.append(Entry(len(self.log) + 1, "send_email", f"emailed {to}", "irreversible", None))
        return "sent"

    # ---- undo
    def undo_all(self) -> list[str]:
        """Newest first, like an editor's undo stack."""
        out = []
        for e in reversed(self.log):
            if e.undone:
                continue
            if e.undo is None:
                out.append(f"#{e.id} {e.summary}: can't be undone (already delivered). Offer: send a correction.")
                continue
            if e.undo_class == "compensable" and time.time() - e.at > self.window:
                out.append(f"#{e.id} {e.summary}: reversal window has passed; needs a manual adjustment")
                continue
            msg = e.undo()
            e.undone = not msg.startswith("CONFLICT")
            out.append(f"#{e.id} {e.summary}: {msg}")
        return out


def diff(before: str, after: str, path: str) -> str:
    return "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"a/{path}", f"b/{path}", n=0))


def demo() -> None:
    tmp = Path(tempfile.mkdtemp())
    (tmp / "pricing.py").write_text("SHIPPING = 4.99\nFREE_ABOVE = 50\n")
    (tmp / "notes.md").write_text("# Order 991\nstatus: open\n")
    world = World(tmp)
    answers = iter([True, True])
    agent = Agent(world, approve=lambda card: next(answers))
    try:
        print("the agent's run:\n")
        before = (tmp / "pricing.py").read_text()
        print("  " + agent.edit_file("pricing.py", "FREE_ABOVE = 50", "FREE_ABOVE = 40"))
        print("  " + diff(before, (tmp / "pricing.py").read_text(), "pricing.py").replace("\n", "\n  ").rstrip())
        print("  " + agent.edit_file("notes.md", "status: open", "status: refunded"))
        print("  " + agent.refund("991", 40.0))
        print("  " + agent.send_email("ana@example.com", "Your refund of 40.00 EUR for order 991 is on its way."))
        print("\napproval cards the person saw (edits didn't need one: they're undoable):\n")
        for c in agent.cards:
            print("  " + c.replace("\n", "\n  ") + "   -> approved\n")
        print("meanwhile, a person edits notes.md by hand after the agent did")
        (tmp / "notes.md").write_text("# Order 991\nstatus: refunded\nchecked by Sam\n")
        print("\nthe person clicks 'undo this run':\n")
        for line in agent.undo_all():
            print("  " + line.replace("\n", "\n        "))
        print(f"\nafter undo: pricing.py FREE_ABOVE line = {(tmp / 'pricing.py').read_text().splitlines()[1]!r}; "
              f"refund ledger = {[r['amount'] for r in world.refunds]}; emails sent = {len(world.sent)}")

        print("\nsame run, but the person declines the email:\n")
        world2 = World(tmp)
        answers2 = iter([True, False])
        agent2 = Agent(world2, approve=lambda card: next(answers2))
        print("  refund:", agent2.refund("992", 15.0), "| email:", agent2.send_email("bo@example.com", "Refund sent."),
              "| emails actually sent:", len(world2.sent))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    demo()
