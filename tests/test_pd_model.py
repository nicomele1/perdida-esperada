"""M0 building blocks and both models on synthetic data: WoE by hand, bounds, reproducibility."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from perdida_esperada.config import load_assumptions
from perdida_esperada.pd_model import (
    MISSING,
    add_sato,
    bin_labels,
    fit_m0,
    fit_m1,
    predict_m0,
    predict_m1,
    woe_table,
)


def test_woe_by_hand() -> None:
    # Bin a: 1 default, 3 non-defaults; bin b: 3 defaults, 1 non-default (no smoothing).
    bins = pd.Series(["a"] * 4 + ["b"] * 4)
    y = pd.Series([1, 0, 0, 0, 1, 1, 1, 0])
    t = woe_table(bins, y, smoothing=0.0).set_index("bin")
    assert t.loc["a", "woe"] == pytest.approx(np.log((1 / 4) / (3 / 4)))
    assert t.loc["b", "woe"] == pytest.approx(np.log((3 / 4) / (1 / 4)))


def test_woe_smoothing_keeps_empty_bins_finite() -> None:
    t = woe_table(pd.Series(["a", "a", "b"]), pd.Series([0, 0, 1]))
    assert np.isfinite(t["woe"]).all()


def test_missing_gets_its_own_bin() -> None:
    df = pd.DataFrame({"dti": [10.0, np.nan, 70.0], "loan_purpose": ["P", None, "C"]})
    assert bin_labels(df, "dti").tolist()[1] == MISSING
    assert bin_labels(df, "loan_purpose").tolist() == ["P", MISSING, "C"]


def test_sato_subtracts_vintage_median() -> None:
    df = pd.DataFrame({"orig_rate": [7.0, 3.5], "vintage": [2000, 2020]})
    out = add_sato(df, pd.Series({2000: 8.0, 2020: 3.0}))
    assert out["sato"].tolist() == [-1.0, 0.5]


def _synthetic(n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    fico = rng.integers(600, 820, n)
    df = pd.DataFrame(
        {
            "credit_score": fico,
            "ltv": rng.integers(50, 97, n),
            "dti": np.where(rng.random(n) < 0.1, np.nan, rng.integers(10, 50, n)),
            "sato": rng.normal(0, 0.4, n),
            "age_months": rng.integers(1, 120, n),
            "months_delinquent": rng.choice([0, 1, 2], n, p=[0.95, 0.04, 0.01]),
            "mtm_ltv": rng.uniform(30, 110, n),
            "loan_purpose": rng.choice(["P", "C", "N"], n),
            "property_type": rng.choice(["SF", "PU", "CO"], n),
        }
    )
    z = -4 - 0.02 * (df.credit_score - 720) + 1.2 * df.months_delinquent
    df["default_12m"] = rng.random(n) < 1 / (1 + np.exp(-z))
    return df


def test_m0_predicts_valid_probabilities_and_learns_direction() -> None:
    train = _synthetic(20_000, 1)
    model, _ = fit_m0(train, train)
    pd_hat = predict_m0(model, _synthetic(2_000, 2))
    assert np.all((pd_hat > 0) & (pd_hat < 1))
    assert model.coef["credit_score"] > 0  # WoE already encodes direction: positive = riskier
    low = train.assign(credit_score=610)
    high = train.assign(credit_score=810)
    assert predict_m0(model, low).mean() > predict_m0(model, high).mean()


def test_m1_is_reproducible_with_fixed_seed() -> None:
    tree = load_assumptions()
    tree["pd_model"]["m1_max_rounds"]["value"] = 30
    train, early, test = _synthetic(5_000, 3), _synthetic(2_000, 4), _synthetic(500, 5)
    a = predict_m1(fit_m1(train, early, tree), test)
    b = predict_m1(fit_m1(train, early, tree), test)
    np.testing.assert_array_equal(a, b)
    assert np.all((a > 0) & (a < 1))


def _metrics(gain: float, low: float, brier_diff: float) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"model": "M1 - M0", "metric": "gini", "value": gain, "ci_low": low, "ci_high": 1},
            {"model": "M1 - M0", "metric": "brier", "value": brier_diff,
             "ci_low": -1e-3, "ci_high": 1e-3},
        ]
    )  # fmt: skip


def test_decision_rule() -> None:
    from perdida_esperada.pd_model import decide

    assert decide(_metrics(0.03, 0.01, -1e-6), 0.02)["chosen"] == "M1"
    assert decide(_metrics(0.03, 0.01, 1e-6), 0.02)["chosen"] == "M0"  # Brier worse
    assert decide(_metrics(0.01, 0.005, -1e-6), 0.02)["chosen"] == "M0"  # gain too small
    assert decide(_metrics(0.03, -0.001, -1e-6), 0.02)["chosen"] == "M0"  # CI includes zero


def test_woe_lookup_does_not_depend_on_dtype() -> None:
    from perdida_esperada.pd_model import WoeModel, woe_matrix

    model = WoeModel(woe={"credit_score": {"[740.0, 780.0)": -1.0, "[660.0, 700.0)": 0.5}})
    ints = pd.DataFrame({"credit_score": pd.array([752, 672], dtype="Int16")})
    floats = pd.DataFrame({"credit_score": [752.0, 672.0]})
    for df in (ints, floats):
        assert woe_matrix(df, model)["credit_score"].tolist() == [-1.0, 0.5]
