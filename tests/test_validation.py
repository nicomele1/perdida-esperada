"""Validation metrics on cases small enough to check by hand."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from perdida_esperada.validation import (
    auc,
    bootstrap,
    brier,
    gini,
    jeffreys_interval,
    ks,
    psi,
    psi_from_values,
)


def test_auc_and_gini_by_hand() -> None:
    # Pairs (default, non-default): (0.9, 0.1) ok, (0.9, 0.4) ok, (0.35, 0.1) ok, (0.35, 0.4) wrong.
    y = [1, 0, 1, 0]
    s = [0.9, 0.1, 0.35, 0.4]
    assert auc(y, s) == pytest.approx(0.75)
    assert gini(y, s) == pytest.approx(0.5)


def test_auc_ties_count_half() -> None:
    assert auc([1, 0], [0.5, 0.5]) == pytest.approx(0.5)


def test_auc_extremes() -> None:
    assert auc([1, 1, 0, 0], [4, 3, 2, 1]) == 1.0
    assert auc([1, 1, 0, 0], [1, 2, 3, 4]) == 0.0
    with pytest.raises(ValueError):
        auc([0, 0], [1, 2])


def test_ks_by_hand() -> None:
    # Defaults at scores 3, 4; non-defaults at 1, 2, 3.5. At threshold 2: F1 = 0, F0 = 2/3.
    y = [1, 1, 0, 0, 0]
    s = [3, 4, 1, 2, 3.5]
    assert ks(y, s) == pytest.approx(2 / 3)


def test_brier() -> None:
    assert brier([1, 0], [0.8, 0.2]) == pytest.approx(0.04)
    assert brier([1, 0], [1.0, 0.0]) == 0.0


def test_psi_by_hand() -> None:
    # (0.4-0.5) ln(0.4/0.5) + (0.6-0.5) ln(0.6/0.5)
    expected = -0.1 * np.log(0.8) + 0.1 * np.log(1.2)
    assert psi([50, 50], [40, 60]) == pytest.approx(expected)
    assert psi([1, 2, 3], [2, 4, 6]) == pytest.approx(0.0)


def test_psi_from_values_identical_is_zero() -> None:
    s = pd.Series(np.arange(1000, dtype=float))
    assert psi_from_values(s, s) == pytest.approx(0.0, abs=1e-12)
    cat = pd.Series(["a", "b", "b"])
    assert psi_from_values(cat, cat) == pytest.approx(0.0, abs=1e-12)


def test_jeffreys_interval_contains_rate() -> None:
    lo, hi = jeffreys_interval(10, 1000)
    assert lo < 0.01 < hi
    assert jeffreys_interval(0, 50)[0] == 0.0


def test_bootstrap_is_reproducible_and_paired() -> None:
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 500)
    s1 = y + rng.normal(0, 1, 500)
    s2 = y + rng.normal(0, 0.5, 500)
    args = ({"m0": s1, "m1": s2}, {"auc": auc}, 50, 7)
    a = bootstrap(y, *args)
    b = bootstrap(y, *args)
    pd.testing.assert_frame_equal(a, b)
    diff = a[a.model == "m1 - m0"].iloc[0]
    assert diff.value > 0 and diff.ci_low <= diff.value <= diff.ci_high


def test_psi_from_values_handles_missing_values() -> None:
    from perdida_esperada.validation import psi_from_values

    ref = pd.Series([1.0, 2.0, np.nan, 4.0] * 50)
    assert psi_from_values(ref, ref.copy()) == pytest.approx(0.0, abs=1e-9)
    cats = pd.Series(["a", "b", None] * 10)
    assert psi_from_values(cats, cats.copy()) == pytest.approx(0.0, abs=1e-9)
