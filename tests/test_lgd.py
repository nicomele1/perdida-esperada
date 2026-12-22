"""Hand-computed LGD cases, resolution status at a cut-off and the EAD balance check.

All data here are synthetic.
"""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from perdida_esperada.ead import scheduled_balance
from perdida_esperada.lgd import (
    CURED,
    LIQUIDATED,
    UNRESOLVED,
    default_balance_check,
    fit_lgd,
    realized_lgd,
)

CUT = date(2015, 12, 1)


def _default(**kw: object) -> dict:
    row = {
        "loan_id": "L", "default_period": pd.Timestamp("2010-01-01"), "upb_at_default": 100_000.0,
        "zb_code": None, "zb_period": pd.NaT, "actual_loss": np.nan, "removal_upb": np.nan,
        "accrued_interest": np.nan, "orig_rate": 6.0, "last_period": pd.Timestamp("2020-12-01"),
        "md_cut": 5, "ltv_band": "a",
    }  # fmt: skip
    row.update(kw)
    return row


def _lgd(rows: list[dict]) -> pd.DataFrame:
    return realized_lgd(pd.DataFrame(rows), CUT, ["03", "09"], ["01"], "md_cut")


def test_liquidation_lgd_by_hand() -> None:
    liq = _default(zb_code="09", zb_period=pd.Timestamp("2011-01-01"), actual_loss=30_000.0,
                   removal_upb=100_000.0, accrued_interest=5_000.0)  # fmt: skip
    d = _lgd([liq]).iloc[0]
    # net recovery 100,000 + 5,000 - 30,000 = 75,000, discounted 12 months at 0.5 % a month
    expected = 1 - 75_000 * 1.005**-12 / 100_000
    assert d["status"] == LIQUIDATED
    assert d["lgd"] == pytest.approx(expected)
    assert d["lgd"] == pytest.approx(0.293571, abs=1e-6)
    assert d["lgd_undiscounted"] == pytest.approx(0.30)


def test_cures_have_zero_lgd_and_open_workouts_are_left_out() -> None:
    rows = [
        _default(zb_code="01", zb_period=pd.Timestamp("2012-01-01")),  # prepaid in full
        _default(md_cut=0),  # active and current at the cut-off
        _default(md_cut=4),  # still delinquent: unresolved
        # liquidated after the cut-off: not known yet, and delinquent at the cut-off
        _default(zb_code="09", zb_period=pd.Timestamp("2017-01-01"), actual_loss=50_000.0),
    ]
    d = _lgd(rows)
    assert d["status"].tolist() == [CURED, CURED, UNRESOLVED, UNRESOLVED]
    assert d["lgd"].iloc[:2].tolist() == [0.0, 0.0]
    assert d["lgd"].iloc[2:].isna().all()


def test_lgd_stays_in_bounds() -> None:
    gain = _default(zb_code="03", zb_period=pd.Timestamp("2010-06-01"), actual_loss=-20_000.0,
                    removal_upb=100_000.0)  # fmt: skip
    total = _default(zb_code="03", zb_period=pd.Timestamp("2010-06-01"), actual_loss=150_000.0,
                     removal_upb=100_000.0)  # fmt: skip
    d = _lgd([gain, total])
    assert d["lgd"].tolist() == [0.0, 1.0]


def test_fit_lgd_is_balance_weighted() -> None:
    d = pd.DataFrame({"status": [LIQUIDATED, CURED, UNRESOLVED], "lgd": [0.5, 0.0, np.nan],
                      "upb_at_default": [300.0, 100.0, 1e6], "ltv_band": "a"})  # fmt: skip
    assert fit_lgd(d)["a"] == pytest.approx(0.375)


def test_balance_check_is_one_when_balance_follows_the_schedule() -> None:
    age = 40  # default month; three payments missed, so 37 payments made
    upb = float(scheduled_balance(200_000, 5.0, 360, age - 3))
    d = pd.DataFrame({"default_period": [pd.Timestamp("2013-04-01")],
                      "first_payment_date": [pd.Timestamp("2010-01-01")],
                      "orig_upb": [200_000.0], "orig_rate": [5.0],
                      "upb_at_default": [upb]})  # fmt: skip
    out = default_balance_check(d)
    assert out["razon_vs_calendario_3_meses"].iloc[0] == pytest.approx(1.0)
    assert out["razon_vs_calendario_mismo_mes"].iloc[0] > 1.0
