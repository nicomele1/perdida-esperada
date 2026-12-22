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


def read_parquet(path: Path) -> pd.DataFrame:
    """Read a Parquet file with DuckDB (pandas would need pyarrow, which is not installed)."""
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    try:
        return con.execute(f"SELECT * FROM read_parquet('{path.as_posix()}')").df()
    finally:
        con.close()


def _write(df: pd.DataFrame, path: Path) -> None:
    con = duckdb.connect()
    con.register("df", df)
    con.execute(f"COPY df TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    con.close()


MODEL_DATASET_PATH = ROOT / "data" / "processed" / "pd12_dataset.parquet"

MODEL_DATASET_SQL = """
WITH s AS (SELECT * FROM read_parquet('{snapshots}') WHERE snapshot = CAST($snapshot AS DATE)),
o AS (
    SELECT loan_id, credit_score, ltv, dti, orig_rate, loan_purpose, property_type, state,
           orig_upb, first_payment_date
    FROM origination
),
h AS (SELECT state, ref_quarter_end, hpi_state_nsa, available_date FROM hpi_state_quarterly),
j AS (
    SELECT s.snapshot, s.loan_id, s.vintage, s.current_upb, s.months_delinquent, s.age_months,
           s.default_12m, s.prepay_12m, o.* EXCLUDE (loan_id)
    FROM s JOIN o USING (loan_id)
),
cut AS (  -- latest state index already published at the cut-off
    SELECT j.loan_id, j.snapshot, h.hpi_state_nsa AS hpi_cut
    FROM j ASOF LEFT JOIN h ON j.state = h.state AND j.snapshot >= h.available_date
),
orig AS (  -- index of the last quarter that ended before the first payment
    SELECT j.loan_id, j.snapshot, h.hpi_state_nsa AS hpi_orig, h.available_date AS orig_avail
    FROM j ASOF LEFT JOIN h
      ON j.state = h.state AND j.first_payment_date - INTERVAL 1 MONTH >= h.ref_quarter_end
)
SELECT j.* EXCLUDE (first_payment_date, orig_upb),
       100 * j.current_upb / (j.orig_upb / (j.ltv / 100.0)) AS ltv_amortized,
       CASE WHEN c.hpi_cut IS NOT NULL AND g.hpi_orig IS NOT NULL
                 AND g.orig_avail <= j.snapshot AND j.ltv > 0
            THEN 100 * j.current_upb / (j.orig_upb / (j.ltv / 100.0) * c.hpi_cut / g.hpi_orig)
            WHEN j.ltv > 0 THEN 100 * j.current_upb / (j.orig_upb / (j.ltv / 100.0))
       END AS mtm_ltv
FROM j
JOIN cut c USING (loan_id, snapshot)
JOIN orig g USING (loan_id, snapshot)
"""


def build_model_dataset(
    path: Path = MODEL_DATASET_PATH, snapshots_path: Path = SNAPSHOTS_PATH
) -> pd.DataFrame:
    """December snapshots with model features (protocol, section 2), written to Parquet.

    The updated LTV divides the balance at the cut-off by the origination value moved with the
    state house price index. Only index values published by the cut-off date are used; when the
    origination quarter is not yet published, the value is not updated (amortized LTV).
    """
    con = db.connect(read_only=True)
    try:
        sql = MODEL_DATASET_SQL.format(snapshots=snapshots_path.as_posix())
        dates = con.execute(
            f"SELECT DISTINCT snapshot FROM read_parquet('{snapshots_path.as_posix()}') ORDER BY 1"
        ).fetchall()
        # One cut-off at a time keeps memory low and avoids spilling to a nearly full disk.
        frames = [con.execute(sql, {"snapshot": d[0].isoformat()}).df() for d in dates]
    finally:
        con.close()
    df = pd.concat(frames, ignore_index=True)
    # Single precision is enough for balances, ratios and rates, and halves the file.
    floats = ["current_upb", "ltv_amortized", "mtm_ltv", "orig_rate"]
    df[floats] = df[floats].astype("float32")
    small_ints = ["vintage", "months_delinquent", "age_months", "credit_score", "ltv", "dti"]
    df[small_ints] = df[small_ints].astype("Int16")
    _write(df, path)
    return df


HOLDOUT_SNAPSHOTS_PATH = ROOT / "data" / "processed" / "snapshots_holdout.parquet"
HOLDOUT_DATASET_PATH = ROOT / "data" / "processed" / "holdout_dataset.parquet"


def holdout_dates(tree: dict) -> list[date]:
    """Reserved cut-offs (protocol, section 3): each December in the reserved period and the
    reporting date, whose 12-month window ends inside the data."""
    first = date.fromisoformat(value(tree, "validation.holdout_first_snapshot"))
    last = date.fromisoformat(value(tree, "validation.holdout_last_snapshot"))
    out = [date(y, 12, 1) for y in range(first.year, last.year) if date(y, 12, 1) >= first]
    return [*out, date(last.year, last.month, 1)]


def build_holdout_dataset() -> pd.DataFrame:
    """Features and labels of the reserved cut-offs. Building them is not evaluating them: the
    labels are read only by the single final test (perdida_esperada.backtest)."""
    tree = load_assumptions()
    horizon = value(tree, "definitions.pd_horizon_months")
    con = db.connect(read_only=True)
    try:
        frames = [snapshot_outcomes(con, d, horizon, tree) for d in holdout_dates(tree)]
    finally:
        con.close()
    _write(pd.concat(frames, ignore_index=True), HOLDOUT_SNAPSHOTS_PATH)
    return build_model_dataset(HOLDOUT_DATASET_PATH, HOLDOUT_SNAPSHOTS_PATH)
