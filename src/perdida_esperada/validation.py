"""Validation metrics: discrimination, calibration, stability and bootstrap intervals."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from numpy.typing import ArrayLike
from scipy import stats


def auc(y: ArrayLike, score: ArrayLike) -> float:
    """Area under the ROC curve via the Mann-Whitney rank statistic (ties count one half)."""
    y = np.asarray(y, dtype=bool)
    s = np.asarray(score, dtype=float)
    n1, n0 = int(y.sum()), int((~y).sum())
    if n1 == 0 or n0 == 0:
        raise ValueError("AUC needs both classes")
    ranks = stats.rankdata(s)
    return float((ranks[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def gini(y: ArrayLike, score: ArrayLike) -> float:
    """Gini (accuracy ratio) = 2 * AUC - 1."""
    return 2.0 * auc(y, score) - 1.0


def ks(y: ArrayLike, score: ArrayLike) -> float:
    """Kolmogorov-Smirnov: max distance between the score CDFs of defaults and non-defaults."""
    y = np.asarray(y, dtype=bool)
    s = np.asarray(score, dtype=float)
    grid = np.unique(s)
    cdf1 = np.searchsorted(np.sort(s[y]), grid, side="right") / y.sum()
    cdf0 = np.searchsorted(np.sort(s[~y]), grid, side="right") / (~y).sum()
    return float(np.max(np.abs(cdf1 - cdf0)))


def brier(y: ArrayLike, pd_hat: ArrayLike) -> float:
    """Mean squared error of predicted probabilities."""
    y = np.asarray(y, dtype=float)
    p = np.asarray(pd_hat, dtype=float)
    return float(np.mean((p - y) ** 2))


def psi(expected: ArrayLike, actual: ArrayLike, eps: float = 1e-6) -> float:
    """Population stability index between two distributions given as bin shares.

    PSI = sum_i (a_i - e_i) * ln(a_i / e_i). Shares are renormalised; empty bins get ``eps``.
    """
    e = np.asarray(expected, dtype=float)
    a = np.asarray(actual, dtype=float)
    e = np.clip(e / e.sum(), eps, None)
    a = np.clip(a / a.sum(), eps, None)
    return float(np.sum((a - e) * np.log(a / e)))


def psi_from_values(reference: pd.Series, current: pd.Series, bins: int = 10) -> float:
    """PSI of a variable: deciles of the reference (numeric) or categories (otherwise)."""
    if pd.api.types.is_numeric_dtype(reference) and reference.nunique() > bins:
        edges = np.unique(np.nanquantile(reference, np.linspace(0, 1, bins + 1)))
        edges[0], edges[-1] = -np.inf, np.inf
        ref, cur = pd.cut(reference, edges), pd.cut(current, edges)
    else:
        ref, cur = reference, current
    # missing values are one more category (pandas 3 keeps NaN as NaN in astype(str))
    ref = ref.astype(object).where(ref.notna(), "missing").astype(str)
    cur = cur.astype(object).where(cur.notna(), "missing").astype(str)
    cats = sorted(set(ref) | set(cur))
    e = ref.value_counts().reindex(cats, fill_value=0).to_numpy()
    a = cur.value_counts().reindex(cats, fill_value=0).to_numpy()
    return psi(e, a)


def reliability_table(y: ArrayLike, pd_hat: ArrayLike, n_bins: int = 10) -> pd.DataFrame:
    """Mean predicted PD and observed default rate by quantile bin of predicted PD."""
    df = pd.DataFrame({"y": np.asarray(y, dtype=float), "p": np.asarray(pd_hat, dtype=float)})
    df["bin"] = pd.qcut(df["p"].rank(method="first"), n_bins, labels=False)
    out = df.groupby("bin").agg(n=("y", "size"), pd_media=("p", "mean"), tasa=("y", "mean"))
    return out.reset_index()


def jeffreys_interval(defaults: int, n: int, level: float = 0.95) -> tuple[float, float]:
    """Jeffreys interval for a binomial rate: Beta(d + 1/2, n - d + 1/2) quantiles."""
    a, b = defaults + 0.5, n - defaults + 0.5
    lo = 0.0 if defaults == 0 else stats.beta.ppf((1 - level) / 2, a, b)
    hi = 1.0 if defaults == n else stats.beta.ppf(1 - (1 - level) / 2, a, b)
    return float(lo), float(hi)


def bootstrap(
    y: ArrayLike,
    scores: dict[str, ArrayLike],
    metrics: dict[str, Callable[[np.ndarray, np.ndarray], float]],
    n_samples: int,
    seed: int,
) -> pd.DataFrame:
    """Paired bootstrap: the same resampled rows for every model and metric.

    Returns one row per (model, metric) with the full-sample value and the 2.5 % / 97.5 %
    percentiles, plus rows for the difference between the second and the first model.
    """
    y = np.asarray(y)
    arrays = {k: np.asarray(v, dtype=float) for k, v in scores.items()}
    rng = np.random.default_rng(seed)
    n = len(y)
    draws: dict[tuple[str, str], list[float]] = {(m, k): [] for m in arrays for k in metrics}
    for _ in range(n_samples):
        idx = rng.integers(0, n, n)
        for m, s in arrays.items():
            for k, f in metrics.items():
                draws[(m, k)].append(f(y[idx], s[idx]))
    rows = []
    for (m, k), vals in draws.items():
        lo, hi = np.percentile(vals, [2.5, 97.5])
        rows.append({"model": m, "metric": k, "value": metrics[k](y, arrays[m]),
                     "ci_low": lo, "ci_high": hi})  # fmt: skip
    names = list(arrays)
    if len(names) == 2:
        a, b = names
        for k in metrics:
            diff = np.array(draws[(b, k)]) - np.array(draws[(a, k)])
            lo, hi = np.percentile(diff, [2.5, 97.5])
            full = metrics[k](y, arrays[b]) - metrics[k](y, arrays[a])
            rows.append({"model": f"{b} - {a}", "metric": k, "value": full,
                         "ci_low": lo, "ci_high": hi})  # fmt: skip
    return pd.DataFrame(rows)
