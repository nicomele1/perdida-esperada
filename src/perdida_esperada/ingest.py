"""Reproducible ingestion: Freddie Mac sample zips -> Parquet, plus macro series and DuckDB views.

Each ``sample_YYYY.zip`` is read as a stream (never unpacked to disk). Every field is stored as
text, exactly as published, so nothing is lost; typing and missing-value codes are applied in
the DuckDB views of ``sql/views.sql``. The SHA-256 of each zip is kept in a manifest so anyone
can check they processed the same files.

Usage: ``python -m perdida_esperada.ingest [--delete-zips] [--skip-macro]``
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import zipfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from perdida_esperada import db, macro, published
from perdida_esperada.config import ROOT
from perdida_esperada.layout import ORIGINATION_COLUMNS, PERFORMANCE_COLUMNS, names

RAW_DIR = ROOT / "data" / "raw" / "freddie"
PARQUET_DIR = db.PARQUET_DIR
MANIFEST_PATH = ROOT / "data" / "processed" / "manifest.csv"
ZIP_PATTERN = re.compile(r"^sample_(\d{4})\.zip$")


@dataclass(frozen=True)
class IngestRecord:
    """What was read from one zip file."""

    vintage: int
    zip_name: str
    sha256: str
    zip_bytes: int
    origination_rows: int
    performance_rows: int
    ingested_at: str


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """Hex SHA-256 of a file, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def vintage_from_name(name: str) -> int:
    """Origination year from a ``sample_YYYY.zip`` file name."""
    match = ZIP_PATTERN.match(name)
    if not match:
        raise ValueError(f"Not a sample zip name: {name}")
    return int(match.group(1))


def _count_lines(zf: zipfile.ZipFile, member: str) -> int:
    count = 0
    with zf.open(member) as fh:
        for _ in fh:
            count += 1
    return count


def _member_to_parquet(
    con: duckdb.DuckDBPyConnection,
    zf: zipfile.ZipFile,
    member: str,
    columns: tuple[tuple[str, str], ...],
    vintage: int,
    target: Path,
) -> int:
    """Stream one pipe-delimited member into Parquet; return the number of rows written."""
    expected_rows = _count_lines(zf, member)
    with zf.open(member) as fh:
        rel = con.read_csv(
            fh,
            delimiter="|",
            header=False,
            columns={name: "VARCHAR" for name in names(columns)},
        )
        rel = rel.project(f"{int(vintage)}::INTEGER AS vintage, *")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".parquet.tmp")
        rel.write_parquet(str(tmp), compression="zstd")
    written = con.execute("SELECT count(*) FROM read_parquet(?)", [str(tmp)]).fetchone()[0]
    if written != expected_rows:
        tmp.unlink()
        raise ValueError(f"{member}: {expected_rows} lines in file but {written} rows parsed")
    if "interest_bearing_upb" in names(columns):
        drop_derivable_upb(con, tmp, target)
        tmp.unlink()
    else:
        tmp.replace(target)
    return int(written)


UPB_IDENTITY = """
    TRY_CAST(nullif(trim(interest_bearing_upb), '') AS DECIMAL(14, 2)) IS NOT DISTINCT FROM (
        TRY_CAST(nullif(trim(current_upb), '') AS DECIMAL(14, 2))
        - coalesce(TRY_CAST(nullif(trim(non_interest_bearing_upb), '') AS DECIMAL(14, 2)), 0)
    )
"""


def drop_derivable_upb(con: duckdb.DuckDBPyConnection, source: Path, target: Path) -> int:
    """Store ``interest_bearing_upb`` only where it is not derivable; return those rows.

    The General User Guide defines Current Actual UPB as interest-bearing plus non-interest-
    bearing UPB, so the interest-bearing column (about half of the stored bytes) is almost always
    current_upb minus non_interest_bearing_upb, to the cent. Rounding to the nearest $1,000 in the
    first six months breaks it in a few rows. Those rows keep the published text in
    ``interest_bearing_upb_exception`` (an empty string for a blank); all other rows store NULL
    there and the view ``performance`` rebuilds the value. Nothing is lost.
    """
    out = target.with_suffix(".parquet.slim")
    src = source.as_posix()
    con.execute(
        f"COPY (SELECT * EXCLUDE (interest_bearing_upb), "
        f"CASE WHEN {UPB_IDENTITY} THEN NULL ELSE coalesce(interest_bearing_upb, '') END "
        f"AS interest_bearing_upb_exception FROM read_parquet('{src}')) "
        f"TO '{out.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
    )
    exceptions = con.execute(
        f"SELECT count(interest_bearing_upb_exception) FROM read_parquet('{out.as_posix()}')"
    ).fetchone()[0]
    out.replace(target)
    return int(exceptions)


def ingest_zip(zip_path: Path, parquet_dir: Path, con: duckdb.DuckDBPyConnection) -> IngestRecord:
    """Convert one ``sample_YYYY.zip`` into two Parquet files and return its record."""
    vintage = vintage_from_name(zip_path.name)
    members = {
        "origination": (f"sample_orig_{vintage}.txt", ORIGINATION_COLUMNS),
        "performance": (f"sample_perf_{vintage}.txt", PERFORMANCE_COLUMNS),
    }
    rows: dict[str, int] = {}
    with zipfile.ZipFile(zip_path) as zf:
        present = set(zf.namelist())
        for kind, (member, columns) in members.items():
            if member not in present:
                raise ValueError(f"{zip_path.name} has no {member}; found {sorted(present)}")
            target = parquet_dir / kind / f"sample_{vintage}.parquet"
            rows[kind] = _member_to_parquet(con, zf, member, columns, vintage, target)
    return IngestRecord(
        vintage=vintage,
        zip_name=zip_path.name,
        sha256=sha256_file(zip_path),
        zip_bytes=zip_path.stat().st_size,
        origination_rows=rows["origination"],
        performance_rows=rows["performance"],
        ingested_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def read_manifest(path: Path = MANIFEST_PATH) -> dict[int, dict[str, str]]:
    """Manifest rows keyed by vintage (empty if the file does not exist)."""
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {int(row["vintage"]): row for row in csv.DictReader(fh)}


def write_manifest(rows: dict[int, dict[str, str]], path: Path = MANIFEST_PATH) -> None:
    """Write manifest rows sorted by vintage."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(IngestRecord.__dataclass_fields__)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for vintage in sorted(rows):
            writer.writerow({k: rows[vintage][k] for k in fields})


def ingest_all(
    raw_dir: Path = RAW_DIR,
    parquet_dir: Path = PARQUET_DIR,
    manifest_path: Path = MANIFEST_PATH,
    delete_zips: bool = False,
) -> list[IngestRecord]:
    """Ingest every sample zip in ``raw_dir`` that is new or changed; return the new records.

    With ``delete_zips`` the zip is removed only after its Parquet files were written and its
    hash recorded in the manifest.
    """
    manifest = read_manifest(manifest_path)
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'; SET enable_progress_bar=false")
    done: list[IngestRecord] = []
    for zip_path in sorted(raw_dir.glob("sample_*.zip")):
        vintage = vintage_from_name(zip_path.name)
        known = manifest.get(vintage)
        if known and known["sha256"] == sha256_file(zip_path):
            print(f"{zip_path.name}: already ingested (same SHA-256)")
        else:
            record = ingest_zip(zip_path, parquet_dir, con)
            manifest[vintage] = {k: str(v) for k, v in asdict(record).items()}
            write_manifest(manifest, manifest_path)
            done.append(record)
            print(
                f"{zip_path.name}: {record.origination_rows} loans, "
                f"{record.performance_rows} monthly rows"
            )
        if delete_zips:
            zip_path.unlink()
            print(f"{zip_path.name}: deleted after ingestion")
    con.close()
    return done


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--delete-zips", action="store_true", help="remove zips once ingested")
    parser.add_argument(
        "--skip-macro", action="store_true", help="do not download macro or benchmark data"
    )
    args = parser.parse_args(argv)
    ingest_all(delete_zips=args.delete_zips)
    if not args.skip_macro:
        macro.fetch_all()
        published.fetch_all().to_csv(published.OUT_PATH, index=False)
    db.build_database()
    print(f"DuckDB views written to {db.DB_PATH}")


if __name__ == "__main__":
    main()
