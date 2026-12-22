"""Quality checks find the anomalies planted in synthetic data, and only those."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from conftest import amortizing_history, orig_row, perf_row, write_zip
from perdida_esperada import db
from perdida_esperada.ingest import ingest_all
from perdida_esperada.quality import (
    BEGIN,
    END,
    SCHEDULE_MACRO,
    definition_changes,
    suppress_small,
    update_datos_md,
    vintage_checks,
)

CUTOFF = "2026-06-30"


def _checks(tmp_path: Path, orig: list[str], perf: list[str]) -> dict[str, int]:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_zip(raw / "sample_2003.zip", 2003, orig, perf)
    ingest_all(raw, tmp_path / "pq", tmp_path / "manifest.csv")
    path = tmp_path / "t.duckdb"
    db.build_database(path=path, parquet_dir=tmp_path / "pq", macro_dir=tmp_path / "none")
    con = db.connect(path, read_only=True)
    con.execute(SCHEDULE_MACRO)
    return vintage_checks(con, 2003, CUTOFF)


def test_clean_data_has_no_anomalies(tmp_path: Path) -> None:
    out = _checks(tmp_path, [orig_row()], amortizing_history("F03Q10000001", 24))
    assert out["loans"] == 1
    assert out["monthly_rows"] == 24
    anomalies = {k: v for k, v in out.items() if k not in {"vintage", "loans", "monthly_rows"}}
    assert all(v == 0 for v in anomalies.values()), anomalies


def test_planted_anomalies_are_counted(tmp_path: Path) -> None:
    good = amortizing_history("F03Q10000001", 10)
    perf = [
        *good[:4],
        *good[5:],  # one missing month -> monthly gap
        good[6],  # repeated month
        perf_row("F03Q19999999", "200305", "1000.00"),  # loan without origination
        perf_row("F03Q10000001", "202701", "1000.00"),  # after the cutoff
        # Balance jumps above its previous value and above schedule, without modification.
        perf_row("F03Q10000001", "200401", "150000.00", loan_age="12"),
        perf_row("F03Q10000001", "200402", "0.00", loan_age="13", actual_loss="100"),
    ]
    orig = [orig_row(), orig_row(loan_id="F03Q10000001")]  # duplicated loan id
    out = _checks(tmp_path, orig, perf)
    assert out["dup_loan_ids"] == 1
    assert out["dup_loan_months"] == 1
    assert out["perf_loans_without_orig"] == 1
    assert out["periods_after_cutoff"] == 1
    assert out["monthly_gaps"] >= 1
    assert out["upb_increase_unexplained"] >= 1
    assert out["upb_above_schedule_current"] >= 1
    assert out["loss_outside_credit_events"] == 1


def test_impossible_dates(tmp_path: Path) -> None:
    orig = [
        orig_row(first_payment_date="200302", maturity_date="200301"),
        orig_row(loan_id="F03Q10000002", first_payment_date="200201"),
        orig_row(loan_id="F02Q10000003"),
    ]
    out = _checks(tmp_path, orig, amortizing_history("F03Q10000001", 2))
    assert out["maturity_not_after_first_payment"] == 1
    assert out["first_payment_before_vintage"] == 1
    assert out["loan_id_vintage_mismatch"] == 1
    assert out["term_mismatch"] >= 1


def test_suppress_small_cells() -> None:
    df = pd.DataFrame({"category": ["a", "b"], "loans": [150, 12]})
    out = suppress_small(df, "loans", 100)
    assert out["loans"].tolist() == [150, "<100"]


def test_definition_changes_flags_partial_categories() -> None:
    cat = pd.DataFrame(
        {
            "vintage": [2016, 2017, 2016, 2017],
            "variable": ["valuation_method"] * 2 + ["occupancy"] * 2,
            "category": ["NULL", "2", "P", "P"],
            "loans": [500, 500, 500, 500],
        }
    )
    out = definition_changes(cat, [2016, 2017])
    assert set(out["category"]) == {"NULL", "2"}


def test_update_datos_md_replaces_only_generated_block(tmp_path: Path) -> None:
    md = tmp_path / "datos.md"
    md.write_text(f"# Datos\nprosa\n{BEGIN}\nviejo\n{END}\nfin\n", encoding="utf-8")
    summary = pd.DataFrame({"vintage": [2003], "loans": [1], "monthly_rows": [2], "dup": [0]})
    manifest = pd.DataFrame(
        {
            "vintage": [2003],
            "zip_name": ["sample_2003.zip"],
            "sha256": ["abc"],
            "origination_rows": [1],
            "performance_rows": [2],
        }
    )
    update_datos_md(summary, manifest, md)
    text = md.read_text(encoding="utf-8")
    assert "viejo" not in text
    assert text.startswith("# Datos\nprosa\n") and text.endswith("fin\n")
    assert "sample_2003.zip" in text


def test_update_datos_md_needs_markers(tmp_path: Path) -> None:
    md = tmp_path / "datos.md"
    md.write_text("sin marcadores", encoding="utf-8")
    with pytest.raises(ValueError, match="markers"):
        update_datos_md(pd.DataFrame({"vintage": [], "loans": [], "monthly_rows": []}),
                        pd.DataFrame(), md)  # fmt: skip
