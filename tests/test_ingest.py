"""Ingestion: zip -> Parquet is lossless, checked and reproducible."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from conftest import amortizing_history, orig_row, perf_row, write_zip
from perdida_esperada.ingest import (
    ingest_all,
    ingest_zip,
    read_manifest,
    sha256_file,
    vintage_from_name,
)
from perdida_esperada.layout import (
    ORIGINATION_COLUMNS,
    PERFORMANCE_COLUMNS,
    check_header,
    names,
)


def test_layout_sizes_match_official_files() -> None:
    assert len(ORIGINATION_COLUMNS) == 31
    assert len(PERFORMANCE_COLUMNS) == 35
    assert len(set(names(ORIGINATION_COLUMNS))) == 31
    assert len(set(names(PERFORMANCE_COLUMNS))) == 35


def test_check_header() -> None:
    header = "|".join(h for _, h in ORIGINATION_COLUMNS)
    check_header(ORIGINATION_COLUMNS, header)
    with pytest.raises(ValueError, match="Header mismatch"):
        check_header(ORIGINATION_COLUMNS, header.replace("CLASSIC FICO", "CREDIT SCORE"))


def test_vintage_from_name() -> None:
    assert vintage_from_name("sample_1999.zip") == 1999
    with pytest.raises(ValueError):
        vintage_from_name("historical_data_1999Q1.zip")


def test_ingest_keeps_text_as_published(tmp_path: Path) -> None:
    zip_path = write_zip(
        tmp_path / "sample_2003.zip", 2003, [orig_row()], amortizing_history("F03Q10000001", 3)
    )
    con = duckdb.connect()
    record = ingest_zip(zip_path, tmp_path / "pq", con)
    assert (record.origination_rows, record.performance_rows) == (1, 3)
    assert record.sha256 == sha256_file(zip_path)
    row = con.execute(
        f"SELECT vintage, credit_score, orig_rate FROM '{tmp_path}/pq/origination/*.parquet'"
    ).fetchone()
    assert row == (2003, "720", "6.0")


def test_wrong_field_count_fails(tmp_path: Path) -> None:
    bad = orig_row() + "|extra"
    zip_path = write_zip(tmp_path / "sample_2003.zip", 2003, [bad], [])
    with pytest.raises(duckdb.Error):
        ingest_zip(zip_path, tmp_path / "pq", duckdb.connect())


def test_missing_member_fails(tmp_path: Path) -> None:
    import zipfile

    path = tmp_path / "sample_2003.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("sample_orig_2003.txt", orig_row() + "\n")
    with pytest.raises(ValueError, match=r"sample_perf_2003\.txt"):
        ingest_zip(path, tmp_path / "pq", duckdb.connect())


def test_interest_bearing_upb_kept_only_when_not_derivable(tmp_path: Path) -> None:
    perf = [
        perf_row("F03Q10000001", "200302", "100000.00"),
        # Rounded to $1,000 in the first months: 163,000 - 60,900 != 102,000.
        perf_row(
            "F03Q10000001",
            "200303",
            "163000.00",
            non_interest_bearing_upb="60900.00",
            interest_bearing_upb="102000.00",
        ),
    ]
    zip_path = write_zip(tmp_path / "sample_2003.zip", 2003, [orig_row()], perf)
    con = duckdb.connect()
    ingest_zip(zip_path, tmp_path / "pq", con)
    rows = con.execute(
        f"SELECT period, interest_bearing_upb_exception "
        f"FROM '{tmp_path}/pq/performance/*.parquet' ORDER BY period"
    ).fetchall()
    assert rows == [("200302", None), ("200303", "102000.00")]


def test_ingest_all_skips_known_hash_and_deletes_only_when_asked(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    write_zip(raw / "sample_2003.zip", 2003, [orig_row()], amortizing_history("F03Q10000001", 2))
    manifest = tmp_path / "manifest.csv"
    first = ingest_all(raw, tmp_path / "pq", manifest)
    assert len(first) == 1
    second = ingest_all(raw, tmp_path / "pq", manifest)
    assert second == []
    assert (raw / "sample_2003.zip").exists()
    ingest_all(raw, tmp_path / "pq", manifest, delete_zips=True)
    assert not (raw / "sample_2003.zip").exists()
    assert read_manifest(manifest)[2003]["performance_rows"] == "2"
