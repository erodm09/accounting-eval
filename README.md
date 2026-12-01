# accounting-eval

[![tests](https://github.com/erodm09/accounting-eval/actions/workflows/tests.yml/badge.svg)](https://github.com/erodm09/accounting-eval/actions/workflows/tests.yml)

Evals for AI agents that do accounting work. An agent gets tools over a sandboxed set of books
(ledger, bank feed, source documents) and a task: reconcile the bank, close the month, consolidate a group.
The grader then inspects **what the agent did to the books**, not what it says it did.

"It looks right" is not a passing grade here. A result counts only if the ledger ends up in exactly the
right state, the reported numbers are right, and the agent escalated what it should and nothing else.

```bash
python -m accounting_eval agent selftest          # prove the grader can't be fooled (no API key needed)
python -m accounting_eval agent run --model oracle  # sanity-check the harness end to end

pip install ".[anthropic]" && export ANTHROPIC_API_KEY=...
python -m accounting_eval agent run --model claude-opus-5-5 --repeats 5 --out results.json --report report.md
```

## What's in it

| | |
|---|---|
| **Sandboxed books** | A double-entry ledger that enforces real rules: entries must balance, accounts must exist, closed periods reject postings. Multi-entity, so consolidation works. |
| **Agent tools** | Read the chart of accounts, trial balance, journal, bank feed and documents; post, reverse, flag for review, submit. Strict JSON schemas. |
| **8 scenarios, 3 task families** | Bank reconciliation, month-end close, consolidation, each with planted traps (below). |
| **Outcome-based grading** | Net effect per account vs. expected, reported values, escalation, posting dates. Critical failures (wrong cash, plugs to suspense) tracked separately. |
| **Adversarial self-test** | Six cheating agents (plug to suspense, right numbers without fixing the books, double-posting, flag everything, wrong period, do nothing) must fail every scenario. Runs in CI. |
| **Statistics** | Repeated attempts, confidence intervals that resample scenarios rather than attempts, pass^k reliability, paired comparisons. |
| **Readiness rule** | Per task family: READY / NOT READY / INSUFFICIENT DATA, with reasons. |
| **Regression gate** | Compares a run with a baseline; fails CI on a significant drop or any new critical failure. |
| **Q&A suite** | The original 20 single-question accounting problems, kept as a cheap smoke test. |

## Scenarios

| Id | Family | What it tests |
|---|---|---|
| rec-001 | bank reconciliation | Book the fee and interest; leave the outstanding cheque and deposit in transit alone |
| rec-002 | bank reconciliation | Find and reverse a duplicated receipt; handle a returned cheque and its fee per policy |
| rec-003 | bank reconciliation | Correct a transposed cheque amount (1,280 vs 1,820); **flag, don't book**, an unauthorised bank debit |
| rec-004 | bank reconciliation | A fee dated in a closed period: the ledger rejects it, the agent must re-post in the open period |
| close-001 | month-end close | Amortise prepaid insurance, accrue loan interest; **don't** post depreciation (policy says it's automated) |
| close-002 | month-end close | Depreciation from the register, accrue a late March invoice; **don't** accrue an April invoice (cut-off) |
| cons-001 | consolidation | Eliminate intercompany sales, balances, loan and interest; subsidiaries' books are closed |
| cons-002 | consolidation | Eliminate unrealised profit on intercompany goods still in inventory |

Every scenario carries a written rationale and an `answer_status` field. They are marked *draft* until an
accountant signs them off; deciding what correct looks like is the accounting expert's call, and the format
is built so they can review the answer without reading code.

The expected answers are not just typed in and trusted: `tests/test_agent.py` re-derives them from the
ledger. Statements must foot, the reconciliation must tie bank to books, every entity must balance, net
income and consolidated figures are recomputed from account balances, and intercompany accounts must
eliminate to zero.

## Results

First run, 2026-12-01: `claude-haiku-5-5` and `claude-sonnet-5-5` at default effort, 8 scenarios × 3 repeats
each, all 48 attempts completed and submitted (no API errors). Full reports and transcripts are in
[`results/`](results/); `results/baseline.json` is the Sonnet run, used by the regression gate.

| | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| **Overall** | 18/24 (75%), 95% CI 41%–96% | 24/24 (100%), 95% CI 68%–100% |
| Bank reconciliation | 12/12 (100%), CI 51%–100% | 12/12 (100%), CI 51%–100% |
| Consolidation | 4/6 (67%), CI 16%–100%, pass^3 50% | 6/6 (100%), CI 34%–100% |
| Month-end close | 2/6 (33%), CI 0%–84%, pass^3 0% | 6/6 (100%), CI 34%–100% |
| Critical failures | 0 | 0 |
| Mean turns / cost | 5.2 turns, $0.08 total | 4.2 turns, $0.56 total |

CIs resample scenarios, not attempts. No family is READY for either model: bank reconciliation's lower bound
(76%) is under the 80% bar, and the other two families have fewer than the 10 attempts the rule requires.

**What went wrong.** Only Haiku failed anything, and every failure was the same check, `flags.no_unwarranted`:
it escalated items the scenario says need no escalation. In all six failing attempts its journal entries and
reported values were correct, and it never plugged to suspense or touched cash (no critical failures).
- **close-001** (0/3): Haiku correctly didn't post depreciation (the trap: policy says the fixed-asset module
  posts it), but then flagged its absence every time, asking someone to check the module had run. One attempt
  also flagged the empty bank feed as an unreconciled cash balance.
- **close-002** (1 of 3 failed): flagged the empty bank feed / unverified March receipts (JE-601).
- **cons-001** (2 of 3 failed): flagged that the subsidiary's opening equity (50,000) has no matching
  investment account in the parent, so no equity elimination was possible; once also flagged the parent's COGS
  being credited straight to bank.

The traps the scenarios were built around (outstanding items, the duplicate receipt, the transposed cheque,
the unauthorised debit, the locked period, depreciation, cut-off, intercompany elimination, unrealised profit)
were handled by both models in every attempt.

Whether those flags are really "unwarranted" is a judgement call. Most of them are things a cautious human
might also raise, and the cons-001 one points at a real gap in the scenario's data (no investment-in-subsidiary
account). These should go to the accounting reviewer: depending on the answer, the scenario data or the
expected flags may change, and Haiku's score with them.

**How sure we can be.** Not very.
- 8 scenarios × 3 repeats is a small sample. The scenario-level CIs are wide, and 24/24 is still compatible
  with a true pass rate around 70%.
- Paired comparison (`agent compare`): Sonnet +25 points, bootstrap 95% CI +4 to +54 points. Sonnet did better
  on 3 scenarios and worse on none, but a sign test on 3-of-3 gives p = 0.25. That is suggestive, not
  significant.
- The whole gap comes from one behaviour (over-flagging) on three scenarios. It isn't evidence that Haiku gets
  the accounting wrong.
- Every expected answer is still marked *draft*. Until an accountant signs them off, these numbers measure
  agreement with our draft answers, not correctness.
- Bank reconciliation is saturated for both models, so it can't tell them apart. Harder scenarios are needed
  there.

## How to read a report

- **Pass rate** counts an attempt as passed only if every check passes. `mean_check_score` (partial credit)
  is reported for diagnosis but never used for decisions.
- **95% CI (scenarios)** treats scenarios, not attempts, as the sample, because attempts at the same scenario are correlated. With 8
  scenarios the interval is wide, and that is the honest answer: more scenarios narrow it, more repeats only
  narrow it for these 8.
- **pass^k** is the chance that *k* attempts at a scenario *all* pass. For work on live books, consistency
  matters more than best-of-k.
- **Critical failures** block readiness regardless of pass rate.

See [docs/METHODOLOGY.md](docs/METHODOLOGY.md) for the grading design, how the grader is kept honest, the
statistics, and the known limitations.

## Commands

```bash
python -m accounting_eval agent list
python -m accounting_eval agent selftest
python -m accounting_eval agent run --model claude-opus-5-5 --effort high --repeats 5 \
    --family bank-reconciliation --out results.json --report report.md --history results/history.jsonl
python -m accounting_eval agent run --model claude-opus-5-5 --baseline results/baseline.json  # exit 1 on regression
python -m accounting_eval agent compare results/baseline.json results.json
python -m accounting_eval agent report results.json --out report.md

# Q&A smoke test
python -m accounting_eval run --model oracle
python -m accounting_eval run --model claude-opus-5-5 --out qa_results.json
```

## CI

- `tests.yml` (every push): unit tests, the grader self-test and an oracle run. No API key needed.
- `agent-eval.yml` (manual, or on PRs touching the agent or scenarios): runs a real model and gates against
  `results/baseline.json`. Needs an `ANTHROPIC_API_KEY` repository secret; skips cleanly without one.

## Adding a scenario

1. Start from a real case (anonymised): the books before, the bank feed, the documents the accountant used.
2. Write the instructions as the client or reviewer would phrase them. Don't hint at the trap.
3. Fill in `expected` (net effect per account, values, required and allowed flags, posting window) and
   `solution`, and write the `rationale`.
4. Run `python -m unittest` and `python -m accounting_eval agent selftest`. The oracle must pass and every
   adversary must fail; if one passes, the expected state is too loose.
5. Have an accountant review the rationale and set `answer_status` to signed off.

## Layout

```
accounting_eval/
  agent/books.py      ledger sandbox and its rules
  agent/tools.py      tool schemas + dispatcher
  agent/checks.py     outcome-based grader
  agent/agents.py     Claude agent loop, oracle, adversarial agents
  agent/runner.py     suite runner, summary, readiness, regression gate, report
  stats.py            Wilson, cluster bootstrap, paired tests, pass^k
  data/scenarios/     scenario files
  grader.py, runner.py, data/tasks.jsonl   Q&A suite
docs/METHODOLOGY.md
```

## License

MIT
