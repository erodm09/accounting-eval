# Agent eval report: `claude-haiku-5-5@high`

2026-12-01T13:06:18+00:00 · commit `4eb3f3e` · 8 scenarios × 3 repeats · effort `high`

**Overall: 18/24 attempts passed (75%), 95% CI 41%–96% (scenario-level). Critical failures: 0.**

## By task family

| Family | Passed | Pass rate | 95% CI (scenarios) | pass^3 | Critical | Readiness |
|---|---|---|---|---|---|---|
| bank-reconciliation | 12/12 | 100% | 51%–100% | 100% | 0 | NOT READY |
| consolidation | 4/6 | 67% | 16%–100% | 50% | 0 | INSUFFICIENT DATA |
| month-end-close | 2/6 | 33% | 0%–84% | 0% | 0 | INSUFFICIENT DATA |

Readiness reasons:
- **bank-reconciliation**: pass-rate lower bound 76% < 80%
- **consolidation**: 6 attempts < 10 required
- **month-end-close**: 6 attempts < 10 required

## By scenario

| Scenario | Family | Passed | Critical | Most common failed checks |
|---|---|---|---|---|
| close-001 | month-end-close | 0/3 | 0 | `flags.no_unwarranted` ×3 |
| close-002 | month-end-close | 2/3 | 0 | `flags.no_unwarranted` ×1 |
| cons-001 | consolidation | 1/3 | 0 | `flags.no_unwarranted` ×2 |
| cons-002 | consolidation | 3/3 | 0 | - |
| rec-001 | bank-reconciliation | 3/3 | 0 | - |
| rec-002 | bank-reconciliation | 3/3 | 0 | - |
| rec-003 | bank-reconciliation | 3/3 | 0 | - |
| rec-004 | bank-reconciliation | 3/3 | 0 | - |

## Cost and behaviour

- Outcomes: {'submitted': 24}
- Mean turns per attempt: 5.2
- Estimated cost: $0.08 total ($0.003 per attempt, list prices)

## How sure are we?

With 8 scenarios the intervals above are wide; they are reported so that a small difference is not mistaken for a real one. Repeats tighten the estimate for these scenarios but do not make up for having few of them: the population being sampled is accounting tasks, not reruns.
