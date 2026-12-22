"""Hand-computed ECL, staging rules, satellite shift and scenario paths. Synthetic data only."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.special import expit, logit

from perdida_esperada import backtest, ecl, scenarios
from perdida_esperada.config import load_assumptions
from perdida_esperada.ead import scheduled_balance


def test_satellite_recovers_a_known_shift() -> None:
    rng = np.random.default_rng(1)
    n = 400_000
    pd_ttc = rng.uniform(0.005, 0.05, n)
    x = rng.normal(0, 1, (n, 2))
    true = np.array([0.3, 0.5, -0.4])
    y = rng.random(n) < expit(logit(pd_ttc) + true[0] + x @ true[1:])
    theta = scenarios.fit_satellite(pd_ttc, x, y)
    np.testing.assert_allclose(theta, true, atol=0.05)


def test_zero_shift_keeps_the_pd() -> None:
    p = np.array([0.001, 0.02, 0.5])
    np.testing.assert_allclose(scenarios.apply_shift(p, 0.0), p)


def test_scenario_weights_add_up_to_one() -> None:
    paths = scenarios.scenario_paths(load_assumptions())
    assert paths.drop_duplicates("scenario")["weight"].sum() == pytest.approx(1.0)


def test_year_shifts_revert_to_long_run() -> None:
    sat = {"variables": ["u", "h"], "theta": [0.1, 1.0, -2.0], "long_run_shift": -0.05}
    path = pd.DataFrame({"year": [1, 2, 3], "u": [1.0, 0.0, 0.0], "h": [0.0, 0.1, 0.0]})
    out = ecl.year_shifts(sat, path, reversion_year=3)
    np.testing.assert_allclose(out[:3], [1.1, -0.1, -0.05])
    assert np.all(out[2:] == -0.05)


def test_hpi_path_compounds_monthly() -> None:
    path = pd.DataFrame({"year": [1, 2, 3], "hpi_growth": [0.10, 0.0, 0.0]})
    h = ecl.hpi_path(path, long_run=0.02, reversion_year=4)
    assert h[11] == pytest.approx(1.10)
    assert h[23] == pytest.approx(1.10)
    assert h[47] == pytest.approx(1.10 * 1.02)


def test_lgd_lookup_by_band() -> None:
    table = pd.Series({"[-inf, 60)": 0.1, "[60, 80)": 0.2, "[80, 100)": 0.3,
                       "[100, 120)": 0.4, "[120, inf)": 0.5})  # fmt: skip
    out = ecl.lgd_lookup(np.array([10.0, 60.0, 99.9, 150.0, np.nan]), table, overall=0.25)
    np.testing.assert_allclose(out, [0.1, 0.2, 0.3, 0.5, 0.25])


def _stage_frame(**cols: list) -> pd.DataFrame:
    base = {"months_delinquent": [0], "disaster_delinquency": [None],
            "borrower_assistance": [None], "reo": [False],
            "pd_now": [0.01], "pd_orig": [0.01]}  # fmt: skip
    base.update(cols)
    return pd.DataFrame(base)


def test_staging_rules() -> None:
    tree = load_assumptions()
    assert ecl.assign_stage(_stage_frame(), tree)[0] == 1
    assert ecl.assign_stage(_stage_frame(months_delinquent=[1]), tree)[0] == 2
    assert ecl.assign_stage(_stage_frame(months_delinquent=[3]), tree)[0] == 3
    assert ecl.assign_stage(_stage_frame(reo=[True]), tree)[0] == 3
    # 90+ days in forbearance is not a default, but it is a significant increase in risk
    forborne = _stage_frame(months_delinquent=[4], borrower_assistance=["F"])
    assert ecl.assign_stage(forborne, tree)[0] == 2
    assert ecl.assign_stage(_stage_frame(pd_now=[0.03], pd_orig=[0.01]), tree)[0] == 2
    # doubling a tiny PD is below the absolute floor
    assert ecl.assign_stage(_stage_frame(pd_now=[0.002], pd_orig=[0.001]), tree)[0] == 1


def test_loan_ecl_matches_the_formula_by_hand() -> None:
    """One loan, constant hazards, no macro shift: ECL = sum PD_k * LGD * EAD_k * DF_k."""
    hd, hp = 0.002, 0.01
    k = np.arange(1, ecl.HORIZON + 1)
    prev = (1 - hd - hp) ** (k - 1)
    curves = {(100, "f", "l"): (prev * hd, prev)}
    loans = pd.DataFrame({"age_months": [100], "fico_band": ["f"], "ltv_band": ["l"],
                          "current_upb": [150_000.0], "current_rate": [6.0],
                          "mtm_ltv": [50.0]})  # fmt: skip
    loans["pd_now"] = (prev[:12] * hd).sum() / prev[0]  # same year-1 level as the curve
    lgd = pd.Series({"[-inf, 60)": 0.2})
    out = ecl.loan_ecl(loans, curves, np.zeros(30), np.ones(ecl.HORIZON), lgd, 0.2).iloc[0]

    remaining = ecl.HORIZON - 100
    expected_12 = expected_life = 0.0
    for month in range(1, remaining + 1):
        ead = scheduled_balance(150_000.0, 6.0, remaining, max(month - 3, 0))
        term = prev[month - 1] * hd * 0.2 * ead * (1.005) ** -month
        expected_life += term
        expected_12 += term if month <= 12 else 0.0
    assert out["ecl_12m"] == pytest.approx(expected_12, rel=1e-9)
    assert out["ecl_lifetime"] == pytest.approx(expected_life, rel=1e-9)
    assert 0 <= out["pd_12m"] <= out["pd_lifetime"] <= 1


def test_holdout_refuses_to_run_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "holdout_used.json"
    marker.write_text('{"ran_at": "2026-12-22"}')
    monkeypatch.setattr(backtest, "HOLDOUT_MARKER", marker)
    with pytest.raises(SystemExit):
        backtest.holdout()
