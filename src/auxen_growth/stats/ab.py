"""A/B testing and small-sample statistics. Pure functions: numbers in, numbers out, no database.

Business question: is a difference between two groups real, or could it easily be luck?
Why it matters:    Auxen has very little data, where luck can look like a big win.
How to read it:    always read n and the confidence interval (CI) first. A wide CI means "we do not know yet".
                   An interval for a DIFFERENCE that includes 0 means the data cannot rule out "no difference".
"""
import math

import numpy as np
import pandas as pd
from scipy import stats


def _z(alpha: float) -> float:
    return float(stats.norm.ppf(1 - alpha / 2))


# ---------- proportions (win rate, conversion rate) ----------

def wilson_ci(successes: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Confidence interval for a proportion. Behaves sensibly with small n and with 0% or 100%."""
    if n <= 0:
        return (math.nan, math.nan)
    if not 0 <= successes <= n:
        raise ValueError("successes must be between 0 and n")
    z = _z(alpha)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def two_proportion_test(x_a: int, n_a: int, x_b: int, n_b: int, alpha: float = 0.05) -> dict:
    """Compare two proportions. effect = B minus A.

    Uses the z-test, or Fisher's exact test when any expected count is below 5.
    The CI of the difference is Newcombe's method (built from the two Wilson intervals).
    """
    if n_a <= 0 or n_b <= 0:
        raise ValueError("both groups need at least one observation")
    p_a, p_b = x_a / n_a, x_b / n_b
    pooled = (x_a + x_b) / (n_a + n_b)
    smallest_expected = min(n_a * pooled, n_a * (1 - pooled), n_b * pooled, n_b * (1 - pooled))
    if smallest_expected < 5:
        p_value = float(stats.fisher_exact([[x_a, n_a - x_a], [x_b, n_b - x_b]]).pvalue)
        test_name = "fisher_exact"
    else:
        se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
        p_value = float(2 * stats.norm.sf(abs((p_b - p_a) / se)))
        test_name = "two_proportion_z"
    lo_a, hi_a = wilson_ci(x_a, n_a, alpha)
    lo_b, hi_b = wilson_ci(x_b, n_b, alpha)
    diff = p_b - p_a
    return {
        "rate_a": p_a, "rate_b": p_b, "effect_abs": diff,
        "effect_rel": diff / p_a if p_a else math.nan,
        "ci_low": diff - math.sqrt((p_b - lo_b) ** 2 + (hi_a - p_a) ** 2),
        "ci_high": diff + math.sqrt((hi_b - p_b) ** 2 + (p_a - lo_a) ** 2),
        "p_value": p_value, "test_name": test_name,
    }


def relative_uplift_ci(x_a: int, n_a: int, x_b: int, n_b: int, alpha: float = 0.05) -> tuple[float, float]:
    """CI for (rate B / rate A) - 1, using the log of the ratio. Undefined if either group has no successes."""
    if min(x_a, x_b) <= 0:
        return (math.nan, math.nan)
    log_ratio = math.log((x_b / n_b) / (x_a / n_a))
    se = math.sqrt(1 / x_a - 1 / n_a + 1 / x_b - 1 / n_b)
    z = _z(alpha)
    return (math.exp(log_ratio - z * se) - 1, math.exp(log_ratio + z * se) - 1)


def required_sample_size_two_prop(baseline: float, mde_abs: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Observations needed PER ARM to detect a change of mde_abs from a baseline rate."""
    p1, p2 = baseline, baseline + mde_abs
    if not (0 < p1 < 1 and 0 < p2 < 1) or mde_abs == 0:
        raise ValueError("baseline and baseline + mde_abs must be between 0 and 1, and mde_abs must not be 0")
    p_bar = (p1 + p2) / 2
    z_power = float(stats.norm.ppf(power))
    top = _z(alpha) * math.sqrt(2 * p_bar * (1 - p_bar)) + z_power * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    return math.ceil(top ** 2 / mde_abs ** 2)


def srm_check(observed: list[int], expected_ratios: list[float], alpha: float = 0.001) -> dict:
    """Sample ratio mismatch: did the groups get the share of traffic the design said they would?

    A mismatch means the randomisation or the logging is broken, so the results cannot be trusted.
    The strict alpha (0.001) is the usual choice, to avoid false alarms.
    """
    if len(observed) != len(expected_ratios) or len(observed) < 2:
        raise ValueError("give one expected ratio per observed group, and at least two groups")
    total, ratio_sum = sum(observed), sum(expected_ratios)
    expected = [total * r / ratio_sum for r in expected_ratios]
    result = stats.chisquare(observed, expected)
    return {"chi2": float(result.statistic), "p_value": float(result.pvalue),
            "mismatch": bool(result.pvalue < alpha)}


# ---------- averages (save-share rate per post) ----------

def _clean(values) -> np.ndarray:
    arr = np.asarray(values, dtype=float)
    arr = arr[~np.isnan(arr)]
    if arr.size < 2:
        raise ValueError("each group needs at least 2 values")
    return arr


def bootstrap_mean_ci(values, alpha: float = 0.05, n_boot: int = 10000, seed: int = 42) -> tuple[float, float]:
    """CI for one group's mean: resample the observed values with replacement many times."""
    arr = _clean(values)
    rng = np.random.default_rng(seed)
    means = rng.choice(arr, size=(n_boot, arr.size), replace=True).mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2, 1 - alpha / 2])
    return (float(lo), float(hi))


def bootstrap_diff_ci(a, b, alpha: float = 0.05, n_boot: int = 10000, seed: int = 42) -> tuple[float, float]:
    """Percentile bootstrap CI for mean(B) - mean(A)."""
    a, b = _clean(a), _clean(b)
    rng = np.random.default_rng(seed)
    diffs = (rng.choice(b, size=(n_boot, b.size), replace=True).mean(axis=1)
             - rng.choice(a, size=(n_boot, a.size), replace=True).mean(axis=1))
    lo, hi = np.quantile(diffs, [alpha / 2, 1 - alpha / 2])
    return (float(lo), float(hi))


def permutation_test(a, b, n_perm: int = 10000, seed: int = 42) -> float:
    """Two-sided p-value: how often does shuffling the A/B labels give a gap at least as big as the real one?"""
    a, b = _clean(a), _clean(b)
    pooled = np.concatenate([a, b])
    observed = abs(b.mean() - a.mean())
    rng = np.random.default_rng(seed)
    shuffled = rng.permuted(np.tile(pooled, (n_perm, 1)), axis=1)
    gaps = np.abs(shuffled[:, a.size:].mean(axis=1) - shuffled[:, :a.size].mean(axis=1))
    # +1 on both sides: the real labelling is itself one possible shuffle, so p is never exactly 0
    return float((np.sum(gaps >= observed - 1e-12) + 1) / (n_perm + 1))


def mann_whitney(a, b) -> float:
    """Two-sided Mann-Whitney p-value. Compares ranks, so one viral post cannot dominate it."""
    a, b = _clean(a), _clean(b)
    return float(stats.mannwhitneyu(a, b, alternative="two-sided").pvalue)


def power_simulation(values, rel_effect: float, n_per_arm: int, alpha: float = 0.05,
                     n_sim: int = 1000, n_perm: int = 999, seed: int = 42) -> float:
    """Share of simulated experiments that detect an effect of rel_effect (0.5 means B is 50% higher).

    Each simulation draws both arms from past values, multiplies arm B by (1 + rel_effect),
    and runs the same permutation test the real analysis will use.
    """
    values = _clean(values)
    rng = np.random.default_rng(seed)
    a = rng.choice(values, size=(n_sim, n_per_arm), replace=True)
    b = rng.choice(values, size=(n_sim, n_per_arm), replace=True) * (1 + rel_effect)
    pooled = np.concatenate([a, b], axis=1)
    # One set of random label shuffles, reused for every simulation (much faster, equally valid)
    order = rng.permuted(np.tile(np.arange(2 * n_per_arm), (n_perm, 1)), axis=1)
    in_b = np.zeros((n_perm, 2 * n_per_arm))
    np.put_along_axis(in_b, order[:, n_per_arm:], 1.0, axis=1)
    total = pooled.sum(axis=1, keepdims=True)
    sum_b = pooled @ in_b.T
    gaps = np.abs(sum_b - (total - sum_b)) / n_per_arm
    observed = np.abs(b.mean(axis=1) - a.mean(axis=1))[:, None]
    p_values = (np.sum(gaps >= observed - 1e-12, axis=1) + 1) / (n_perm + 1)
    return float(np.mean(p_values < alpha))


def minimum_detectable_effect(values, n_per_arm: int, alpha: float = 0.05, power: float = 0.8,
                              max_effect: float = 3.0, step: float = 0.1, n_sim: int = 1000,
                              seed: int = 42) -> float | None:
    """Smallest relative lift (in steps of 10%) that reaches the target power. None if even 300% does not."""
    for i in range(1, int(round(max_effect / step)) + 1):
        effect = round(i * step, 4)
        if power_simulation(values, effect, n_per_arm, alpha=alpha, n_sim=n_sim, seed=seed) >= power:
            return effect
    return None


# ---------- funnel and categorical ----------

def funnel_ci_table(df: pd.DataFrame, group_col: str, min_n: int = 10, alpha: float = 0.05) -> pd.DataFrame:
    """Win rate and decided win rate per group, each with its Wilson CI. df has one row per lead.

    enough_n is True when the group has at least min_n DECIDED leads. Overlapping intervals are a
    description, not a test: with many groups, do not call differences "significant".
    """
    rows = []
    for name, part in df.groupby(group_col, dropna=False):
        leads = len(part)
        won = int((part["outcome"] == "won").sum())
        decided = int(part["outcome"].isin(["won", "lost"]).sum())
        win_lo, win_hi = wilson_ci(won, leads, alpha)
        dec_lo, dec_hi = wilson_ci(won, decided, alpha)
        rows.append({
            group_col: name, "leads": leads, "won": won, "decided": decided,
            "win_rate": won / leads, "win_ci_low": win_lo, "win_ci_high": win_hi,
            "decided_win_rate": won / decided if decided else math.nan,
            "decided_ci_low": dec_lo, "decided_ci_high": dec_hi,
            "enough_n": decided >= min_n,
        })
    columns = [group_col, "leads", "won", "decided", "win_rate", "win_ci_low", "win_ci_high",
               "decided_win_rate", "decided_ci_low", "decided_ci_high", "enough_n"]
    out = pd.DataFrame(rows, columns=columns)
    return out.sort_values(["leads", group_col], ascending=[False, True]).reset_index(drop=True)


def cramers_v(x, y) -> float:
    """Strength of association between two categorical columns, from 0 (none) to 1 (perfect)."""
    table = pd.crosstab(pd.Series(list(x)), pd.Series(list(y)))
    n = int(table.to_numpy().sum())
    smaller = min(table.shape) - 1
    if n == 0 or smaller < 1:
        return math.nan
    chi2 = stats.chi2_contingency(table, correction=False).statistic
    return float(math.sqrt(chi2 / (n * smaller)))