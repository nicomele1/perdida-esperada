"""Typed DuckDB views: missing-value codes become NULL, dates parse, UPB is rebuilt."""

from __future__ import annotations

import datetime as dt

import duckdb


def test_missing_codes_become_null(project: dict) -> None:
    con = duckdb.connect(str(project["db"]), read_only=True)
    rows = con.execute(
        "SELECT loan_id, credit_score, dti, occupancy, vantage_score, program_indicator, "
        "valuation_method FROM origination ORDER BY loan_id"
    ).fetchall()
    assert rows[0] == ("F03Q10000001", 720, 30, "P", None, None, None)
    assert rows[1] == ("F03Q10000002", None, None, None, None, None, None)


def test_dates_and_numbers(project: dict) -> None:
    con = duckdb.connect(str(project["db"]), read_only=True)
    first, maturity, upb, rate = con.execute(
        "SELECT first_payment_date, maturity_date, orig_upb, orig_rate FROM origination "
        "WHERE loan_id = 'F03Q10000001'"
    ).fetchone()
    assert first == dt.date(2003, 2, 1)
    assert maturity == dt.date(2033, 1, 1)
    assert (upb, rate) == (100000.0, 6.0)


def test_interest_bearing_upb_rebuilt(project: dict) -> None:
    con = duckdb.connect(str(project["db"]), read_only=True)
    bad = con.execute(
        "SELECT count(*) FROM performance WHERE interest_bearing_upb IS DISTINCT FROM current_upb"
    ).fetchone()[0]
    assert bad == 0


def test_delinquency_fields(project: dict) -> None:
    con = duckdb.connect(str(project["db"]), read_only=True)
    status, months, reo = con.execute(
        "SELECT delinquency_status, months_delinquent, reo_acquisition FROM performance LIMIT 1"
    ).fetchone()
    assert (status, months, reo) == ("00", 0, False)
