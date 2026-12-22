"""Contractual amortization, checked by hand and against the SQL used in quality checks."""

from __future__ import annotations

import duckdb
import numpy as np
import pytest

from perdida_esperada.ead import monthly_payment, scheduled_balance
from perdida_esperada.quality import SCHEDULE_MACRO


def test_payment_by_hand() -> None:
    # 100,000 at 6 % over 360 months: r = 0.005, payment = P r (1+r)^n / ((1+r)^n - 1).
    assert monthly_payment(100000, 6.0, 360) == pytest.approx(599.5505, abs=1e-4)


def test_balance_endpoints_and_first_month() -> None:
    assert scheduled_balance(100000, 6.0, 360, 0) == pytest.approx(100000)
    assert scheduled_balance(100000, 6.0, 360, 360) == pytest.approx(0, abs=1e-6)
    # After one payment: 100,000 * 1.005 - 599.5505.
    assert scheduled_balance(100000, 6.0, 360, 1) == pytest.approx(99900.4495, abs=1e-4)


def test_balance_is_decreasing_and_clipped() -> None:
    ages = np.arange(0, 400)
    bal = scheduled_balance(100000, 6.0, 360, ages)
    assert np.all(np.diff(bal) <= 1e-9)
    assert bal[-1] == pytest.approx(0, abs=1e-6)


def test_zero_rate_is_linear() -> None:
    assert scheduled_balance(1200, 0.0, 12, 3) == pytest.approx(900)
    assert monthly_payment(1200, 0.0, 12) == pytest.approx(100)


def test_sql_macro_matches_python() -> None:
    con = duckdb.connect()
    con.execute(SCHEDULE_MACRO)
    for age in (0, 1, 37, 180, 360):
        sql = con.execute(f"SELECT scheduled_balance(250000, 4.25, 360, {age})").fetchone()[0]
        assert sql == pytest.approx(float(scheduled_balance(250000, 4.25, 360, age)), rel=1e-12)
