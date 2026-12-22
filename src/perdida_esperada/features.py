"""Observation snapshots and 12-month outcomes.

At each cut-off date a loan enters if it is active, not in default and has started paying; its
features may use only data up to that date, and its label only the following months.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from perdida_esperada import db
from perdida_esperada.config import ROOT, load_assumptions, value

SNAPSHOTS_PATH = ROOT / "data" / "processed" / "snapshots_december.parquet"


def _sql_list(codes: list[str]) -> str:
    return "(" + ", ".join(f"'{c}'" for c in codes) + ")"


def snapshot_outcomes(
    con: duckdb.DuckDBPyConnection, snapshot: date, horizon: int, tree: dict
) -> pd.DataFrame:
    """Eligible loans at ``snapshot`` (first day of its month) with their outcome flags."""
    text = (db.SQL_DIR / "snapshot_outcomes.sql").read_text(encoding="utf-8")
    for key in ("default", "prepayment", "censoring"):
        codes = value(tree, f"definitions.{key}_zero_balance_codes")
        name = {"default": "default", "prepayment": "prepay", "censoring": "censor"}[key]
        text = text.replace(f"${name}_codes", _sql_list(codes))
    params = {
        "snapshot": snapshot.isoformat(),
        "term": value(tree, "data.original_term_months"),
        "horizon": horizon,
    }
    return con.execute(text, params).df()


def december_snapshot_dates(last_window_end: date, horizon: int, first_year: int) -> list[date]:
    """December cut-offs whose outcome window ends on or before ``last_window_end``."""
    out = []
    year = first_year
    while True:
        snap = date(year, 12, 1)
        end_year, end_month = divmod(snap.month - 1 + horizon, 12)
        if date(year + end_year, end_month + 1, 1) > last_window_end:
            break
        out.append(snap)
        year += 1
    return out


def build_december_snapshots(path: Path = SNAPSHOTS_PATH) -> pd.DataFrame:
    """December snapshots before the holdout period, written to Parquet."""
    tree = load_assumptions()
    horizon = value(tree, "definitions.pd_horizon_months")
    holdout_start = date.fromisoformat(value(tree, "validation.holdout_first_snapshot"))
    last_window_end = date(holdout_start.year - 1, 12, 1)
    dates = december_snapshot_dates(last_window_end, horizon, value(tree, "data.first_vintage"))
    con = db.connect(read_only=True)
    try:
        frames = [snapshot_outcomes(con, d, horizon, tree) for d in dates]
    finally:
        con.close()
    out = pd.concat(frames, ignore_index=True)
    _write(out, path)
    return out


def _write(df: pd.DataFrame, path: Path) -> None:
    con = duckdb.connect()
    con.register("df", df)
    con.execute(f"COPY df TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    con.close()
