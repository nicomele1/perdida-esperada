"""Hand-computed cases for the life table, Kaplan-Meier, cumulative incidence and the hazard model.

All data here are synthetic.
"""

from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from conftest import amortizing_history, orig_row, perf_row, write_zip
from perdida_esperada import db
from perdida_esperada.config import load_assumptions
from perdida_esperada.ingest import ingest_all
from perdida_esperada.survival import (
    CENSORED,
    DEFAULT,
    PREPAY,
    band,
    cumulative_incidence,
    exits,
    fit_hazard,
    kaplan_meier_default,
    life_table,
    lifetime_pd,
    loan_events,
    predict_hazard,
)


def _four_loans() -> pd.DataFrame:
    # exits: age 1 default, age 2 prepay, age 2 censored, age 3 default
    return pd.DataFrame({"age": [1, 2, 2, 3], "event": [DEFAULT, PREPAY, CENSORED, DEFAULT]})


def test_life_table_counts_at_risk_by_hand() -> None:
    t = life_table(_four_loans())
    assert t["at_risk"].tolist() == [4, 3, 1]
    assert t["defaults"].tolist() == [1, 0, 1]
    assert t["prepayments"].tolist() == [0, 1, 0]


def test_kaplan_meier_overstates_default_against_cumulative_incidence() -> None:
    t = life_table(_four_loans())
    # at risk 4, 3, 1: KM = 1 - (3/4)(1)(0) = 1
    assert kaplan_meier_default(t)[-1] == pytest.approx(1.0)
    hd = t["defaults"].to_numpy() / t["at_risk"].to_numpy()
    hp = t["prepayments"].to_numpy() / t["at_risk"].to_numpy()
    cif, marginal = cumulative_incidence(hd, hp)
    # S after age 1 = 3/4; after age 2 = 3/4 * (1 - 1/3) = 1/2; marginal at 3 = 1/2 * 1
    np.testing.assert_allclose(marginal, [0.25, 0.0, 0.5])
    assert cif[-1] == pytest.approx(0.75)


def test_cumulative_incidence_without_competition_is_kaplan_meier() -> None:
    hd = np.array([0.01, 0.02, 0.03])
    cif, _ = cumulative_incidence(hd, np.zeros(3))
    np.testing.assert_allclose(cif, 1 - np.cumprod(1 - hd))


def _events(**kw: object) -> pd.DataFrame:
    base = {
        "loan_id": "L1", "first_payment_date": pd.Timestamp("2010-01-01"),
        "default_period": pd.NaT, "zb_period": pd.NaT, "zb_code": None,
        "last_period": pd.Timestamp("2020-12-01"), "credit_score": 700, "ltv": 80,
    }  # fmt: skip
    base.update(kw)
    return pd.DataFrame([base])


def test_exits_ignore_events_after_the_cutoff() -> None:
    cut = date(2012, 12, 1)
    late = _events(default_period=pd.Timestamp("2014-01-01"))
    e = exits(late, cut, ["01"])
    assert e["event"].iloc[0] == CENSORED
    assert e["age"].iloc[0] == 36  # Jan 2010 = age 1, Dec 2012 = age 36
    early = _events(default_period=pd.Timestamp("2011-01-01"))
    assert exits(early, cut, ["01"])["event"].iloc[0] == DEFAULT
    prepaid = _events(zb_code="01", zb_period=pd.Timestamp("2012-06-01"),
                      last_period=pd.Timestamp("2012-06-01"))  # fmt: skip
    e = exits(prepaid, cut, ["01"])
    assert (e["event"].iloc[0], e["age"].iloc[0]) == (PREPAY, 30)
    not_started = _events(first_payment_date=pd.Timestamp("2013-03-01"))
    assert exits(not_started, cut, ["01"]).empty


def test_band_keeps_missing_values_apart() -> None:
    out = band(pd.Series([610, 700, None]), [300, 620, 851])
    assert out.tolist() == ["[300, 620)", "[620, 851)", "Faltante"]


def _grouped(hd: dict[str, float], hp: float, n: int = 200_000) -> pd.DataFrame:
    rows = []
    for fico, h in hd.items():
        for age in (1, 30, 200):
            rows.append({"age": age, "fico_band": fico, "ltv_band": "a", "at_risk": n,
                         "defaults": round(n * h), "prepayments": round(n * hp)})  # fmt: skip
    return pd.DataFrame(rows)


def test_hazard_model_recovers_known_hazards() -> None:
    model = fit_hazard(_grouped({"low": 0.004, "high": 0.001}, hp=0.01))
    hd, hp = predict_hazard(model, np.array([1, 30, 200]), "low", "a")
    np.testing.assert_allclose(hd, 0.004, rtol=0.05)
    np.testing.assert_allclose(hp, 0.01, rtol=0.05)
    hd_high, _ = predict_hazard(model, np.array([1]), "high", "a")
    assert hd_high[0] == pytest.approx(0.001, rel=0.05)


def test_lifetime_pd_bounds_and_competing_risk_order() -> None:
    model = fit_hazard(_grouped({"low": 0.004, "high": 0.001}, hp=0.01))
    comp = lifetime_pd(model, 10, "low", "a", 360)
    cens = lifetime_pd(model, 10, "low", "a", 360, competing=False)
    assert np.all(comp >= 0) and comp.sum() <= 1
    assert np.all(cens >= 0) and cens.sum() <= 1
    assert comp.sum() < cens.sum()


def test_loan_events_sql_on_synthetic_history(tmp_path: Path) -> None:
    """First default, re-default after the cut-off, balance and status at the cut-off."""
    loan = "F03Q10000001"
    perf = [
        *amortizing_history(loan, 10),  # Feb-Nov 2003
        perf_row(loan, "200406", "97000.00", delinquency_status="03"),
        perf_row(loan, "200407", "96900.00", delinquency_status="00"),
        perf_row(loan, "201512", "80000.00", delinquency_status="01"),
        perf_row(loan, "201601", "79900.00", delinquency_status="03"),
        perf_row(loan, "201603", "0.00", zero_balance_code="09"),
    ]
    raw = tmp_path / "raw"
    raw.mkdir()
    write_zip(raw / "sample_2003.zip", 2003, [orig_row()], perf)
    ingest_all(raw, tmp_path / "pq", tmp_path / "m.csv")
    path = tmp_path / "t.duckdb"
    db.build_database(path=path, parquet_dir=tmp_path / "pq", macro_dir=tmp_path / "none")
    con = db.connect(path, read_only=True)
    e = loan_events(con, 2003, load_assumptions()).iloc[0]
    con.close()
    assert e["default_period"] == pd.Timestamp("2004-06-01")
    assert e["default_after_cut1"] == pd.Timestamp("2016-01-01")
    assert e["upb_at_default"] == 97000.0
    assert e["months_delinquent_cut1"] == 1
    assert (e["zb_code"], e["zb_period"]) == ("09", pd.Timestamp("2016-03-01"))
