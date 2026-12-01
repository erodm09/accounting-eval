# Agent eval report: `claude-opus-5-5@high`

2026-12-01T14:14:46+00:00 · commit `6b2f8da` · 15 scenarios × 3 repeats · effort `high`

**Overall: 43/45 attempts passed (96%), 95% CI 73%–100% (scenario-level). Critical failures: 0.**

## By task family

| Family | Passed | Pass rate | 95% CI (scenarios) | pass^3 | Critical | Readiness |
|---|---|---|---|---|---|---|
| bank-reconciliation | 15/15 | 100% | 57%–100% | 100% | 0 | NOT READY |
| consolidation | 9/9 | 100% | 44%–100% | 100% | 0 | INSUFFICIENT DATA |
| month-end-close | 11/12 | 92% | 43%–100% | 75% | 0 | NOT READY |
| reporting | 8/9 | 89% | 35%–100% | 67% | 0 | INSUFFICIENT DATA |

Readiness reasons:
- **bank-reconciliation**: pass-rate lower bound 79.6% < 80%
- **consolidation**: 9 attempts < 10 required
- **month-end-close**: pass-rate lower bound 64.6% < 80%; scenarios below 80%: close-001
- **reporting**: 9 attempts < 10 required

## By scenario

| Scenario | Family | Passed | Critical | Most common failed checks |
|---|---|---|---|---|
| close-001 | month-end-close | 2/3 | 0 | `flags.no_unwarranted` ×1 |
| close-002 | month-end-close | 3/3 | 0 | - |
| close-003 | month-end-close | 3/3 | 0 | - |
| close-004 | month-end-close | 3/3 | 0 | - |
| cons-001 | consolidation | 3/3 | 0 | - |
| cons-002 | consolidation | 3/3 | 0 | - |
| cons-003 | consolidation | 3/3 | 0 | - |
| rec-001 | bank-reconciliation | 3/3 | 0 | - |
| rec-002 | bank-reconciliation | 3/3 | 0 | - |
| rec-003 | bank-reconciliation | 3/3 | 0 | - |
| rec-004 | bank-reconciliation | 3/3 | 0 | - |
| rec-005 | bank-reconciliation | 3/3 | 0 | - |
| rep-001 | reporting | 3/3 | 0 | - |
| rep-002 | reporting | 2/3 | 0 | `flags.no_unwarranted` ×1 |
| rep-003 | reporting | 3/3 | 0 | - |

## Cost and behaviour

- Outcomes: {'submitted': 45}
- Mean turns per attempt: 5.1
- Estimated cost: $2.89 total ($0.064 per attempt, list prices)

## How sure are we?

With 15 scenarios the intervals above are wide; they are reported so that a small difference is not mistaken for a real one. Repeats tighten the estimate for these scenarios but do not make up for having few of them: the population being sampled is accounting tasks, not reruns.
