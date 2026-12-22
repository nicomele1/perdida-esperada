"""Synthetic Freddie Mac files for tests. No real data is used anywhere in the test suite."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from perdida_esperada import db
from perdida_esperada.ingest import ingest_all
from perdida_esperada.layout import ORIGINATION_COLUMNS, PERFORMANCE_COLUMNS, names

ORIG_DEFAULTS = {
    "credit_score": "720",
    "first_payment_date": "200302",
    "first_time_homebuyer": "N",
    "maturity_date": "203301",
    "msa": "",
    "mi_pct": "0",
    "num_units": "1",
    "occupancy": "P",
    "cltv": "80",
    "dti": "30",
    "orig_upb": "100000",
    "ltv": "80",
    "orig_rate": "6.0",
    "channel": "R",
    "prepayment_penalty": "N",
    "amortization_type": "FRM",
    "state": "OH",
    "property_type": "SF",
    "postal_code": "442",
    "loan_id": "F03Q10000001",
    "loan_purpose": "P",
    "orig_term": "360",
    "num_borrowers": "2",
    "seller_name": "OTHER",
    "super_conforming": "",
    "pre_harp_loan_id": "",
    "program_indicator": "9",
    "harp_indicator": "",
    "valuation_method": "7",
    "interest_only": "N",
    "vantage_score": "9999",
}


def orig_row(**overrides: str) -> str:
    """One pipe-delimited origination line with 31 fields."""
    values = {**ORIG_DEFAULTS, **overrides}
    return "|".join(values[n] for n in names(ORIGINATION_COLUMNS))


def perf_row(loan_id: str, period: str, upb: str, **overrides: str) -> str:
    """One pipe-delimited monthly performance line with 35 fields (blanks by default)."""
    values = dict.fromkeys(names(PERFORMANCE_COLUMNS), "")
    values.update(
        loan_id=loan_id,
        period=period,
        current_upb=upb,
        delinquency_status="00",
        interest_bearing_upb=upb,
        current_rate="6.0",
        non_interest_bearing_upb="0.00",
    )
    values.update(overrides)
    return "|".join(values[n] for n in names(PERFORMANCE_COLUMNS))


def write_zip(path: Path, vintage: int, orig: list[str], perf: list[str]) -> Path:
    """Write a ``sample_YYYY.zip`` with the two members the dataset uses."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"sample_orig_{vintage}.txt", "\n".join(orig) + "\n")
        zf.writestr(f"sample_perf_{vintage}.txt", "\n".join(perf) + "\n")
    return path


def amortizing_history(loan_id: str, months: int, first: tuple[int, int] = (2003, 2)) -> list[str]:
    """Monthly rows that follow the contractual schedule of a 100,000 6 % 30-year loan."""
    from perdida_esperada.ead import scheduled_balance

    rows = []
    year, month = first
    for age in range(1, months + 1):
        upb = float(scheduled_balance(100000, 6.0, 360, age))
        rows.append(perf_row(loan_id, f"{year}{month:02d}", f"{upb:.2f}", loan_age=str(age)))
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return rows


@pytest.fixture
def project(tmp_path: Path) -> dict[str, Path]:
    """A tiny ingested project: one synthetic vintage, Parquet files and a DuckDB file."""
    raw = tmp_path / "raw"
    raw.mkdir()
    orig = [
        orig_row(),
        orig_row(loan_id="F03Q10000002", credit_score="9999", dti="999", occupancy="9"),
    ]
    perf = amortizing_history("F03Q10000001", 12) + amortizing_history("F03Q10000002", 3)
    write_zip(raw / "sample_2003.zip", 2003, orig, perf)
    parquet = tmp_path / "parquet"
    manifest = tmp_path / "manifest.csv"
    ingest_all(raw_dir=raw, parquet_dir=parquet, manifest_path=manifest)
    database = tmp_path / "test.duckdb"
    db.build_database(path=database, parquet_dir=parquet, macro_dir=tmp_path / "no_macro")
    return {"raw": raw, "parquet": parquet, "manifest": manifest, "db": database}
