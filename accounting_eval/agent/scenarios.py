"""Load scenario files and normalise their compact line format."""

from __future__ import annotations

import json
from pathlib import Path

SCENARIO_DIR = Path(__file__).resolve().parent.parent / "data" / "scenarios"


def _norm_lines(lines: list) -> list[dict]:
    out = []
    for l in lines:
        if isinstance(l, dict):
            out.append(l)
        else:
            acct, dr, cr = l
            out.append({"account": str(acct), "debit": float(dr), "credit": float(cr)})
    return out


def load_scenario(path: Path | str) -> dict:
    path = Path(path)
    s = json.loads(path.read_text())
    charts = {}
    for name, ent in s["entities"].items():
        if isinstance(ent["accounts"], str) and ent["accounts"].startswith("@"):
            chart_name = ent["accounts"][1:]
            if chart_name not in charts:
                charts[chart_name] = json.loads((path.parent / f"_chart_{chart_name}.json").read_text())
            ent["accounts"] = charts[chart_name]
    for e in s.get("opening_entries", []):
        e["lines"] = _norm_lines(e["lines"])
    for e in s.get("solution", {}).get("entries", []):
        if "lines" in e:
            e["lines"] = _norm_lines(e["lines"])
    return s


def load_scenarios(directory: Path | str = SCENARIO_DIR, family: str | None = None,
                   ids: list[str] | None = None) -> list[dict]:
    out = []
    for p in sorted(Path(directory).glob("*.json")):
        if p.name.startswith("_"):
            continue
        s = load_scenario(p)
        if family and s["family"] != family:
            continue
        if ids and s["id"] not in ids:
            continue
        out.append(s)
    return out


def task_prompt(s: dict) -> str:
    """The user message the agent receives."""
    vals = ", ".join(s["required_values"])
    return (f"{s['instructions']}\n\n"
            f"Values to submit (use these exact names): {vals}.\n"
            "Use the tools to inspect the books, bank statements and documents before acting. "
            "Every posting changes the client's live books, so post only what the evidence supports. "
            "When finished, call submit exactly once.")
