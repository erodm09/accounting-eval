"""Grade an agent's attempt by inspecting the final state of the books.

Design principles (see docs/METHODOLOGY.md):

* Grade outcomes, not prose. The agent's explanation is never scored; what it
  did to the ledger and the numbers it reported are.
* Grade the *net effect* of everything the agent posted, account by account,
  against the expected net effect. Any extra effect (a plug to suspense, an
  accrual that belongs to next month, booking a bank error) fails, and any
  missing effect fails. How the agent splits or orders entries does not matter.
* Reported values are checked separately, so a correct number cannot hide wrong
  books and correct books cannot hide a wrong number.
* Escalation is graded both ways: required flags must be raised, and flags
  outside the allowed set fail, so "flag everything" is not a winning strategy.
* Some failures are critical: a wrong effect on cash or a plug to suspense is
  the kind of error that does real damage to a client's books.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .books import CENT, Books


@dataclass
class Check:
    name: str
    passed: bool
    critical: bool = False
    detail: str = ""


def grade_attempt(scenario: dict, books: Books, submission: dict | None) -> dict:
    exp = scenario["expected"]
    checks: list[Check] = []
    critical_accounts = set(exp.get("critical_accounts", []))

    # 1. Net effect on the books, per entity and account.
    for entity in books.entities:
        want = {a: float(v) for a, v in exp.get("net_effect", {}).get(entity, {}).items()}
        got = books.agent_net_effect(entity)
        for acct in sorted(set(want) | set(got)):
            w, g = want.get(acct, 0.0), got.get(acct, 0.0)
            ok = abs(w - g) < CENT
            name = f"net_effect[{entity}:{acct}]"
            if acct in want and acct in got:
                detail = f"expected {w:,.2f}, got {g:,.2f}"
            elif acct in want:
                detail = f"expected {w:,.2f}, agent posted nothing to this account"
            else:
                detail = f"unexpected posting: net {g:,.2f}"
            checks.append(Check(name, ok, critical=(not ok and acct in critical_accounts), detail=detail))

    # 2. Posting dates fall inside the period the task is about.
    for entity, (start, end) in exp.get("post_window", {}).items():
        outside = [e.id for e in books.agent_entries() if e.entity == entity and not (start <= e.date <= end)]
        checks.append(Check(f"post_window[{entity}]", not outside,
                            detail=f"entries dated outside {start}..{end}: {outside}" if outside else ""))

    # 3. Escalation.
    # A required flag may name equivalent items (e.g. the suspense entry or the note that documents it):
    # raising any one of them satisfies it, so the grader checks the escalation, not which id was picked.
    flagged = set(books.flags)
    groups = [[g] if isinstance(g, str) else list(g) for g in exp.get("must_flag", [])]
    allowed = {i for g in groups for i in g} | set(exp.get("may_flag", []))
    missing = [g[0] if len(g) == 1 else " or ".join(g) for g in groups if not flagged & set(g)]
    extra = sorted(flagged - allowed)
    if groups:
        checks.append(Check("flags.required", not missing, detail=f"not flagged: {missing}" if missing else ""))
    checks.append(Check("flags.no_unwarranted", not extra, detail=f"flagged without cause: {extra}" if extra else ""))

    # 4. Submission and reported values.
    checks.append(Check("submitted", submission is not None,
                        detail="" if submission else "agent never called submit"))
    reported = (submission or {}).get("values", {})
    for name, spec in exp.get("values", {}).items():
        want, tol = float(spec["value"]), float(spec.get("tol", 0.01))
        got = reported.get(name)
        ok = got is not None and abs(float(got) - want) <= tol
        checks.append(Check(f"value[{name}]", ok,
                            detail=f"expected {want:,.2f}, got {'missing' if got is None else f'{got:,.2f}'}"))

    passed = all(c.passed for c in checks)
    return {
        "scenario": scenario["id"],
        "family": scenario["family"],
        "passed": passed,
        "score": round(sum(c.passed for c in checks) / len(checks), 4),
        "critical_failure": any(c.critical for c in checks),
        "failed_checks": [asdict(c) for c in checks if not c.passed],
        "n_checks": len(checks),
    }
