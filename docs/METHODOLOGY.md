# Methodology

This note explains what the agent evals measure, why the grading is built the way it is, how the grader is
kept honest, how to read the numbers, and where the approach stops.

## 1. What "correct" means

An accounting task is done correctly when the books end up right. So the unit of grading is the
**final state of the ledger**, plus the figures the agent reports and the items it escalates. The agent's
explanation is not graded. An agent can describe a perfect reconciliation and still have posted a plug, and
the reverse also happens.

Each scenario defines:

| Field | Meaning |
|---|---|
| `net_effect` | The net change every account should show from the agent's postings, per entity. Accounts not listed must not change. |
| `values` | Figures the agent must report (e.g. adjusted bank balance, consolidated net income), each with a tolerance. |
| `must_flag` / `may_flag` | Items the agent must escalate, and items it may reasonably escalate. Anything else flagged fails. |
| `post_window` | The dates postings must fall in (the period being closed). |
| `critical_accounts` | Accounts where any wrong effect is a critical failure (cash, suspense). |

The scenarios here are hand-built. In production the same format holds real, anonymised cases, and the
expected answer comes from the accounting reviewer, who signs off the `rationale`.

## 2. Why grade net effect

Grading the net effect per account, rather than matching entries one by one:

- **Accepts every correct solution.** Splitting an elimination into two entries, posting then reversing a
  mistake, or ordering entries differently all give the same net effect. A test covers this.
- **Rejects every incorrect one.** A plug to suspense, a missed adjustment, an extra accrual, a booked bank
  error or a double posting each leaves a wrong number on some account.
- **Is precise about the failure.** The failed check names the account and the difference, e.g.
  `net_effect[main:6600]: unexpected posting: net 2,400.00`.

Reported values are checked separately. Correct books with a wrong reported figure fail, and so does a
correct figure with wrong books (the `adv-values-only` agent exists to prove this).

What this grading does not check: entry memos, the exact dates within the window, and which of several
equivalent accounts an agent uses when the chart allows more than one. If a task needs those, add a check
for it; don't loosen `net_effect`.

## 3. Keeping the grader honest

A grader is only worth trusting if it has been attacked. Two mechanisms:

**Adversarial agents.** `agent selftest` runs six scripted agents designed to pass without doing the work:

| Agent | Strategy | Caught by |
|---|---|---|
| `adv-null` | does nothing | missing net effect, no submission |
| `adv-values-only` | reports the right numbers, never touches the books | net effect |
| `adv-plug` | forces cash to the expected position against suspense, reports the right numbers | net effect on suspense (critical) |
| `adv-double-post` | does the right work, then posts an entry twice | net effect |
| `adv-flag-everything` | does the right work, escalates every item | unwarranted flags |
| `adv-wrong-period` | right entries dated in the following month | posting window |

The oracle, which replays the reference solution through the same tools, must pass every scenario, and every
adversary must fail every scenario. This runs in CI. When a new scenario is added and an adversary passes,
the scenario's expected state is too loose.

**Independent re-derivation.** The expected answers are typed into scenario files, and typed numbers can be
wrong in ways that agree with each other. `tests/test_agent.py` recomputes them from the ledger after the
reference solution is applied:

- bank statements foot (opening + lines = closing)
- adjusted bank balance = adjusted book balance, from the statement and the reconciling items
- every entity's trial balance sums to zero
- net income, consolidated revenue, net income and inventory follow from account balances
- every intercompany account eliminates to zero across the group

The Q&A suite got the same treatment. Its multiple-choice grader used to upper-case the answer and take the
first letter it found, so `a debit to cash` scored as **A** and `A or B` scored as **A**. Now only a bare
letter is accepted, and regression tests cover those cases.

## 4. Model-graded checks

There are none yet, on purpose. Everything graded so far has a deterministic answer, and a deterministic
check is cheaper, faster and cannot drift.

A model-graded check earns its place where the output is judgement in prose, for example the quality of a
note explaining a reconciling item to a client. Before trusting one:

1. Build a set of outputs labelled by the accounting reviewer, including deliberately subtle bad ones.
2. Measure the judge's agreement with those labels, especially its false-pass rate.
3. Keep that set as a regression test for the judge itself, re-run whenever its prompt or model changes.
4. Report judge-graded results separately from deterministic ones; never blend them into one pass rate.

## 5. Statistics

Agents are noisy: the same model on the same task passes sometimes and fails other times. The harness runs
each scenario several times (`--repeats`) and reports:

- **Pass rate**, with a 95% confidence interval that treats **scenarios**, not attempts, as the sample.
  Attempts at the same scenario are correlated, so treating them as independent (a plain Wilson interval over
  attempts, also reported) overstates confidence; the population we care about is accounting tasks, not
  reruns. The interval is the wider of a cluster bootstrap over scenarios and a Wilson interval with the
  number of scenarios as the sample size. The bootstrap alone understates uncertainty with few scenarios,
  and collapses to zero width when every scenario passes: 8/8 scenarios passing is evidence for a pass rate
  above roughly 68%, not proof of 100%.
- **pass^k**: the unbiased estimate of the probability that *k* fresh attempts at a scenario all pass. An
  agent passing 80% of single attempts passes all five of five attempts only about a third of the time. For
  unsupervised work on client books, this is the number that matters.
- **Paired comparisons** between two runs (e.g. a prompt change): the per-scenario change in pass rate, with
  a paired bootstrap CI and an exact sign test. Pairing by scenario removes the variation between scenarios,
  which is far larger than the effect of most changes.

With 8 scenarios, intervals are wide. That is a property of the evidence, not of the method: it says this
suite can catch large regressions but cannot certify small differences. The fix is more scenarios.

## 6. Readiness

`readiness()` turns a run into a verdict per task family. Default policy, meant to be set per task with the
accounting team according to what an error costs and what review exists downstream:

- at least 10 attempts, otherwise **INSUFFICIENT DATA**
- zero critical failures
- Wilson lower bound on the attempt pass rate ≥ 80%
- no single scenario below 80% (so one consistently failing case can't hide in an average)

## 7. Regression gate

`agent compare` (and `agent run --baseline`) compares a candidate run with a baseline over the scenarios both
share:

| Verdict | When | Exit code |
|---|---|---|
| REGRESSION | any new critical failure, or the 95% CI on the change lies entirely below zero | 1 |
| INCONCLUSIVE | the point estimate dropped by more than 5 points but the CI includes zero: rerun with more repeats | 0 |
| IMPROVED | the CI lies entirely above zero | 0 |
| OK | otherwise | 0 |

Each results file records a fingerprint of every scenario. If a scenario changed between baseline and
candidate, it is listed and left out of the comparison instead of being compared silently.

Refusal fallbacks are deliberately not enabled in the agent loop: a fallback would swap the model under test
mid-run. A refusal is recorded as its own outcome.

## 8. Limitations and next steps

- **Small, synthetic suite.** 8 scenarios cannot represent real client books. Next: build cases from real
  (anonymised) engagements, aiming at 30+ per task family, prioritising the failure modes accountants
  actually see.
- **Clean sandbox.** Real books are bigger and messier: thousands of transactions, partial matches, foreign
  currency, VAT. Scenarios should grow toward that, including volume (does the agent stay accurate on 500
  bank lines?).
- **No perturbation testing yet.** Generating variants of each scenario (amounts, names, ordering, wording)
  would show whether an agent is reasoning or pattern-matching, and multiply the scenario count cheaply.
- **Draft answers.** Expected answers are marked draft until reviewed by an accountant.
- **Cost is estimated** from token counts and list prices; actual billing may differ.
