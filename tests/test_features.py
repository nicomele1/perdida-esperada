"""Snapshots: eligibility uses only data up to the cut-off and labels only later months."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from conftest import amortizing_history, orig_row, perf_row, write_zip
from perdida_esperada import db
from perdida_esperada.config import load_assumptions
from perdida_esperada.features import december_snapshot_dates, snapshot_outcomes
from perdida_esperada.ingest import ingest_all


def test_december_dates_stop_before_holdout() -> None:
    dates = december_snapshot_dates(date(2021, 12, 1), 12, 2018)
    assert dates == [date(2018, 12, 1), date(2019, 12, 1), date(2020, 12, 1)]


def _con(tmp_path: Path, perf: list[str]):
    raw = tmp_path / "raw"
    raw.mkdir(parents=True)
    write_zip(raw / "sample_2003.zip", 2003, [orig_row()], perf)
    ingest_all(raw, tmp_path / "pq", tmp_path / "m.csv")
    path = tmp_path / "t.duckdb"
    db.build_database(path=path, parquet_dir=tmp_path / "pq", macro_dir=tmp_path / "none")
    return db.connect(path, read_only=True)


def _outcome(tmp_path: Path, extra: list[str], snapshot: date = date(2003, 12, 1)) -> dict:
    perf = amortizing_history("F03Q10000001", 10) + extra  # Feb-Nov 2003
    perf.append(perf_row("F03Q10000001", "200312", "98000.00", loan_age="11"))
    con = _con(tmp_path, perf)
    df = snapshot_outcomes(con, snapshot, 12, load_assumptions())
    return df.iloc[0].to_dict() if len(df) else {}


def test_default_inside_window_is_labelled(tmp_path: Path) -> None:
    extra = [perf_row("F03Q10000001", "200406", "97000.00", delinquency_status="03")]
    out = _outcome(tmp_path, extra)
    assert out["default_12m"] and not out["prepay_12m"]


def test_default_after_window_is_ignored(tmp_path: Path) -> None:
    extra = [perf_row("F03Q10000001", "200501", "97000.00", delinquency_status="03")]
    assert not _outcome(tmp_path, extra)["default_12m"]


def test_forbearance_delinquency_is_not_default(tmp_path: Path) -> None:
    extra = [
        perf_row(
            "F03Q10000001", "200406", "97000.00", delinquency_status="03", borrower_assistance="F"
        )
    ]
    assert not _outcome(tmp_path, extra)["default_12m"]


def test_prepayment_is_labelled(tmp_path: Path) -> None:
    extra = [perf_row("F03Q10000001", "200403", "0.00", zero_balance_code="01")]
    out = _outcome(tmp_path, extra)
    assert out["prepay_12m"] and not out["default_12m"]


def test_loan_delinquent_at_cutoff_is_excluded(tmp_path: Path) -> None:
    perf = amortizing_history("F03Q10000001", 10)
    perf.append(perf_row("F03Q10000001", "200312", "98000.00", delinquency_status="03"))
    con = _con(tmp_path, perf)
    assert snapshot_outcomes(con, date(2003, 12, 1), 12, load_assumptions()).empty


def test_features_do_not_depend_on_the_future(tmp_path: Path) -> None:
    """Changing months after the cut-off changes the label, never the snapshot features."""
    a = _outcome(tmp_path / "a", [perf_row("F03Q10000001", "200406", "1.00")])
    b = _outcome(tmp_path / "b", [perf_row("F03Q10000001", "200406", "5.00",
                                           delinquency_status="05")])  # fmt: skip
    keys = ["snapshot", "loan_id", "vintage", "current_upb", "months_delinquent", "age_months"]
    assert {k: a[k] for k in keys} == {k: b[k] for k in keys}
    assert a["default_12m"] != b["default_12m"]
