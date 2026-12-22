"""Parsers for BLS, FHFA and the Freddie Mac benchmark, with synthetic inputs (no internet)."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from perdida_esperada.macro import available_date, month_end, parse_bls, parse_fhfa
from perdida_esperada.published import parse_december_rate


def test_month_end_and_lag() -> None:
    assert month_end(2024, 2) == dt.date(2024, 2, 29)
    # November data published in early December: known at the end of December.
    assert available_date(2026, 11, 1) == dt.date(2026, 12, 31)
    assert available_date(2026, 12, 2) == dt.date(2027, 2, 28)


def test_parse_bls_skips_annual_and_missing() -> None:
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "data": [
                        {"year": "2025", "period": "M11", "value": "4.5"},
                        {"year": "2025", "period": "M10", "value": "-"},
                        {"year": "2025", "period": "M13", "value": "4.2"},
                    ]
                }
            ]
        },
    }
    df = parse_bls(payload, lag_months=1)
    assert df["ref_month"].tolist() == [dt.date(2025, 11, 30)]
    assert df["unemployment_rate"].tolist() == [4.5]
    assert df["available_date"].tolist() == [dt.date(2025, 12, 31)]


def test_parse_bls_failure_raises() -> None:
    with pytest.raises(ValueError, match="BLS request failed"):
        parse_bls({"status": "REQUEST_NOT_PROCESSED", "message": ["limit"]}, 1)


def test_parse_fhfa(tmp_path: Path) -> None:
    csv = tmp_path / "hpi.csv"
    csv.write_text(
        "hpi_type,hpi_flavor,frequency,level,place_name,place_id,yr,period,index_nsa,index_sa\n"
        "traditional,purchase-only,monthly,USA or Census Division,United States,USA,2020,3,"
        "280.0,281.5\n"
        "traditional,purchase-only,monthly,USA or Census Division,Pacific,DV_PAC,2020,3,1,1\n"
        "traditional,all-transactions,quarterly,State,Ohio,OH,2020,1,300.0,\n"
        "non-metro,all-transactions,quarterly,State,Ohio,OH,2020,1,1.0,\n",
        encoding="utf-8",
    )
    out = parse_fhfa(csv, monthly_lag=2, quarterly_lag=3)
    usa, states = out["hpi_usa_monthly"], out["hpi_state_quarterly"]
    assert usa.to_dict("records") == [
        {
            "ref_month": dt.date(2020, 3, 31),
            "hpi_usa_sa": 281.5,
            "available_date": dt.date(2020, 5, 31),
        }
    ]
    assert states.to_dict("records") == [
        {
            "state": "OH",
            "ref_quarter_end": dt.date(2020, 3, 31),
            "hpi_state_nsa": 300.0,
            "available_date": dt.date(2020, 6, 30),
        }
    ]


def test_parse_december_rate_both_layouts() -> None:
    old = "TABLE 6 - DELINQUENCIES\nDec 2012   2.66%   7.34%   3.25%   0.19%   Dec 2012 $47,338\n"
    new = "x\nTABLE 6\n Dec 2024  0.43%  1.12%  0.66%  0.59%  0.40%  Dec 2024 $134,635\n"
    assert parse_december_rate(old, 2012) == 3.25
    assert parse_december_rate(new, 2024) == 0.59
    with pytest.raises(ValueError, match="Dec 2023"):
        parse_december_rate(new, 2023)
