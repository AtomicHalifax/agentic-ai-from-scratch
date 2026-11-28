"""Showing the work: turn a raw agent trace into a step view people can actually read.

    python3 main.py            # prints the step view, and writes step_view.html next to a temp dir

Rules for the view:
  - plain language per tool ("Searched the code for ...", "Edited inventory/stock.py"), not JSON
  - group runs of similar read-only calls ("Read 3 files"), and fold retries into the row that succeeded
  - never group or hide side effects: edits, commands, messages sent each get their own row, marked
  - errors stay visible, with what happened next
  - a subagent is one row with its own summary, expandable to its steps
  - details (arguments, full output) are one click away, not on the surface
Standard library only.
"""
from __future__ import annotations

import html
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

# A raw trace, in the shape of Phase 15's tracer: one dict per tool call, in order.
TRACE = [
    {"agent": "main", "tool": "search", "args": {"pattern": "def restock"}, "ok": True, "ms": 12, "out": "inventory/stock.py:4: def restock(levels, item, qty)"},
    {"agent": "main", "tool": "task", "args": {"agent": "explorer", "prompt": "Find the tests for restock and what they expect"}, "ok": True, "ms": 2400,
     "out": "tests/test_stock.py:8 expects restock({'apples': 3}, 'apples', 2) == {'apples': 5}",
     "children": [
         {"agent": "explorer", "tool": "list_files", "args": {"pattern": "test_*.py"}, "ok": True, "ms": 4, "out": "tests/test_stock.py"},
         {"agent": "explorer", "tool": "read_file", "args": {"path": "tests/test_stock.py"}, "ok": True, "ms": 3, "out": "import unittest ..."},
         {"agent": "explorer", "tool": "search", "args": {"pattern": "restock\\("}, "ok": True, "ms": 9, "out": "3 matches"}]},
    {"agent": "main", "tool": "read_file", "args": {"path": "inventory/stock.py"}, "ok": True, "ms": 3, "out": "1  \"\"\"Stock levels...\"\"\""},
    {"agent": "main", "tool": "read_file", "args": {"path": "inventory/__init__.py"}, "ok": True, "ms": 2, "out": "(empty file)"},
    {"agent": "main", "tool": "read_file", "args": {"path": "HARNESS.md"}, "ok": True, "ms": 2, "out": "# Instructions for the agent"},
    {"agent": "main", "tool": "edit_file", "args": {"path": "inventory/stock.py", "old": "    new[item] = qty\n", "new": "    new[item] = new.get(item, 0) + qty\n"}, "ok": True, "ms": 5, "out": "edited inventory/stock.py"},
    {"agent": "main", "tool": "bash", "args": {"command": "python3 -m unittest"}, "ok": False, "ms": 30000, "out": "error: timed out after 30s and was killed"},
    {"agent": "main", "tool": "bash", "args": {"command": "python3 -m unittest"}, "ok": False, "ms": 30000, "out": "error: timed out after 30s and was killed"},
    {"agent": "main", "tool": "bash", "args": {"command": "python3 -m unittest"}, "ok": True, "ms": 620, "out": "exit code 0\nRan 4 tests in 0.002s\nOK"},
    {"agent": "main", "tool": "send_message", "args": {"to": "#inventory-team", "text": "Fixed restock(): it replaced stock instead of adding. <b>Tests pass.</b>"}, "ok": True, "ms": 180, "out": "posted"},
]

SIDE_EFFECTS = {"edit_file", "write_file", "bash", "send_message", "refund", "task"}
LABELS = {
    "search": lambda a, o: (f"Searched for “{a['pattern']}”", o.splitlines()[0][:70]),
    "list_files": lambda a, o: (f"Listed files matching {a.get('pattern', '*')}", f"{len(o.splitlines())} found"),
    "read_file": lambda a, o: (f"Read {a['path']}", ""),
    "edit_file": lambda a, o: (f"Edited {a['path']}", f"− {a['old'].strip()}   + {a['new'].strip()}"),
    "bash": lambda a, o: (f"Ran `{a['command']}`", o.strip().splitlines()[-1][:70]),
    "send_message": lambda a, o: (f"Posted to {a['to']}", a["text"][:70]),
    "task": lambda a, o: (f"Asked the {a['agent']} subagent: {a['prompt'][:60]}", o[:90]),
}


@dataclass
class Row:
    title: str
    detail: str
    ok: bool
    ms: int
    side_effect: bool
    raw: list = field(default_factory=list)          # the original calls, for "show details"
    note: str = ""
    children: list = field(default_factory=list)


def label(call: dict) -> tuple[str, str]:
    fn = LABELS.get(call["tool"])
    return fn(call["args"], call["out"]) if fn else (f"Called {call['tool']}", call["out"][:70])


def build_view(trace: list[dict]) -> list[Row]:
    rows: list[Row] = []
    i = 0
    while i < len(trace):
        call = trace[i]
        # fold identical retries into one row: failures first, then the final attempt
        j = i
        while j + 1 < len(trace) and trace[j + 1]["tool"] == call["tool"] and trace[j + 1]["args"] == call["args"]:
            j += 1
        if j > i:
            attempts = trace[i:j + 1]
            last = attempts[-1]
            title, detail = label(last)
            fails = len(attempts) - 1 if last["ok"] else len(attempts)
            note = (f"failed {fails}×, then succeeded" if last["ok"] else f"failed all {len(attempts)} attempts") + \
                   f" ({attempts[0]['out'][:50]})"
            rows.append(Row(title, detail, last["ok"], sum(a["ms"] for a in attempts),
                            call["tool"] in SIDE_EFFECTS, attempts, note))
            i = j + 1
            continue
        # group consecutive read-only calls of the same tool
        if call["tool"] not in SIDE_EFFECTS and call["ok"]:
            j = i
            while j + 1 < len(trace) and trace[j + 1]["tool"] == call["tool"] and trace[j + 1]["ok"]:
                j += 1
            if j > i:
                group = trace[i:j + 1]
                names = ", ".join(label(c)[0].split(" ", 1)[1] for c in group)
                verb = label(call)[0].split(" ", 1)[0]
                rows.append(Row(f"{verb} {len(group)} files" if call["tool"] == "read_file" else f"{verb} ×{len(group)}",
                                names, True, sum(c["ms"] for c in group), False, group))
                i = j + 1
                continue
        title, detail = label(call)
        children = build_view(call.get("children", [])) if call.get("children") else []
        rows.append(Row(title, detail, call["ok"], call["ms"], call["tool"] in SIDE_EFFECTS and call["tool"] != "task",
                        [call], children=children))
        i += 1
    return rows


def fmt_ms(ms: int) -> str:
    return f"{ms / 1000:.1f}s" if ms >= 1000 else f"{ms}ms"


def render_text(rows: list[Row], indent: str = "") -> str:
    out = []
    for n, r in enumerate(rows, 1):
        mark = "✓" if r.ok else "✗"
        flag = "  ● changed something" if r.side_effect else ""
        out.append(f"{indent}{n:>2}. {mark} {r.title}  ({fmt_ms(r.ms)}){flag}")
        if r.detail:
            out.append(f"{indent}       {r.detail}")
        if r.note:
            out.append(f"{indent}       ⚠ {r.note}")
        if r.children:
            out.append(render_text(r.children, indent + "       "))
    return "\n".join(out)


def render_html(rows: list[Row], title: str) -> str:
    """Every string from the trace is escaped: tool output and messages are untrusted text."""
    def row_html(r: Row) -> str:
        e = html.escape
        cls = "row" + (" effect" if r.side_effect else "") + ("" if r.ok else " failed")
        kids = "".join(row_html(c) for c in r.children)
        raw = e(json.dumps([{k: v for k, v in c.items() if k != "children"} for c in r.raw], indent=2))
        return (f'<details class="{cls}"><summary>{"✓" if r.ok else "✗"} {e(r.title)} <small>{fmt_ms(r.ms)}</small>'
                f'{" <b>changed something</b>" if r.side_effect else ""}</summary>'
                f'<p>{e(r.detail)}</p>{f"<p class=note>⚠ {e(r.note)}</p>" if r.note else ""}'
                f'{f"<div class=kids>{kids}</div>" if kids else ""}<pre>{raw}</pre></details>')
    style = ("body{font:15px system-ui;max-width:760px;margin:2rem auto}.row{border-left:3px solid #ccc;padding:.2rem .6rem;margin:.3rem 0}"
             ".effect{border-color:#EC4D36}.failed summary{color:#b00}.note{color:#8a5a00}.kids{margin-left:1rem}pre{font-size:12px;overflow:auto}")
    return (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title><style>{style}</style>"
            f"<h1>{html.escape(title)}</h1>" + "".join(row_html(r) for r in rows))


def count_calls(trace: list[dict]) -> int:
    return sum(1 + count_calls(c.get("children", [])) for c in trace)


def demo() -> None:
    rows = build_view(TRACE)
    print(f"raw trace: {count_calls(TRACE)} tool calls  ->  step view: {len(rows)} rows "
          f"({sum(r.side_effect for r in rows)} that changed something)\n")
    print(render_text(rows))
    path = Path(tempfile.mkdtemp()) / "step_view.html"
    path.write_text(render_html(rows, "Fix the failing restock test"))
    print(f"\nHTML view written to {path} (open it in a browser; every row expands to the raw calls)")


if __name__ == "__main__":
    demo()
