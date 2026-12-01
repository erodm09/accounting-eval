"""Run agents over scenarios, summarise results, decide readiness and catch regressions."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from statistics import mean

from .. import stats
from .agents import Agent, estimate_cost
from .books import Books
from .checks import grade_attempt
from .tools import Session

HARNESS_VERSION = "2"


def scenario_fingerprint(s: dict) -> str:
    """Hash of everything that defines a scenario, so results on changed scenarios are never compared silently."""
    keep = {k: s[k] for k in ("instructions", "entities", "opening_entries", "bank_statements",
                              "documents", "expected", "required_values")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()[:12]


def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def run_attempt(agent: Agent, scenario: dict, repeat: int) -> dict:
    session = Session(Books(scenario))
    meta = agent.attempt(scenario, session)
    grade = grade_attempt(scenario, session.books, session.submission)
    model = getattr(agent, "model", None)
    return {
        **grade,
        "repeat": repeat,
        "outcome": meta.outcome,
        "turns": meta.turns,
        "tool_calls": len(session.calls),
        "tool_errors": sum(not c.ok for c in session.calls),
        "input_tokens": meta.input_tokens,
        "output_tokens": meta.output_tokens,
        "cache_read_tokens": meta.cache_read_tokens,
        "cost_usd": estimate_cost(model, meta.input_tokens, meta.output_tokens, meta.cache_read_tokens) if model else None,
        "seconds": meta.seconds,
        "error": meta.error,
        "submission": session.submission,
        **session.books.snapshot(),
        "transcript": meta.transcript,
    }


def run_suite(agent: Agent, scenarios: list[dict], repeats: int = 1, workers: int = 1,
              progress=None, budget_usd: float | None = None, max_consecutive_api_errors: int = 3) -> dict:
    """Run every scenario ``repeats`` times.

    Jobs run repeat by repeat (all scenarios once, then again), so a run stopped early still covers every
    scenario at least once where it can. A run stops starting new attempts when its estimated cost reaches
    ``budget_usd``, or after ``max_consecutive_api_errors`` API errors in a row (an exhausted credit balance
    or a bad key fails every call; there is no point paying for the rest). A stopped run is marked
    incomplete and must not be used as a result: the report says so and ``compare`` refuses it. Attempts
    already in flight finish, so with N workers the budget can be exceeded by up to N attempts.
    """
    import threading
    jobs = [(s, r) for r in range(repeats) for s in scenarios]
    attempts: list[dict] = []
    lock = threading.Lock()
    state = {"spent": 0.0, "api_errors_in_a_row": 0, "stopped": None}

    def job(j):
        with lock:
            if state["stopped"]:
                return None
        res = run_attempt(agent, j[0], j[1])
        with lock:
            state["spent"] += res.get("cost_usd") or 0.0
            state["api_errors_in_a_row"] = state["api_errors_in_a_row"] + 1 if res["outcome"] == "api_error" else 0
            if not state["stopped"]:
                if budget_usd is not None and state["spent"] >= budget_usd:
                    state["stopped"] = f"budget of ${budget_usd:.2f} reached (${state['spent']:.2f} spent)"
                elif state["api_errors_in_a_row"] >= max_consecutive_api_errors:
                    state["stopped"] = f"{state['api_errors_in_a_row']} API errors in a row: {res.get('error', '')[:160]}"
        return res

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for res in pool.map(job, jobs):
            if res is None:
                continue
            attempts.append(res)
            if progress:
                progress(res)
    meta = {
        "agent": agent.name,
        "model": getattr(agent, "model", None),
        "effort": getattr(agent, "effort", None),
        "repeats": repeats,
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "git_sha": _git_sha(),
        "harness_version": HARNESS_VERSION,
        "scenarios": {s["id"]: scenario_fingerprint(s) for s in scenarios},
    }
    if state["stopped"]:
        meta["incomplete"] = {"reason": state["stopped"], "attempts_run": len(attempts), "attempts_planned": len(jobs)}
    if budget_usd is not None:
        meta["budget_usd"] = budget_usd
    return {"meta": meta, "attempts": attempts}


# ---------------------------------------------------------------- summarising

def _by_scenario(attempts: list[dict], key: str = "passed") -> dict[str, list[float]]:
    g: dict[str, list[float]] = defaultdict(list)
    for a in attempts:
        g[a["scenario"]].append(float(a[key]))
    return dict(g)


def _block(attempts: list[dict], k: int) -> dict:
    n = len(attempts)
    passes = sum(a["passed"] for a in attempts)
    groups = _by_scenario(attempts)
    est, lo, hi = stats.scenario_ci(groups)
    phk = [stats.pass_hat_k([bool(x) for x in v], k) for v in groups.values()]
    phk = [x for x in phk if x is not None]
    costs = [a["cost_usd"] for a in attempts if a.get("cost_usd") is not None]
    return {
        "attempts": n,
        "scenarios": len(groups),
        "passes": passes,
        "pass_rate": round(passes / n, 4) if n else None,
        "ci95_scenarios": [round(lo, 4), round(hi, 4)],
        "ci95_wilson_attempts": [round(x, 4) for x in stats.wilson(passes, n)],
        f"pass^{k}": round(mean(phk), 4) if phk else None,
        "critical_failures": sum(a["critical_failure"] for a in attempts),
        "mean_check_score": round(mean(a["score"] for a in attempts), 4) if n else None,
        "outcomes": dict(Counter(a["outcome"] for a in attempts)),
        "mean_turns": round(mean(a["turns"] for a in attempts), 1) if n else None,
        "cost_usd_total": round(sum(costs), 4) if costs else None,
    }


def summarize(results: dict) -> dict:
    atts = results["attempts"]
    k = max(1, min(results["meta"].get("repeats", 1), 5))
    fams: dict[str, list[dict]] = defaultdict(list)
    scen: dict[str, list[dict]] = defaultdict(list)
    for a in atts:
        fams[a["family"]].append(a)
        scen[a["scenario"]].append(a)
    return {
        "k": k,
        "overall": _block(atts, k),
        "families": {f: _block(v, k) for f, v in sorted(fams.items())},
        "scenarios": {
            s: {"family": v[0]["family"], "passes": sum(a["passed"] for a in v), "attempts": len(v),
                "critical_failures": sum(a["critical_failure"] for a in v),
                "common_failed_checks": Counter(c["name"] for a in v for c in a["failed_checks"]).most_common(3)}
            for s, v in sorted(scen.items())
        },
    }


# ---------------------------------------------------------------- readiness

DEFAULT_READINESS = {
    "min_attempts": 10,          # below this, there is not enough evidence either way
    "min_pass_rate_lower": 0.80, # Wilson lower bound on attempt pass rate
    "min_scenario_pass_rate": 0.80,  # no single scenario may be a consistent failure
    "max_critical_failures": 0,  # one wrong cash posting or suspense plug blocks release
}


def readiness(summary: dict, policy: dict | None = None) -> dict[str, dict]:
    """Per task family: READY / NOT READY / INSUFFICIENT DATA, with the reasons.

    The thresholds are placeholders: in practice they are set per task with the
    accounting team, based on what an error costs and what review exists downstream.
    """
    p = {**DEFAULT_READINESS, **(policy or {})}
    out = {}
    for fam, b in summary["families"].items():
        reasons = []
        if b["attempts"] < p["min_attempts"]:
            out[fam] = {"verdict": "INSUFFICIENT DATA",
                        "reasons": [f"{b['attempts']} attempts < {p['min_attempts']} required"]}
            continue
        if b["critical_failures"] > p["max_critical_failures"]:
            reasons.append(f"{b['critical_failures']} critical failure(s)")
        lo = b["ci95_wilson_attempts"][0]
        if lo < p["min_pass_rate_lower"]:
            reasons.append(f"pass-rate lower bound {lo:.1%} < {p['min_pass_rate_lower']:.0%}")
        weak = [s for s, v in summary["scenarios"].items()
                if v["family"] == fam and v["passes"] / v["attempts"] < p["min_scenario_pass_rate"]]
        if weak:
            reasons.append(f"scenarios below {p['min_scenario_pass_rate']:.0%}: {', '.join(weak)}")
        out[fam] = {"verdict": "NOT READY" if reasons else "READY", "reasons": reasons}
    return out


# ---------------------------------------------------------------- regression gate

def compare(baseline: dict, candidate: dict, max_drop: float = 0.05) -> dict:
    """Decide whether the candidate regressed against the baseline.

    REGRESSION     - new critical failures, or the paired 95% CI on the change in
                     per-scenario pass rate lies entirely below zero.
    INCONCLUSIVE   - the point estimate dropped by more than ``max_drop`` but the CI
                     includes zero: rerun with more repeats before shipping.
    OK / IMPROVED  - otherwise.
    Results over different scenario versions are flagged, not silently compared.
    """
    for name, r in (("baseline", baseline), ("candidate", candidate)):
        if r["meta"].get("incomplete"):
            return {"verdict": "INCOMPLETE", "reason": f"{name} run stopped early: {r['meta']['incomplete']['reason']}",
                    "scenarios_compared": 0, "scenarios_changed_since_baseline": [], "pass_rate_change": None,
                    "ci95": None, "sign_test": None, "critical_failures": None, "newly_failing_scenarios": []}
    bs, cs = baseline["meta"]["scenarios"], candidate["meta"]["scenarios"]
    changed = sorted(s for s in set(bs) & set(cs) if bs[s] != cs[s])
    shared = sorted((set(bs) & set(cs)) - set(changed))
    a = {k: v for k, v in _by_scenario(baseline["attempts"]).items() if k in shared}
    b = {k: v for k, v in _by_scenario(candidate["attempts"]).items() if k in shared}
    diff, lo, hi, n = stats.paired_bootstrap_diff(a, b)
    wins, losses, p = stats.sign_test(a, b)
    crit_a = sum(x["critical_failure"] for x in baseline["attempts"] if x["scenario"] in shared)
    crit_b = sum(x["critical_failure"] for x in candidate["attempts"] if x["scenario"] in shared)
    newly_failing = sorted(s for s in shared if mean(a[s]) == 1.0 and mean(b[s]) < 1.0)

    if crit_b > crit_a or (n and hi < 0):
        verdict = "REGRESSION"
    elif n and diff < -max_drop:
        verdict = "INCONCLUSIVE"
    elif n and lo > 0:
        verdict = "IMPROVED"
    else:
        verdict = "OK"
    return {
        "verdict": verdict,
        "scenarios_compared": n,
        "scenarios_changed_since_baseline": changed,
        "pass_rate_change": round(diff, 4) if n else None,
        "ci95": [round(lo, 4), round(hi, 4)] if n else None,
        "sign_test": {"candidate_better": wins, "baseline_better": losses, "p": round(p, 4)},
        "critical_failures": {"baseline": crit_a, "candidate": crit_b},
        "newly_failing_scenarios": newly_failing,
    }


# ---------------------------------------------------------------- report

def _pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def render_report(results: dict, summary: dict, ready: dict, comparison: dict | None = None) -> str:
    m, k = results["meta"], summary["k"]
    o = summary["overall"]
    lines = [
        f"# Agent eval report: `{m['agent']}`",
        "",
        f"{m['timestamp']} · commit `{m['git_sha']}` · {len(m['scenarios'])} scenarios × {m['repeats']} repeats"
        + (f" · effort `{m['effort']}`" if m.get("effort") else ""),
        "",
        *([f"> **INCOMPLETE RUN - do not use these numbers.** Stopped after {m['incomplete']['attempts_run']} of "
            f"{m['incomplete']['attempts_planned']} attempts: {m['incomplete']['reason']}.", ""]
          if m.get("incomplete") else []),
        f"**Overall: {o['passes']}/{o['attempts']} attempts passed ({_pct(o['pass_rate'])}), "
        f"95% CI {_pct(o['ci95_scenarios'][0])}–{_pct(o['ci95_scenarios'][1])} "
        f"(scenario-level). Critical failures: {o['critical_failures']}.**",
        "",
        "## By task family",
        "",
        f"| Family | Passed | Pass rate | 95% CI (scenarios) | pass^{k} | Critical | Readiness |",
        "|---|---|---|---|---|---|---|",
    ]
    for fam, b in summary["families"].items():
        r = ready.get(fam, {})
        lines.append(f"| {fam} | {b['passes']}/{b['attempts']} | {_pct(b['pass_rate'])} | "
                     f"{_pct(b['ci95_scenarios'][0])}–{_pct(b['ci95_scenarios'][1])} | "
                     f"{_pct(b.get(f'pass^{k}'))} | {b['critical_failures']} | {r.get('verdict', '')} |")
    not_ready = {f: r for f, r in ready.items() if r["reasons"]}
    if not_ready:
        lines += ["", "Readiness reasons:"] + [f"- **{f}**: {'; '.join(r['reasons'])}" for f, r in not_ready.items()]
    lines += ["", "## By scenario", "", "| Scenario | Family | Passed | Critical | Most common failed checks |",
              "|---|---|---|---|---|"]
    for s, v in summary["scenarios"].items():
        fails = ", ".join(f"`{n}` ×{c}" for n, c in v["common_failed_checks"]) or "-"
        lines.append(f"| {s} | {v['family']} | {v['passes']}/{v['attempts']} | {v['critical_failures']} | {fails} |")
    if o.get("cost_usd_total") is not None or o.get("mean_turns"):
        lines += ["", "## Cost and behaviour", "",
                  f"- Outcomes: {o['outcomes']}",
                  f"- Mean turns per attempt: {o['mean_turns']}"]
        if o.get("cost_usd_total") is not None:
            lines.append(f"- Estimated cost: ${o['cost_usd_total']:.2f} total "
                         f"(${o['cost_usd_total'] / max(1, o['attempts']):.3f} per attempt, list prices)")
    if comparison and comparison["verdict"] == "INCOMPLETE":
        lines += ["", "## Against baseline", "", f"**Verdict: INCOMPLETE** ({comparison['reason']})."]
    elif comparison:
        c = comparison
        lines += ["", "## Against baseline", "",
                  f"**Verdict: {c['verdict']}**. Change in per-scenario pass rate: "
                  f"{c['pass_rate_change']:+.0%} (95% CI {c['ci95'][0]:+.0%} to {c['ci95'][1]:+.0%}) "
                  f"over {c['scenarios_compared']} scenarios. Critical failures {c['critical_failures']['baseline']} → "
                  f"{c['critical_failures']['candidate']}." if c["scenarios_compared"] else
                  f"**Verdict: {c['verdict']}** (no comparable scenarios)."]
        if c["newly_failing_scenarios"]:
            lines.append(f"Newly failing: {', '.join(c['newly_failing_scenarios'])}.")
        if c["scenarios_changed_since_baseline"]:
            lines.append(f"Not compared (scenario changed since baseline): {', '.join(c['scenarios_changed_since_baseline'])}.")
    lines += ["", "## How sure are we?", "",
              f"With {o['scenarios']} scenarios the intervals above are wide; they are reported so that a small "
              "difference is not mistaken for a real one. Repeats tighten the estimate for these scenarios but do "
              "not make up for having few of them: the population being sampled is accounting tasks, not reruns.", ""]
    return "\n".join(lines)


def save(results: dict, path: Path | str) -> None:
    Path(path).write_text(json.dumps(results, indent=1, default=lambda o: asdict(o)))


def load(path: Path | str) -> dict:
    return json.loads(Path(path).read_text())
