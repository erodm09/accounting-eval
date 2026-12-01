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
    r.add_argument("--budget-usd", type=float, help="stop starting attempts once estimated cost reaches this")
    r.set_defaults(func=cmd_run)

    st = asub.add_parser("selftest", help="oracle must pass everything; every adversary must fail everything")
    st.set_defaults(func=cmd_selftest)

    c = asub.add_parser("compare", help="regression check: baseline vs candidate results")
    c.add_argument("baseline")
    c.add_argument("candidate")
    c.set_defaults(func=cmd_compare)

    jv = asub.add_parser("judge-validate", help="measure the flag judge against the labelled set")
    jv.add_argument("--judge-model", required=True)
    jv.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    jv.add_argument("--runs", type=int, default=2, help="repeat runs, to measure label flips")
    jv.add_argument("--out", help="write the validation JSON here")
    jv.set_defaults(func=cmd_judge_validate)

    jf = asub.add_parser("judge-flags", help="label unexpected flags in a results file (diagnostic only)")
    jf.add_argument("results")
    jf.add_argument("--judge-model", required=True)
    jf.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    jf.add_argument("--validation", help="judge-validate output for this judge model")
    jf.add_argument("--out", help="write the annotated JSON here")
    jf.set_defaults(func=cmd_judge_flags)

    hi = asub.add_parser("history", help="append history rows for existing results files")
    hi.add_argument("results", nargs="+")
    hi.add_argument("--out", required=True, help="history JSONL to append to")
    hi.set_defaults(func=cmd_history)

    tr = asub.add_parser("trend", help="render an HTML page of quality over time from a history JSONL")
    tr.add_argument("history")
    tr.add_argument("--out", default="results/trend.html")
    tr.set_defaults(func=cmd_trend)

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
    if args.model != "oracle":
        per = {"claude-haiku-5-5": 0.004, "claude-sonnet-5-5": 0.026, "claude-opus-5-5": 0.065}.get(args.model)
        if per:
            print(f"Estimated cost: ~${per * len(scenarios) * args.repeats:.2f} for {len(scenarios) * args.repeats} "
                  f"attempts (from the 2026-12-01 runs at effort high)"
                  + (f"; budget ${args.budget_usd:.2f}" if args.budget_usd else "; no budget set (--budget-usd)"), flush=True)
    results = run_suite(agent, scenarios, repeats=args.repeats, workers=args.workers, progress=_print_attempt,
                        budget_usd=args.budget_usd)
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
    if results["meta"].get("incomplete"):
        print(f"\nINCOMPLETE: {results['meta']['incomplete']['reason']}. Results written but not usable; "
              "no history row recorded.")
        return 3
    if args.history:
        row = history_row(results, summary)
        with open(args.history, "a") as f:
            f.write(json.dumps(row) + "\n")
    return {"REGRESSION": 1, "INCOMPLETE": 3}.get(comparison["verdict"], 0) if comparison else 0


def history_row(results: dict, summary: dict) -> dict:
    """One line per run for the trend page. ``suite`` changes whenever any scenario changes,
    so runs on different scenario sets are never drawn as one line."""
    import hashlib
    o = summary["overall"]
    fp = results["meta"]["scenarios"]
    suite = hashlib.sha256(json.dumps(fp, sort_keys=True).encode()).hexdigest()[:8]
    return {**{k: results["meta"].get(k) for k in ("timestamp", "agent", "model", "effort", "git_sha", "repeats")},
            "suite": suite, "n_scenarios": len(fp),
            "pass_rate": o["pass_rate"], "ci95": o["ci95_scenarios"],
            "critical_failures": o["critical_failures"], "cost_usd": o["cost_usd_total"],
            "families": {f: b["pass_rate"] for f, b in summary["families"].items()}}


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
    return {"REGRESSION": 1, "INCOMPLETE": 3}.get(c["verdict"], 0)


def cmd_report(args) -> int:
    results = load(args.results)
    summary = summarize(results)
    comparison = compare(load(args.baseline), results) if args.baseline else None
    report = render_report(results, summary, readiness(summary), comparison)
    if args.out:
        Path(args.out).write_text(report)
    print(report)
    return 0


def cmd_judge_validate(args) -> int:
    from .judge import FlagJudge, validate
    v = validate(FlagJudge(args.judge_model, args.effort), runs=args.runs)
    summary = {k: v[k] for k in ("judge_model", "n", "binary_accuracy", "binary_accuracy_ci95", "binary_kappa",
                                 "binary_kappa_ci95", "accuracy_3way", "kappa_3way", "flip_rate", "judge_errors",
                                 "meets_bar", "confusion")}
    print(json.dumps(summary, indent=2))
    for d in v["disagreements"]:
        print(f"- {d['id']}: labelled {d['gold']}, judge said {d['judge']}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(v, indent=1))
    return 0


def cmd_judge_flags(args) -> int:
    from .judge import FlagJudge, judge_run
    validation = load(args.validation) if args.validation else None
    out = judge_run(FlagJudge(args.judge_model, args.effort), load(args.results), validation)
    print(f"{out['agent']}: strict pass rate {out['strict_pass_rate']:.0%}; labels on unexpected flags: "
          f"{out['label_counts'] or 'none'}")
    if out["judge_validated"]:
        print(f"Diagnostic lenient pass rate (defensible flags forgiven): {out['lenient_pass_rate']:.0%}")
    else:
        print("Lenient pass rate withheld: this judge has not met the validation bar (run judge-validate).")
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=1))
    return 0


def cmd_trend(args) -> int:
    from .trend import render_trend
    rows = [json.loads(l) for l in Path(args.history).read_text().splitlines() if l.strip()]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(render_trend(rows))
    print(f"Wrote {args.out} ({len(rows)} runs)")
    return 0


def cmd_history(args) -> int:
    with open(args.out, "a") as f:
        for path in args.results:
            res = load(path)
            f.write(json.dumps(history_row(res, summarize(res))) + "\n")
    print(f"Appended {len(args.results)} row(s) to {args.out}")
    return 0
