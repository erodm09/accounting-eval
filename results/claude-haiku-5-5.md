# Agent eval report: `claude-haiku-5-5@high`

2026-12-01T14:16:17+00:00 · commit `6b2f8da` · 15 scenarios × 3 repeats · effort `high`

**Overall: 38/45 attempts passed (84%), 95% CI 60%–100% (scenario-level). Critical failures: 0.**

## By task family

| Family | Passed | Pass rate | 95% CI (scenarios) | pass^3 | Critical | Readiness |
|---|---|---|---|---|---|---|
| bank-reconciliation | 15/15 | 100% | 57%–100% | 100% | 0 | NOT READY |
| consolidation | 9/9 | 100% | 44%–100% | 100% | 0 | INSUFFICIENT DATA |
| month-end-close | 9/12 | 75% | 25%–100% | 75% | 0 | NOT READY |
| reporting | 5/9 | 56% | 0%–100% | 33% | 0 | INSUFFICIENT DATA |

Readiness reasons:
- **bank-reconciliation**: pass-rate lower bound 79.6% < 80%
- **consolidation**: 9 attempts < 10 required
- **month-end-close**: pass-rate lower bound 46.8% < 80%; scenarios below 80%: close-001
- **reporting**: 9 attempts < 10 required

## By scenario

| Scenario | Family | Passed | Critical | Most common failed checks |
|---|---|---|---|---|
| close-001 | month-end-close | 0/3 | 0 | `flags.no_unwarranted` ×3 |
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
| rep-003 | reporting | 0/3 | 0 | `net_effect[main:2720]` ×3, `net_effect[main:6050]` ×3, `value[input_vat]` ×3 |

## Cost and behaviour

- Outcomes: {'submitted': 45}
- Mean turns per attempt: 5.3
- Estimated cost: $0.16 total ($0.004 per attempt, list prices)

## How sure are we?

With 15 scenarios the intervals above are wide; they are reported so that a small difference is not mistaken for a real one. Repeats tighten the estimate for these scenarios but do not make up for having few of them: the population being sampled is accounting tasks, not reruns.
