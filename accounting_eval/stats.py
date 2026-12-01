"""Statistics for noisy eval results. Pure stdlib, deterministic given a seed.

Attempts at the same scenario are correlated (an agent that misreads a document
tends to misread it every time), so treating every attempt as independent
overstates confidence. Intervals here resample *scenarios* (a cluster bootstrap)
and comparisons are *paired* by scenario.
"""

from __future__ import annotations

import math
import random
from statistics import mean


def wilson(k: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n independent trials."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    i = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(i), math.ceil(i)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


def cluster_bootstrap(groups: dict[str, list[float]], iters: int = 5000, seed: int = 0,
                      alpha: float = 0.05) -> tuple[float, float, float]:
    """Mean of per-scenario means, with a CI from resampling scenarios."""
    keys = sorted(groups)
    if not keys:
        return (float("nan"),) * 3
    per = [mean(groups[k]) for k in keys]
    rng = random.Random(seed)
    stats = sorted(mean(rng.choice(per) for _ in keys) for _ in range(iters))
    return (mean(per), _percentile(stats, alpha / 2), _percentile(stats, 1 - alpha / 2))


def scenario_ci(groups: dict[str, list[float]], iters: int = 5000, seed: int = 0) -> tuple[float, float, float]:
    """Pass-rate estimate with a conservative 95% CI for clustered attempts.

    A bootstrap over few clusters understates uncertainty, and collapses to a zero-width
    interval when every scenario has the same rate (e.g. all pass). So take the wider of
    the cluster bootstrap and a Wilson interval whose sample size is the number of
    scenarios (the effective sample size when attempts within a scenario are highly correlated).
    """
    est, lo, hi = cluster_bootstrap(groups, iters=iters, seed=seed)
    n = len(groups)
    if n == 0:
        return est, lo, hi
    wlo, whi = wilson(round(est * n, 6), n)
    return est, min(lo, wlo), max(hi, whi)


def paired_bootstrap_diff(a: dict[str, list[float]], b: dict[str, list[float]], iters: int = 5000,
                          seed: int = 0, alpha: float = 0.05) -> tuple[float, float, float, int]:
    """Mean per-scenario difference (b - a) over shared scenarios, with a paired cluster-bootstrap CI."""
    keys = sorted(set(a) & set(b))
    if not keys:
        return (float("nan"), float("nan"), float("nan"), 0)
    diffs = [mean(b[k]) - mean(a[k]) for k in keys]
    rng = random.Random(seed)
    stats = sorted(mean(rng.choice(diffs) for _ in keys) for _ in range(iters))
    return (mean(diffs), _percentile(stats, alpha / 2), _percentile(stats, 1 - alpha / 2), len(keys))


def sign_test(a: dict[str, list[float]], b: dict[str, list[float]]) -> tuple[int, int, float]:
    """Exact two-sided sign test on per-scenario means. Returns (b_better, a_better, p)."""
    keys = sorted(set(a) & set(b))
    wins = sum(mean(b[k]) > mean(a[k]) for k in keys)
    losses = sum(mean(b[k]) < mean(a[k]) for k in keys)
    n = wins + losses
    if n == 0:
        return (0, 0, 1.0)
    tail = sum(math.comb(n, i) for i in range(0, min(wins, losses) + 1)) / 2 ** n
    return (wins, losses, min(1.0, 2 * tail))


def pass_hat_k(outcomes: list[bool], k: int) -> float | None:
    """Unbiased estimate of the chance that k fresh attempts at a scenario ALL pass.

    For live books, reliability matters more than best-of-k: an agent that passes
    80% of single attempts passes all of 5 attempts only ~33% of the time.
    """
    n, c = len(outcomes), sum(outcomes)
    if n < k:
        return None
    return math.comb(c, k) / math.comb(n, k)
