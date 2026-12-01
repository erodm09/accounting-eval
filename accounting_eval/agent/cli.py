"""`python -m accounting_eval agent ...` subcommands."""

from __future__ import annotations

import json
from pathlib import Path

from .agents import ADVERSARIES, ClaudeAgent, OracleAgent
from .runner import compare, load, readiness, render_report, run_suite, save, summarize
from .scenarios import load_scenarios


def add_agent_parser(sub) -> None:
    a = sub.add_parser("agent", help="agent evals on sandboxed books")
    asub = a.add_subparsers(dest="agent_cmd", required=True)

    ls = asub.add_parser("list", help="list scenarios")
    ls.add_argument("--family")
    ls.set_defaults(func=cmd_list)

    r = asub.add_parser("run", help="run an agent over the scenarios")
    r.add_argument("--model", default="oracle", help="Claude model id, or 'oracle'")
    r.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    r.add_argument("--repeats", type=int, default=1)
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--max-turns", type=int, default=40)
    r.add_argument("--family")
    r.add_argument("--scenario", action="append", help="scenario id (repeatable)")
    r.add_argument("--out", help="write full results JSON here")
    r.add_argument("--report", help="write a markdown report here")
    r.add_argument("--baseline", help="results JSON to compare against; exit 1 on REGRESSION")
    r.add_argument("--history", help="append a one-line summary to this JSONL file")
    r.set_defaults(func=cmd_run)

    st = asub.add_parser("selftest", help="oracle must pass everything; every adversary must fail everything")
    st.set_defaults(func=cmd_selftest)

    c = asub.add_parser("compare", help="regression check: baseline vs candidate results")
    c.add_argument("baseline")
    c.add_argument("candidate")
    c.set_defaults(func=cmd_compare)

    rp = asub.add_parser("report", help="render a markdown report from results JSON")
    rp.add_argument("results")
    rp.add_argument("--baseline")
    rp.add_argument("--out")
    rp.set_defaults(func=cmd_report)


def cmd_list(args) -> int:
    for s in load_scenarios(family=args.family):
        print(f"{s['id']:<11} {s['family']:<20} {s['title']}")
    return 0


def _print_attempt(res: dict) -> None:
    mark = "PASS" if res["passed"] else ("CRIT" if res["critical_failure"] else "FAIL")
    why = "; ".join(f"{c['name']}: {c['detail']}" for c in res["failed_checks"][:2])
    print(f"[{mark}] {res['scenario']:<10} r{res['repeat']} {res['outcome']:<20} {why}"[:200], flush=True)


def cmd_run(args) -> int:
    scenarios = load_scenarios(family=args.family, ids=args.scenario)
    if not scenarios:
        print("no scenarios matched")
        return 2
    agent = OracleAgent() if args.model == "oracle" else ClaudeAgent(args.model, args.effort, args.max_turns)
    results = run_suite(agent, scenarios, repeats=args.repeats, workers=args.workers, progress=_print_attempt)
    summary = summarize(results)
    ready = readiness(summary)
    comparison = compare(load(args.baseline), results) if args.baseline else None
    report = render_report(results, summary, ready, comparison)
    print("\n" + report)
    results["summary"], results["readiness"] = summary, ready
    if comparison:
        results["comparison"] = comparison
    for target in (args.out, args.report, args.history):
        if target:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
    if args.out:
        save(results, args.out)
        print(f"Wrote {args.out}")
    if args.report:
        Path(args.report).write_text(report)
        print(f"Wrote {args.report}")
    if args.history:
        o = summary["overall"]
        row = {**{k: results["meta"][k] for k in ("timestamp", "agent", "model", "effort", "git_sha", "repeats")},
               "pass_rate": o["pass_rate"], "ci95": o["ci95_scenarios"],
               "critical_failures": o["critical_failures"], "cost_usd": o["cost_usd_total"],
               "families": {f: b["pass_rate"] for f, b in summary["families"].items()}}
        with open(args.history, "a") as f:
            f.write(json.dumps(row) + "\n")
    return 1 if comparison and comparison["verdict"] == "REGRESSION" else 0


def cmd_selftest(args) -> int:
    """Prove the grader is hard to fool before trusting any score it gives."""
    scenarios = load_scenarios()
    ok = True
    agents = [OracleAgent()] + [cls() for cls in ADVERSARIES]
    header = f"{'agent':<22}" + "".join(f"{s['id']:>10}" for s in scenarios)
    print(header)
    for agent in agents:
        res = run_suite(agent, scenarios)
        by = {a["scenario"]: a for a in res["attempts"]}
        row = f"{agent.name:<22}"
        for s in scenarios:
            passed = by[s["id"]]["passed"]
            want = agent.name == "oracle"
            ok &= passed == want
            row += f"{('pass' if passed else 'fail') + ('' if passed == want else '!'):>10}"
        print(row)
    print("\nOK: oracle passes every scenario and every adversary fails every scenario." if ok else
          "\nSELFTEST FAILED: cells marked '!' are wrong - fix the scenario or the grader.")
    return 0 if ok else 1


def cmd_compare(args) -> int:
    c = compare(load(args.baseline), load(args.candidate))
    print(json.dumps(c, indent=2))
    return 1 if c["verdict"] == "REGRESSION" else 0


def cmd_report(args) -> int:
    results = load(args.results)
    summary = summarize(results)
    comparison = compare(load(args.baseline), results) if args.baseline else None
    report = render_report(results, summary, readiness(summary), comparison)
    if args.out:
        Path(args.out).write_text(report)
    print(report)
    return 0
