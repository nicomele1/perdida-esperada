"""DuckDB database holding only views over the Parquet and macro files."""

from __future__ import annotations

from pathlib import Path

import duckdb

from perdida_esperada.config import ROOT

DB_PATH = ROOT / "data" / "processed" / "perdida.duckdb"
SQL_DIR = ROOT / "sql"
PARQUET_DIR = ROOT / "data" / "processed" / "parquet"
MACRO_DIR = ROOT / "data" / "processed" / "macro"


def render_sql(name: str, **paths: Path) -> str:
    """Read ``sql/<name>`` and substitute ``{placeholder}`` paths (POSIX form)."""
    text = (SQL_DIR / name).read_text(encoding="utf-8")
    for key, path in paths.items():
        text = text.replace("{" + key + "}", Path(path).resolve().as_posix())
    return text


def connect(path: Path = DB_PATH, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open the project database with a memory limit suited to a 6 GB machine."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    con.execute("SET memory_limit='2GB'; SET enable_progress_bar=false")
    return con


def build_database(
    path: Path = DB_PATH, parquet_dir: Path = PARQUET_DIR, macro_dir: Path = MACRO_DIR
) -> None:
    """Create (or replace) the loan views and, if the macro files exist, the macro views."""
    con = connect(path)
    try:
        con.execute(render_sql("views.sql", parquet_dir=parquet_dir))
        if (macro_dir / "unemployment.csv").exists():
            con.execute(render_sql("macro_views.sql", macro_dir=macro_dir))
    finally:
        con.close()
