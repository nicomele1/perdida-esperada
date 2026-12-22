"""Data quality checks on the ingested Freddie Mac sample.

Writes aggregated tables to ``reports/tables`` (one row per vintage, never one per loan) and
refreshes the generated section of ``docs/datos.md``. Counts of anomalies are exact; tables
that describe loan characteristics suppress cells below ``publication.min_cell_loans``.

Usage: ``python -m perdida_esperada.quality``
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from perdida_esperada import db, published
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.ingest import MANIFEST_PATH

TABLES_DIR = ROOT / "reports" / "tables"
DATOS_MD = ROOT / "docs" / "datos.md"
BEGIN, END = "<!-- BEGIN GENERATED -->", "<!-- END GENERATED -->"

# Each check is a scalar query on the CTEs o (origination), p (performance) and s (performance
# with previous/next record of the same loan). Keys become columns of calidad_resumen.csv.
CHECKS: dict[str, str] = {
    "loans": "SELECT count(*) FROM o",
    "monthly_rows": "SELECT count(*) FROM p",
    "dup_loan_ids": "SELECT count(*) - count(DISTINCT loan_id) FROM o",
    "dup_loan_months": (
        "SELECT count(*) FROM (SELECT loan_id, period FROM p GROUP BY ALL HAVING count(*) > 1)"
    ),
    "perf_loans_without_orig": (
        "SELECT count(DISTINCT loan_id) FROM p WHERE loan_id NOT IN (SELECT loan_id FROM o)"
    ),
    "orig_loans_without_perf": (
        "SELECT count(*) FROM o WHERE loan_id NOT IN (SELECT DISTINCT loan_id FROM p)"
    ),
    "loan_id_vintage_mismatch": (
        "SELECT count(*) FROM o WHERE substr(loan_id, 2, 2) <> right(CAST($v AS VARCHAR), 2)"
    ),
    "missing_key_dates": (
        "SELECT count(*) FROM o WHERE first_payment_date IS NULL OR maturity_date IS NULL"
    ),
    "maturity_not_after_first_payment": (
        "SELECT count(*) FROM o WHERE maturity_date <= first_payment_date"
    ),
    "first_payment_before_vintage": "SELECT count(*) FROM o WHERE year(first_payment_date) < $v",
    "first_payment_after_next_year": (
        "SELECT count(*) FROM o WHERE year(first_payment_date) > $v + 1"
    ),
    "term_mismatch": (
        "SELECT count(*) FROM o "
        "WHERE orig_term <> datediff('month', first_payment_date, maturity_date) + 1"
    ),
    "periods_after_cutoff": "SELECT count(*) FROM p WHERE period > CAST($cutoff AS DATE)",
    "rows_before_first_payment": (
        "SELECT count(*) FROM p JOIN o USING (loan_id) WHERE p.period < o.first_payment_date"
    ),
    "loan_age_mismatch_unmodified": (
        "SELECT count(*) FROM p JOIN o USING (loan_id) WHERE p.modification_flag IS NULL "
        "AND p.loan_age <> datediff('month', o.first_payment_date, p.period) + 1"
    ),
    "monthly_gaps": "SELECT count(*) FROM s WHERE datediff('month', prev_period, period) > 1",
    "zero_balance_without_date": (
        "SELECT count(*) FROM p WHERE zero_balance_code IS NOT NULL AND zero_balance_date IS NULL"
    ),
    "records_after_zero_balance": (
        "SELECT count(*) FROM s WHERE zero_balance_code IS NOT NULL AND next_period IS NOT NULL"
    ),
    "negative_upb": "SELECT count(*) FROM p WHERE current_upb < 0",
    "upb_increase_unexplained": (
        "SELECT count(*) FROM s WHERE current_upb > prev_upb + 1 AND loan_age > 7 "
        "AND modification_flag IS NULL AND payment_deferral IS NULL "
        "AND zero_balance_code IS NULL"
    ),
    "upb_above_schedule_current": (
        "SELECT count(*) FROM p JOIN o USING (loan_id) "
        "WHERE p.delinquency_status = '00' AND p.modification_flag IS NULL "
        "AND p.payment_deferral IS NULL AND coalesce(p.non_interest_bearing_upb, 0) = 0 "
        "AND p.zero_balance_code IS NULL AND p.loan_age > 6 AND p.loan_age <= o.orig_term "
        "AND p.current_upb > 1.01 * scheduled_balance(o.orig_upb, o.orig_rate, o.orig_term, "
        "p.loan_age)"
    ),
    "loss_outside_credit_events": (
        "SELECT count(*) FROM p WHERE actual_loss IS NOT NULL "
        "AND coalesce(zero_balance_code, '') NOT IN ('02', '03', '09', '15')"
    ),
    "interest_bearing_upb_not_derivable": (
        "SELECT count(interest_bearing_upb_exception) FROM performance_raw WHERE vintage = $v"
    ),
    "ever_90dpd_or_reo_loans": (
        "SELECT count(DISTINCT loan_id) FROM p WHERE months_delinquent >= 3 OR reo_acquisition"
    ),
}

SCHEDULE_MACRO = """
CREATE OR REPLACE TEMP MACRO scheduled_balance(p, rate, n, k) AS
    CASE WHEN rate > 0
         THEN p * (pow(1 + rate / 1200, n) - pow(1 + rate / 1200, k))
                / (pow(1 + rate / 1200, n) - 1)
         ELSE p * (1 - k / n) END;
"""

CTE = """
WITH o AS (SELECT * FROM origination WHERE vintage = $v),
p AS (SELECT * FROM performance WHERE vintage = $v),
s AS (
    SELECT *,
        lag(period) OVER w AS prev_period,
        lag(current_upb) OVER w AS prev_upb,
        lead(period) OVER w AS next_period
    FROM p WINDOW w AS (PARTITION BY loan_id ORDER BY period)
)
"""

MISSING_VARS = (
    "credit_score", "ltv", "cltv", "dti", "mi_pct", "num_units", "occupancy", "property_type",
    "loan_purpose", "channel", "first_time_homebuyer", "num_borrowers", "msa", "state",
    "orig_rate", "orig_upb", "valuation_method", "vantage_score",
)  # fmt: skip

CATEGORY_VARS = (
    "loan_purpose", "property_type", "occupancy", "channel", "first_time_homebuyer",
    "num_units", "num_borrowers", "program_indicator", "harp_indicator", "valuation_method",
    "super_conforming", "amortization_type", "interest_only", "orig_term_group",
)  # fmt: skip


def suppress_small(df: pd.DataFrame, count_col: str, min_cell: int) -> pd.DataFrame:
    """Replace counts below ``min_cell`` with the text ``"<min_cell"`` (publication rule)."""
    out = df.copy()
    small = out[count_col] < min_cell
    out[count_col] = out[count_col].astype(object)
    out.loc[small, count_col] = f"<{min_cell}"
    return out


def vintage_checks(con: duckdb.DuckDBPyConnection, vintage: int, cutoff: str) -> dict[str, int]:
    """Run every check in ``CHECKS`` for one vintage."""
    row: dict[str, int] = {"vintage": vintage}
    for name, sql in CHECKS.items():
        query = CTE + sql
        params = {k: x for k, x in (("v", vintage), ("cutoff", cutoff)) if f"${k}" in query}
        result = con.execute(query, params).fetchone()
        row[name] = int(result[0])
    return row


def missing_table(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Share of loans with a missing (or 'not available') value, by vintage and variable."""
    cols = ", ".join(f"avg(CASE WHEN {v} IS NULL THEN 1 ELSE 0 END) AS {v}" for v in MISSING_VARS)
    df = con.execute(
        f"SELECT vintage, count(*) AS loans, {cols} FROM origination GROUP BY 1 ORDER BY 1"
    ).df()
    return df.melt(id_vars=["vintage", "loans"], var_name="variable", value_name="missing_share")


def category_table(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Loan counts by vintage, categorical variable and category."""
    parts = []
    for var in CATEGORY_VARS:
        expr = (
            "CASE WHEN orig_term = 360 THEN '360' ELSE 'other' END"
            if var == "orig_term_group"
            else f"CAST({var} AS VARCHAR)"
        )
        parts.append(
            f"SELECT vintage, '{var}' AS variable, coalesce({expr}, 'NULL') AS category, "
            f"count(*) AS loans FROM origination GROUP BY ALL"
        )
    sql = " UNION ALL ".join(parts) + " ORDER BY variable, category, vintage"
    return con.execute(sql).df()


def definition_changes(categories: pd.DataFrame, vintages: list[int]) -> pd.DataFrame:
    """Categories that do not appear in every vintage: candidates for definition changes."""
    g = categories.groupby(["variable", "category"])["vintage"]
    span = g.agg(first_vintage="min", last_vintage="max", vintages_present="nunique")
    span = span.reset_index()
    return span[span["vintages_present"] < len(vintages)].reset_index(drop=True)


def monthly_delinquency(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Share of active loans 90+ days past due or in REO, by month (all sample vintages)."""
    return con.execute(
        """
        SELECT period,
               count(*) AS active_loans,
               avg(CASE WHEN months_delinquent >= 3 OR reo_acquisition THEN 1 ELSE 0 END)
                   AS share_90dpd_or_reo
        FROM performance
        WHERE zero_balance_code IS NULL
        GROUP BY 1 ORDER BY 1
        """
    ).df()


def december_serious_delinquency(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Sample share of active loans 90+ days past due each December (REO excluded).

    Mirrors Freddie Mac's serious delinquency definition as far as the dataset allows: loan
    counts, three or more payments past due, loans already in REO are no longer loans.
    """
    return con.execute(
        """
        SELECT year(period) AS year,
               count(*) AS active_loans,
               100 * avg(CASE WHEN months_delinquent >= 3 THEN 1 ELSE 0 END)
                   AS sample_serious_delinquency_pct
        FROM performance
        WHERE month(period) = 12 AND zero_balance_code IS NULL
          AND NOT coalesce(reo_acquisition, false)
        GROUP BY 1 ORDER BY 1
        """
    ).df()


def compare_published(sample: pd.DataFrame, published_path: Path) -> pd.DataFrame:
    """Join the sample December rates with Freddie Mac's published rates."""
    pub = pd.read_csv(published_path)
    out = pub.merge(sample, on="year", how="left")
    out["ratio_sample_to_published"] = (
        out["sample_serious_delinquency_pct"] / out["serious_delinquency_pct"]
    )
    cols = [
        "year", "serious_delinquency_pct", "sample_serious_delinquency_pct",
        "ratio_sample_to_published", "active_loans", "source",
    ]  # fmt: skip
    return out[cols]


def _markdown(df: pd.DataFrame) -> str:
    header = "| " + " | ".join(map(str, df.columns)) + " |"
    sep = "|" + "---|" * len(df.columns)
    rows = ["| " + " | ".join(map(str, r)) + " |" for r in df.itertuples(index=False)]
    return "\n".join([header, sep, *rows])


def _comparison_block(comparison: pd.DataFrame | None) -> list[str]:
    if comparison is None or comparison.empty:
        return []
    shown = comparison.drop(columns=["source"]).round(3)
    return [
        "### Morosidad grave en diciembre: muestra frente a la cifra publicada (%)",
        "",
        _markdown(shown),
        "",
        "Fuente de la cifra publicada: Freddie Mac, Monthly Volume Summary de diciembre,"
        " Table 6 (total unifamiliar). La URL de cada año está en"
        " `reports/tables/calidad_comparacion_publicada.csv`.",
        "",
    ]


def update_datos_md(
    summary: pd.DataFrame,
    manifest: pd.DataFrame,
    path: Path = DATOS_MD,
    comparison: pd.DataFrame | None = None,
) -> None:
    """Replace the generated block of docs/datos.md with the current tables."""
    text = path.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        raise ValueError(f"{path} lacks the generated-section markers")
    key_cols = ["vintage", "zip_name", "sha256", "origination_rows", "performance_rows"]
    anomalies = summary.drop(columns=["loans", "monthly_rows"]).set_index("vintage").T
    block = "\n".join(
        [
            BEGIN,
            "",
            "Generado por `python -m perdida_esperada.quality`. No editar a mano.",
            "",
            "### Archivos procesados",
            "",
            _markdown(manifest[key_cols]),
            "",
            "### Pruebas de calidad por año de originación (conteos)",
            "",
            _markdown(anomalies.reset_index(names="prueba")),
            "",
            *_comparison_block(comparison),
            END,
        ]
    )
    start, stop = text.index(BEGIN), text.index(END) + len(END)
    path.write_text(text[:start] + block + text[stop:], encoding="utf-8")


def run(tables_dir: Path = TABLES_DIR) -> pd.DataFrame:
    """Run all checks, write the tables and refresh docs/datos.md; return the summary."""
    tree = load_assumptions()
    cutoff = value(tree, "data.performance_cutoff")
    min_cell = value(tree, "publication.min_cell_loans")
    tables_dir.mkdir(parents=True, exist_ok=True)
    con = db.connect(read_only=True)
    try:
        con.execute(SCHEDULE_MACRO)
        vintages = [
            r[0]
            for r in con.execute("SELECT DISTINCT vintage FROM origination ORDER BY 1").fetchall()
        ]
        summary = pd.DataFrame([vintage_checks(con, v, cutoff) for v in vintages])
        summary.to_csv(tables_dir / "calidad_resumen.csv", index=False)
        missing_table(con).to_csv(tables_dir / "calidad_faltantes.csv", index=False)
        categories = category_table(con)
        definition_changes(categories, vintages).to_csv(
            tables_dir / "calidad_cambios_categorias.csv", index=False
        )
        suppress_small(categories, "loans", min_cell).to_csv(
            tables_dir / "calidad_categorias.csv", index=False
        )
        monthly = monthly_delinquency(con)
        monthly = monthly[monthly["active_loans"] >= min_cell]
        monthly.to_csv(tables_dir / "calidad_mora_mensual.csv", index=False)
        comparison = None
        if published.OUT_PATH.exists():
            comparison = compare_published(december_serious_delinquency(con), published.OUT_PATH)
            comparison.to_csv(tables_dir / "calidad_comparacion_publicada.csv", index=False)
    finally:
        con.close()
    manifest = pd.read_csv(MANIFEST_PATH)
    update_datos_md(summary, manifest, comparison=comparison)
    return summary


if __name__ == "__main__":
    print(run().T.to_string())
