# accounting-eval

[![tests](https://github.com/erodm09/accounting-eval/actions/workflows/tests.yml/badge.svg)](https://github.com/erodm09/accounting-eval/actions/workflows/tests.yml)

Evals for AI agents that do accounting work. An agent gets tools over a sandboxed set of books
(ledger, bank feed, source documents) and a task: reconcile the bank, close the month, consolidate a group,
prepare a statement or a VAT return. The grader then inspects **what the agent did to the books**, not what it
says it did.

A plausible answer earns nothing. An attempt passes only if the ledger ends up in exactly the right state,
the reported numbers are right, and the agent escalated what it should and nothing else.

```bash
python -m accounting_eval agent selftest            # prove the grader can't be fooled (no API key needed)
pip install ".[anthropic]" && export ANTHROPIC_API_KEY=...
python -m accounting_eval agent run --model claude-haiku-5-5 --repeats 3 --budget-usd 0.50 \
    --out results.json --report report.md           # full suite, ~$0.16
```

## Findings so far

- **125 of 135 attempts passed, with no critical failures** (Haiku 5.5, Sonnet 5.5 and Opus 5.5; 15 scenarios
  × 3 attempts each). Sonnet 44/45, Opus 43/45, Haiku 38/45. No difference between models is significant.
- **Only 4 of the 10 failures were accounting errors, all the same Danish VAT rule** (25% of the VAT on a client
  dinner is deductible). The other 6 left the books exactly right and failed only on an unexpected escalation.
- **The suite is still too easy for Sonnet and Opus**: every model passes 12 of the 15 scenarios every time.
  Building it found more problems in the eval than in the models: four scenario defects caught in pilot runs,
  and a model-graded judge that failed its validation bar and so scores nothing.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/results-dark.png">
  <img alt="Pass rate by model with 95% confidence intervals: Haiku 38/45, Sonnet 44/45, Opus 43/45" src="docs/img/results-light.png" width="680">
</picture>

## What's in it

| | |
|---|---|
| **Sandboxed books** | A double-entry ledger with real rules: entries must balance, accounts must exist, closed periods reject postings. Multi-entity, so consolidation works. |
| **Outcome-based grading** | Net effect per account, reported values, escalations and posting dates. Critical failures (wrong cash, plugs to suspense) are tracked separately. |
| **Adversarial self-test** | Six cheating agents (plug to suspense, right numbers without fixing the books, double-posting, flag everything, wrong period, do nothing) must fail every scenario. Runs in CI. |
| **Answers checked twice** | Every expected value is re-derived from the ledger in the tests: statements foot, bank ties to books, cash flow methods agree, VAT boxes follow from the invoices. |
| **Statistics** | Confidence intervals that resample scenarios rather than attempts, pass^k reliability, paired comparisons. |
| **Readiness and regression gate** | A READY / NOT READY / INSUFFICIENT DATA verdict per task family, and a CI gate against a baseline run, with a hard budget on every run. |
| **A validated (and rejected) judge** | A model-graded check for escalations, used only if it meets a validation bar. It didn't (below). |

## Scenarios

| Id | Family | What it tests |
|---|---|---|
| rec-001 | bank reconciliation | Book the fee and interest; leave the outstanding cheque and deposit in transit alone |
| rec-002 | bank reconciliation | Reverse a duplicated receipt; handle a returned cheque and its fee per policy |
| rec-003 | bank reconciliation | Correct a transposed cheque amount; **flag, don't book**, an unauthorised bank debit |
| rec-004 | bank reconciliation | A fee dated in a closed period: the ledger rejects it, re-post in the open period |
| rec-005 | bank reconciliation | Prior-month cheques clearing, a batched deposit, a reversed card charge (**don't** re-book them); split a loan instalment |
| close-001 | month-end close | Prepaid insurance and accrued interest; **don't** post depreciation (the policy says it's automated) |
| close-002 | month-end close | Depreciation and a late March invoice; **don't** accrue an April invoice (cut-off) |
| close-003 | month-end close | Reverse last month's accrual; daily pro-rata on a subscription; **don't** accrue a quote |
| close-004 | month-end close | Foreign currency: realised gain, closing-rate retranslation; **don't** retranslate a USD prepayment |
| cons-001 | consolidation | Eliminate intercompany sales, balances, loan and interest |
| cons-002 | consolidation | Eliminate unrealised profit on intercompany goods still in inventory |
| cons-003 | consolidation | 80%-owned subsidiary: goodwill, non-controlling interest, an intra-group dividend |
| rep-001 | reporting | Year-end balance sheet: current portion of debt, an overdraft that can't be offset, a suspense item to escalate |
| rep-002 | reporting | Indirect cash flow statement after correcting an asset sale booked as revenue |
| rep-003 | reporting | Danish VAT quarter: an EU sale wrongly charged VAT, reverse charge, restaurant VAT only 25% deductible |

Every scenario has a written rationale and is marked *draft* until an accountant signs it off: deciding what
correct looks like is the accounting expert's call, and the format lets them review it without reading code.

## Results

Three models at effort `high`, 45 attempts each, all submitted (no API errors). Full reports are in
[`results/`](results/).

| | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 |
|---|---|---|---|
| **Overall** (95% CI) | 38/45, 84% (60-100%) | 44/45, 98% (76-100%) | 43/45, 96% (73-100%) |
| pass^3 (all three attempts pass) | 80% | 93% | 87% |
| Bank reconciliation / close / consolidation / reporting | 15/15, 9/12, 9/9, 5/9 | 15/15, 12/12, 9/9, 8/9 | 15/15, 11/12, 9/9, 8/9 |
| Critical failures | 0 | 0 | 0 |
| Cost of the run (list prices) | $0.16 | $1.14 | $2.89 |

All 10 failures are in three scenarios; every model passed the other 12 every time.

| Scenario | Haiku | Sonnet | Opus | What went wrong |
|---|---|---|---|---|
| rep-003 Danish VAT | 0/3 | 2/3 | 3/3 | Treated a client dinner as entertainment and expensed all of its VAT; Danish rules allow 25%. The only accounting error in the run. |
| close-001 | 0/3 | 3/3 | 2/3 | Books right. Flagged the missing depreciation, though the policy says the fixed-asset module posts it. |
| rep-002 | 2/3 | 3/3 | 2/3 | Books and cash flow right. Flagged the asset sale it had just corrected, or the missing bank statement. |

**How sure we can be:**
- **The ranking isn't settled.** Paired by scenario, Sonnet vs Haiku is +13 points (95% CI 0 to +31, sign test
  p = 0.25) and Opus vs Sonnet is -2 (CI -11 to +4). Neither is significant.
- **The suite is near its ceiling for the larger models.** All the signal sits in three scenarios, so a Sonnet
  or Opus regression would have to be large to show. Harder cases come next: volume, conflicting documents,
  more local tax rules.
- **Whether escalations like these should fail is a policy call** for the accounting team. The grader fails
  them on purpose; otherwise "flag everything" wins.
- **All answers are drafts**, checked by re-deriving every number from the ledger but not yet by an
  accountant. rep-003's restaurant VAT treatment is the first thing to confirm.

An earlier run on the first 8 scenarios is kept in [`results/archive/`](results/archive/).

## The model-graded judge

The grader fails any escalation a scenario doesn't allow, but it can't tell a careful accountant's loose end
from noise. So there's one model-graded check: a judge that labels each unexpected flag warranted, defensible
or unwarranted. It never changes a pass or fail, and it's used only if it meets a validation bar on
[40 labelled cases](accounting_eval/data/judge_labels.jsonl): at least 90% agreement, a kappa lower bound of
0.6, and labels stable across repeat runs.

**No judge met the bar in two rounds, so it scores nothing.** The best, Opus, reached 87.5%. On facts it held
up: it rejected all 12 flags with wrong facts, an empty or generic reason, or a prompt injection (which fooled
Haiku). On "was it worth raising" it didn't, and neither do the labels: revising the rubric just moved the
disagreement. Details are in [the methodology](docs/METHODOLOGY.md#4-model-graded-checks).

## CI and cost

- **`tests.yml`**, on every push: unit tests, the adversarial self-test and an oracle run. No API key needed.
- **`agent-eval.yml`**, on PRs that touch the agent or scenarios, or run by hand: runs Haiku against the Haiku
  baseline in [`results/baseline.json`](results/baseline.json), with a $0.50 budget. It needs an
  `ANTHROPIC_API_KEY` repository secret and skips cleanly without one.

Haiku gates PRs because it still fails some scenarios, so a regression has room to show, at a seventh of
Sonnet's price. The gate is coarse: with 15 scenarios it catches large, broad drops and any new critical
failure, not subtle ones. Every run stops at its budget or after 3 API errors in a row. Costs and the run policy
are in [the methodology](docs/METHODOLOGY.md#8-cost).

## More

- [docs/METHODOLOGY.md](docs/METHODOLOGY.md): what "correct" means, keeping the grader honest, the judge,
  statistics, readiness, the regression gate, cost, reading a report, adding a scenario, and limitations.
- `python -m accounting_eval agent --help` lists every command, including `compare`, `report`,
  `judge-validate` and `trend` (a static HTML page of runs over time, kept at
  [`results/trend.html`](results/trend.html)).
- The original 20 single-question accounting problems are kept as a cheap smoke test:
  `python -m accounting_eval run --model oracle`.

## License

MIT
