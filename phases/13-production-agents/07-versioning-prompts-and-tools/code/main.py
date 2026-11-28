"""Versioning prompts and tools: every run knows exactly which prompt, tools and model produced it.

    python3 main.py

  - prompts and tool schemas are stored by content hash; a tool's version number comes from a diff:
    breaking changes bump major, additions bump minor, wording bumps patch
  - an agent *release* is a manifest pinning model + prompt + tool versions; every run records its release
  - before promoting a release: replay recorded production tool calls against the new schemas, and run the
    eval suite; either failure blocks the promotion
  - rollback is moving the "live" pointer back to an earlier manifest
The "model" in the eval suite is a stand-in that follows the prompt literally, so prompt edits change behaviour
deterministically. Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:10]

# ---------------------------------------------------------------- schema diff -> semver

def diff_tool(old: dict, new: dict) -> tuple[str, list[str]]:
    """Classify a tool schema change. Returns (bump, reasons). bump is 'major' | 'minor' | 'patch' | 'none'."""
    reasons: list[tuple[str, str]] = []
    op, np_ = old["parameters"].get("properties", {}), new["parameters"].get("properties", {})
    oreq, nreq = set(old["parameters"].get("required", [])), set(new["parameters"].get("required", []))
    for name in op.keys() - np_.keys():
        reasons.append(("major", f"removed parameter `{name}`"))
    for name in np_.keys() - op.keys():
        reasons.append(("major" if name in nreq else "minor",
                        f"added {'required' if name in nreq else 'optional'} parameter `{name}`"))
    for name in op.keys() & np_.keys():
        a, b = op[name], np_[name]
        if a.get("type") != b.get("type"):
            reasons.append(("major", f"`{name}` type {a.get('type')} -> {b.get('type')}"))
        if "enum" in a or "enum" in b:
            lost = set(a.get("enum", [])) - set(b.get("enum", [])) if "enum" in b else set()
            gained = set(b.get("enum", [])) - set(a.get("enum", []))
            if lost or ("enum" in b and "enum" not in a):
                reasons.append(("major", f"`{name}` no longer accepts {sorted(lost) or 'arbitrary values'}"))
            if gained and "enum" in a:
                reasons.append(("minor", f"`{name}` now also accepts {sorted(gained)}"))
        if name in nreq - oreq:
            reasons.append(("major", f"`{name}` became required"))
        if name in oreq - nreq:
            reasons.append(("minor", f"`{name}` became optional"))
        if a.get("description") != b.get("description"):
            reasons.append(("patch", f"`{name}` description changed"))
    if old.get("description") != new.get("description"):
        reasons.append(("patch", "tool description changed"))
    if old.get("name") != new.get("name"):
        reasons.append(("major", f"renamed {old.get('name')} -> {new.get('name')}"))
    order = {"none": 0, "patch": 1, "minor": 2, "major": 3}
    bump = max((r[0] for r in reasons), key=order.get, default="none")
    return bump, [f"{level}: {text}" for level, text in reasons]


def bump_version(v: str, bump: str) -> str:
    major, minor, patch = map(int, v.split("."))
    return {"major": f"{major + 1}.0.0", "minor": f"{major}.{minor + 1}.0",
            "patch": f"{major}.{minor}.{patch + 1}", "none": v}[bump]

# ---------------------------------------------------------------- registry and releases

class Registry:
    def __init__(self):
        self.prompts: dict[str, str] = {}                 # hash -> text
        self.tools: dict[str, dict[str, dict]] = {}       # name -> version -> schema
        self.releases: dict[str, dict] = {}               # release id -> manifest
        self.live: str | None = None
        self.history: list[str] = []

    def add_prompt(self, text: str) -> str:
        h = "p-" + digest(text)
        self.prompts[h] = text
        return h

    def add_tool(self, schema: dict) -> tuple[str, str, list[str]]:
        versions = self.tools.setdefault(schema["name"], {})
        if not versions:
            versions["1.0.0"] = schema
            return "1.0.0", "new", []
        latest = max(versions, key=lambda v: tuple(map(int, v.split("."))))
        bump, reasons = diff_tool(versions[latest], schema)
        if bump == "none":
            return latest, "none", []
        v = bump_version(latest, bump)
        versions[v] = schema
        return v, bump, reasons

    def release(self, model: str, prompt: str, tools: dict[str, str], notes: str) -> str:
        manifest = {"model": model, "prompt": prompt, "tools": dict(sorted(tools.items())), "notes": notes}
        rid = "rel-" + digest({k: v for k, v in manifest.items() if k != "notes"})
        self.releases[rid] = manifest
        return rid

    def promote(self, rid: str) -> None:
        self.live = rid
        self.history.append(rid)

    def rollback(self) -> str:
        self.history.pop()
        self.live = self.history[-1]
        return self.live

# ---------------------------------------------------------------- checks before promotion

def validate_call(args: dict, schema: dict) -> str | None:
    props, req = schema["parameters"].get("properties", {}), schema["parameters"].get("required", [])
    for k in req:
        if k not in args:
            return f"missing `{k}`"
    for k, v in args.items():
        if k not in props:
            return f"unknown `{k}`"
        want = props[k].get("type")
        if want == "integer" and (not isinstance(v, int) or isinstance(v, bool)):
            return f"`{k}` should be integer"
        if want == "number" and not isinstance(v, (int, float)):
            return f"`{k}` should be number"
        if want == "string" and not isinstance(v, str):
            return f"`{k}` should be string"
        if "enum" in props[k] and v not in props[k]["enum"]:
            return f"`{k}`={v!r} not in {props[k]['enum']}"
    return None


def replay_check(reg: Registry, rid: str, recorded: list[dict]) -> list[str]:
    """Would yesterday's real tool calls still validate against this release's schemas?"""
    m, failures = reg.releases[rid], []
    for call in recorded:
        schema = reg.tools[call["tool"]][m["tools"][call["tool"]]]
        err = validate_call(call["args"], schema)
        if err:
            failures.append(f"{call['tool']}({json.dumps(call['args'])}): {err}")
    return failures


def standin_model(prompt: str, task: str) -> str:
    """Follows the prompt literally, so the eval reflects prompt edits. A stand-in, not a real model."""
    answer, prompt = f"Decision for: {task}.", prompt.lower()
    if "cite the policy clause" in prompt:
        answer += " Per clause 4.2 (damaged goods), a full refund applies."
    if "never promise delivery dates" not in prompt and "delivery" in task:
        answer += " It will arrive tomorrow."
    return answer


EVALS = [("Refund for a damaged kettle", lambda a: "clause" in a),
         ("Customer asks about delivery of order 12", lambda a: "tomorrow" not in a),
         ("Refund for a late parcel", lambda a: "clause" in a)]


def eval_gate(reg: Registry, rid: str, baseline: float) -> tuple[float, bool]:
    prompt = reg.prompts[reg.releases[rid]["prompt"]]
    score = sum(check(standin_model(prompt, task)) for task, check in EVALS) / len(EVALS)
    return score, score >= baseline

# ---------------------------------------------------------------- demo

REFUND_V1 = {"name": "refund", "description": "Refund an order.",
             "parameters": {"type": "object", "required": ["order_id", "amount"], "properties": {
                 "order_id": {"type": "string"}, "amount": {"type": "number", "description": "in EUR"},
                 "reason": {"type": "string", "enum": ["damaged", "late", "other"]}}}}
PROMPT_V1 = ("You are the refunds agent. Always cite the policy clause you rely on. "
             "Never promise delivery dates.")
RECORDED = [{"tool": "refund", "args": {"order_id": "991", "amount": 40.0, "reason": "damaged"}},
            {"tool": "refund", "args": {"order_id": "17", "amount": 12.5}},
            {"tool": "refund", "args": {"order_id": "203", "amount": 99, "reason": "late"}}]


def demo() -> None:
    reg = Registry()
    v, _, _ = reg.add_tool(REFUND_V1)
    p1 = reg.add_prompt(PROMPT_V1)
    r1 = reg.release("model-x-2026-06", p1, {"refund": v}, "first release")
    baseline, _ = eval_gate(reg, r1, 0)
    reg.promote(r1)
    print(f"live: {r1}  refund {v}  prompt {p1}  eval {baseline:.0%}\n")

    print("tool changes, versioned by diff:")
    changes = []
    s = copy.deepcopy(REFUND_V1)
    s["description"] = "Refund an order, fully or partly."
    changes.append(("reword the description", s))
    s = copy.deepcopy(s)
    s["parameters"]["properties"]["notify"] = {"type": "boolean"}
    s["parameters"]["properties"]["reason"]["enum"].append("wrong_item")
    changes.append(("add optional `notify`, accept reason=wrong_item", s))
    s = copy.deepcopy(s)
    s["parameters"]["properties"]["amount_cents"] = {"type": "integer"}
    del s["parameters"]["properties"]["amount"]
    s["parameters"]["required"] = ["order_id", "amount_cents", "reason"]
    changes.append(("switch to integer cents, make `reason` required", s))
    versions = []
    for label, schema in changes:
        ver, bump, reasons = reg.add_tool(schema)
        versions.append(ver)
        print(f"  {label:<50} -> {ver} ({bump})")
        for r in reasons:
            print(f"      {r}")

    print("\ncandidate releases:")
    p2 = reg.add_prompt(PROMPT_V1.replace(" Always cite the policy clause you rely on.", " Be concise."))
    candidates = [("refund 1.1.0, same prompt", reg.release("model-x-2026-06", p1, {"refund": versions[1]}, "")),
                  ("refund 2.0.0, same prompt", reg.release("model-x-2026-06", p1, {"refund": versions[2]}, "")),
                  ("refund 1.1.0, 'be concise' prompt", reg.release("model-x-2026-06", p2, {"refund": versions[1]}, ""))]
    for label, rid in candidates:
        broken = replay_check(reg, rid, RECORDED)
        score, ok = eval_gate(reg, rid, baseline)
        verdict = "PROMOTE" if not broken and ok else "BLOCK"
        print(f"  {rid} {label:<36} replay: {len(RECORDED) - len(broken)}/{len(RECORDED)} calls valid  "
              f"eval {score:.0%}  -> {verdict}")
        for b in broken:
            print(f"      breaks: {b}")
        if verdict == "PROMOTE" and reg.live == r1:
            reg.promote(rid)
    print(f"\nlive now: {reg.live}  manifest: {json.dumps(reg.releases[reg.live])}")
    print(f"rollback -> live: {reg.rollback()}")


if __name__ == "__main__":
    demo()
