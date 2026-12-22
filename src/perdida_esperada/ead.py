"""Exposure at default for fully amortizing fixed-rate mortgages.

There are no revolving lines in this portfolio, so there is no credit conversion factor: the
exposure is the outstanding balance, and its expected path is the contractual amortization.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike


def monthly_payment(
    principal: ArrayLike, annual_rate_pct: ArrayLike, term: ArrayLike
) -> np.ndarray:
    """Level monthly payment of a fully amortizing loan (rate in percent per year)."""
    p = np.asarray(principal, dtype=float)
    r = np.asarray(annual_rate_pct, dtype=float) / 1200.0
    n = np.asarray(term, dtype=float)
    growth = np.power(1.0 + r, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pay = np.where(r > 0, p * r * growth / (growth - 1.0), p / n)
    return pay


def scheduled_balance(
    principal: ArrayLike, annual_rate_pct: ArrayLike, term: ArrayLike, age: ArrayLike
) -> np.ndarray:
    """Contractual balance after ``age`` monthly payments.

    B_k = P * ((1 + r)^n - (1 + r)^k) / ((1 + r)^n - 1), with k clipped to [0, n].
    """
    p = np.asarray(principal, dtype=float)
    r = np.asarray(annual_rate_pct, dtype=float) / 1200.0
    n = np.asarray(term, dtype=float)
    k = np.clip(np.asarray(age, dtype=float), 0.0, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        amort = p * (np.power(1.0 + r, n) - np.power(1.0 + r, k)) / (np.power(1.0 + r, n) - 1.0)
        linear = p * (1.0 - k / n)
    return np.where(r > 0, amort, linear)
