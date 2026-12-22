"""Expected credit loss under IFRS 9 at the reporting date (config: portfolio.reporting_date).

Usage: ``python -m perdida_esperada.ecl``. Writes aggregate tables (ecl_*.csv) and
reports/ecl.md. Only aggregates leave the machine.

For loan i, scenario s and month k after the reporting date:

    ECL = sum_k  PD_marginal(i, s, k) * LGD(i, s, k) * EAD(i, k) * (1 + r_i / 12)^-k

- PD_marginal: shape from the survival model (prepayment as a competing risk). The level of year 1
  is the loan's M0 PD; later years use the survival model's conditional PD of the loan's cell.
  Each year gets the satellite shift of the scenario; from ``satellite.reversion_year`` on, the
  long-run shift.
- EAD: contractual balance three payments before the default month (no CCF).
- LGD: LTV-band model at the LTV projected with the scenario's house prices.
- r_i: the loan's current note rate, used as the effective interest rate.
Stage 1 sums 12 months, stage 2 the remaining term; stage 3 is LGD times the current balance.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from perdida_esperada import db, ead, scenarios
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import _write, build_model_dataset, read_parquet
from perdida_esperada.lgd import MTM_LTV_EDGES
from perdida_esperada.pd_model import TAB_DIR
from perdida_esperada.survival import FICO_EDGES, LTV_EDGES, band, load_model, predict_hazard

PORTFOLIO_SNAPSHOT_PATH = ROOT / "data" / "processed" / "portfolio_snapshot.parquet"
PORTFOLIO_PATH = ROOT / "data" / "processed" / "portfolio_dataset.parquet"
ECL_LOANS_PATH = ROOT / "data" / "processed" / "ecl_loans.parquet"
REPORT_PATH = ROOT / "reports" / "ecl.md"
HORIZON = 360
PAYMENT_LAG = 3  # payments missing at 90 days past due (lgd.default_balance_check)

PORTFOLIO_SQL = """
SELECT CAST($date AS DATE) AS snapshot, p.loan_id, p.vintage, p.current_upb, p.months_delinquent,
       datediff('month', o.first_payment_date, p.period) + 1 AS age_months,
       CAST(NULL AS BOOLEAN) AS default_12m, CAST(NULL AS BOOLEAN) AS prepay_12m,
       p.current_rate, coalesce(p.reo_acquisition, false) AS reo, p.disaster_delinquency,
       p.borrower_assistance
FROM performance p JOIN origination o USING (loan_id)
WHERE p.period = CAST($date AS DATE) AND o.orig_term = $term AND p.zero_balance_code IS NULL
  AND p.period >= o.first_payment_date AND p.current_upb > 0
"""


def build_portfolio(tree: dict) -> pd.DataFrame:
    """Every active 360-month loan at the reporting date, with the PD model features."""
    rep = date.fromisoformat(value(tree, "portfolio.reporting_date"))
    con = db.connect(read_only=True)
    try:
        params = {"date": date(rep.year, rep.month, 1).isoformat(),
                  "term": value(tree, "data.original_term_months")}  # fmt: skip
        base = con.execute(PORTFOLIO_SQL, params).df()
    finally:
        con.close()
    extra = base[["loan_id", "current_rate", "reo", "disaster_delinquency", "borrower_assistance"]]
    _write(base.drop(columns=extra.columns[1:]), PORTFOLIO_SNAPSHOT_PATH)
    df = build_model_dataset(PORTFOLIO_PATH, PORTFOLIO_SNAPSHOT_PATH)
    return df.merge(extra, on="loan_id", how="left")


def assign_stage(df: pd.DataFrame, tree: dict, ratio: float | None = None) -> np.ndarray:
    """IFRS 9 stage: 3 in default, 2 with a significant increase in credit risk, else 1."""
    md = df["months_delinquent"].fillna(0).astype(int)
    exempt = (df["disaster_delinquency"] == "Y") | (df["borrower_assistance"] == "F")
    in_default = ((md >= 3) & ~exempt) | df["reo"].astype(bool)
    dpd_months = value(tree, "definitions.sicr_days_past_due") // 30
    ratio = value(tree, "staging.sicr_pd_ratio") if ratio is None else ratio
    abs_inc = value(tree, "staging.sicr_pd_abs_increase")
    relative = (df["pd_now"] >= ratio * df["pd_orig"]) & (df["pd_now"] - df["pd_orig"] >= abs_inc)
    on_plan = bool(value(tree, "staging.forbearance_is_sicr"))
    assistance = df["borrower_assistance"].notna() & on_plan
    sicr = (md >= dpd_months) | assistance | relative
    return np.select([in_default, sicr], [3, 2], 1)


def score_pd(df: pd.DataFrame) -> pd.DataFrame:
    """M0 PD now, and the PD expected at origination for the same age.

    The origination reference keeps the current age (so that seasoning is not read as an increase
    in risk, IFRS 9 B5.5.11) but uses what was expected when the loan was granted: no delinquency
    and the LTV of the contractual schedule, without house price changes.
    """
    now = df.assign(months_delinquent=df["months_delinquent"].clip(upper=2))
    orig = df.assign(months_delinquent=0, mtm_ltv=df["ltv_amortized"].astype(float))
    return df.assign(pd_now=scenarios.m0_scores(now), pd_orig=scenarios.m0_scores(orig))


def survival_curves(model: dict, cells: pd.DataFrame) -> dict[tuple, tuple]:
    """Marginal default probability and survival at the start of each month, by cell."""
    out = {}
    for age, fico, ltv in cells.itertuples(index=False):
        hd, hp = predict_hazard(model, np.arange(age + 1, age + HORIZON + 1), fico, ltv)
        prev = np.concatenate([[1.0], np.cumprod(1.0 - hd - hp)[:-1]])
        out[(age, fico, ltv)] = (prev * hd, prev)
    return out


def year_shifts(sat: dict, path: pd.DataFrame, reversion_year: int) -> np.ndarray:
    """Satellite logit shift for each year of the horizon under one scenario."""
    years = HORIZON // 12
    x = path.sort_values("year")[sat["variables"]].to_numpy()
    explicit = scenarios.shift(np.asarray(sat["theta"]), x)
    out = np.full(years, sat["long_run_shift"])
    n = min(len(explicit), reversion_year - 1)
    out[:n] = explicit[:n]
    return out


def hpi_path(path: pd.DataFrame, long_run: float, reversion_year: int) -> np.ndarray:
    """Cumulative house price index (1 at the reporting date) at the end of each month."""
    annual = np.full(HORIZON // 12, long_run)
    g = path.sort_values("year")["hpi_growth"].to_numpy()
    n = min(len(g), reversion_year - 1)
    annual[:n] = g[:n]
    monthly = np.repeat((1 + annual) ** (1 / 12), 12)
    return np.cumprod(monthly)


def lgd_lookup(ltv: np.ndarray, table: pd.Series, overall: float) -> np.ndarray:
    """LGD of the band that contains each updated LTV (percent); missing LTV gets ``overall``."""
    labels = [f"[{MTM_LTV_EDGES[i]:g}, {MTM_LTV_EDGES[i + 1]:g})"
              for i in range(len(MTM_LTV_EDGES) - 1)]  # fmt: skip
    values = np.array([table.get(lab, overall) for lab in labels])
    idx = np.clip(np.searchsorted(MTM_LTV_EDGES, ltv, side="right") - 1, 0, len(values) - 1)
    return np.where(np.isnan(ltv), overall, values[idx])


def loan_ecl(
    loans: pd.DataFrame, curves: dict, delta: np.ndarray, hpi: np.ndarray,
    lgd_table: pd.Series, lgd_overall: float,
) -> pd.DataFrame:  # fmt: skip
    """12-month and lifetime ECL (and PD) of each loan under one scenario."""
    k = np.arange(1, HORIZON + 1)
    keys = list(zip(loans.age_months, loans.fico_band, loans.ltv_band, strict=True))
    m = np.vstack([curves[c][0] for c in keys])
    prev = np.vstack([curves[c][1] for c in keys])
    year = (k - 1) // 12
    starts = np.arange(0, HORIZON, 12)
    q = np.add.reduceat(m, starts, axis=1) / prev[:, starts]  # conditional PD by year
    # Year 1: the loan's own M0 PD (it sees current delinquency and LTV). From year 2: the survival
    # curve of its cell; a delinquent loan has defaulted or cured by then.
    ttc = np.clip(q, 0, 1 - 1e-6)
    ttc[:, 0] = np.clip(loans["pd_now"].to_numpy(), 0, 1 - 1e-6)
    pit = scenarios.apply_shift(ttc, delta[None, :])
    marginal = m * (pit / q)[:, year]
    cum = np.minimum(np.cumsum(marginal, axis=1), 1.0)  # cumulative PD never above 1
    marginal = np.diff(cum, axis=1, prepend=0.0)

    remaining = (HORIZON - loans["age_months"].to_numpy())[:, None]
    alive = k[None, :] <= remaining
    upb = loans["current_upb"].to_numpy()[:, None]
    rate = loans["current_rate"].to_numpy()[:, None]
    paid = np.clip(k[None, :] - PAYMENT_LAG, 0, None)
    exposure = ead.scheduled_balance(upb, rate, remaining, paid) * alive
    value_now = upb[:, 0] / (loans["mtm_ltv"].to_numpy() / 100.0)
    ltv = 100 * exposure / (value_now[:, None] * hpi[None, :])
    lgd = lgd_lookup(ltv, lgd_table, lgd_overall)
    discount = np.power(1 + rate / 1200.0, -k[None, :])
    loss = marginal * lgd * exposure * discount * alive
    return pd.DataFrame(
        {"ecl_12m": loss[:, :12].sum(axis=1), "ecl_lifetime": loss.sum(axis=1),
         "pd_12m": (marginal[:, :12] * alive[:, :12]).sum(axis=1),
         "pd_lifetime": np.clip((marginal * alive).sum(axis=1), 0, 1)},
        index=loans.index,
    )  # fmt: skip


def run(chunk: int = 4000) -> dict:
    tree = load_assumptions()
    df = score_pd(build_portfolio(tree))
    df["stage"] = assign_stage(df, tree)
    df["fico_band"] = band(df["credit_score"], FICO_EDGES)
    df["ltv_band"] = band(df["ltv"], LTV_EDGES)
    df["age_months"] = df["age_months"].astype(int).clip(1, HORIZON - 1)

    surv = load_model()
    sat = scenarios.load()
    lgd_table = pd.read_csv(TAB_DIR / "lgd_modelo.csv", index_col=0)["lgd"]
    lgd_overall = float(pd.read_csv(TAB_DIR / "lgd_validacion.csv")
                        .query("modelo == 'constante'")["lgd_media_predicha"].iloc[0])  # fmt: skip
    paths = scenarios.scenario_paths(tree)
    rev = int(value(tree, "satellite.reversion_year"))
    curves = survival_curves(surv, df[["age_months", "fico_band", "ltv_band"]].drop_duplicates())

    stage3_lgd = lgd_lookup(df["mtm_ltv"].to_numpy(dtype=float), lgd_table, lgd_overall)
    results = {}
    for s in scenarios.SCENARIOS:
        p = paths[paths.scenario == s]
        delta = year_shifts(sat, p, rev)
        hpi = hpi_path(p, sat["long_run_hpi_growth"], rev)
        parts = [loan_ecl(df.iloc[i:i + chunk], curves, delta, hpi, lgd_table, lgd_overall)
                 for i in range(0, len(df), chunk)]  # fmt: skip
        r = pd.concat(parts)
        r["ecl"] = np.select([df.stage == 1, df.stage == 2],
                             [r.ecl_12m, r.ecl_lifetime], stage3_lgd * df.current_upb)  # fmt: skip
        results[s] = r
    weights = paths.drop_duplicates("scenario").set_index("scenario")["weight"]
    df["ecl_weighted"] = sum(weights[s] * results[s]["ecl"] for s in scenarios.SCENARIOS)
    for s in scenarios.SCENARIOS:
        df[f"ecl_{s}"] = results[s]["ecl"]
        df[f"ecl12_{s}"] = np.where(df.stage == 3, stage3_lgd * df.current_upb,
                                    results[s]["ecl_12m"])  # fmt: skip
        df[f"ecl_lifetime_{s}"] = np.where(df.stage == 3, stage3_lgd * df.current_upb,
                                           results[s]["ecl_lifetime"])  # fmt: skip
    df["pd_12m_base"] = results["base"]["pd_12m"]
    df["lgd_now"] = stage3_lgd
    _write(df, ECL_LOANS_PATH)  # loan level: stays in data/processed (not published)
    tables = summarize(df, tree, weights)
    write_report(tables, tree, weights)
    return tables


def summarize(df: pd.DataFrame, tree: dict, weights: pd.Series) -> dict[str, pd.DataFrame]:
    min_n = int(value(tree, "publication.min_cell_loans"))
    cols = {"creditos": ("loan_id", "size"), "saldo": ("current_upb", "sum"),
            "pe_ponderada": ("ecl_weighted", "sum"),
            **{f"pe_{s}": (f"ecl_{s}", "sum") for s in scenarios.SCENARIOS}}  # fmt: skip
    by_stage = df.groupby("stage").agg(**cols).reset_index()
    tot = {"stage": "total", **{k: df[c].agg(f) for k, (c, f) in cols.items()}}
    by_stage = pd.concat([by_stage.astype({"stage": str}), pd.DataFrame([tot])], ignore_index=True)
    by_stage["cobertura_ponderada"] = by_stage.pe_ponderada / by_stage.saldo
    by_stage = by_stage[by_stage.creditos >= min_n]

    # Stress: every loan on lifetime ECL under each scenario, and SICR threshold sensitivity.
    stress = pd.DataFrame(
        [{"escenario": s, "peso": float(weights[s]), "pe_etapas": float(df[f"ecl_{s}"].sum()),
          "pe_toda_la_vida_todos": float(df[f"ecl_lifetime_{s}"].sum())}
         for s in scenarios.SCENARIOS]
    )  # fmt: skip
    stress["cobertura_etapas"] = stress.pe_etapas / df.current_upb.sum()
    rows = []
    for ratio in (1.5, 2.0, 3.0):
        st = assign_stage(df, tree, ratio=ratio)
        ecl = sum(
            weights[s] * np.select([st == 1, st == 2], [df[f"ecl12_{s}"], df[f"ecl_lifetime_{s}"]],
                                   df[f"ecl_lifetime_{s}"])
            for s in scenarios.SCENARIOS
        )  # fmt: skip
        rows.append({"umbral_pd_relativo": ratio, "creditos_etapa_2": int((st == 2).sum()),
                     "pe_ponderada": float(ecl.sum())})  # fmt: skip
    sensitivity = pd.DataFrame(rows)
    pd_by_stage = (
        df.groupby("stage")
        .agg(creditos=("loan_id", "size"), pd12_ttc_m0=("pd_now", "mean"),
             pd12_base=("pd_12m_base", "mean"), lgd_actual=("lgd_now", "mean"),
             ltv_actualizado_mediana=("mtm_ltv", "median"))
        .reset_index()
    )  # fmt: skip
    pd_by_stage = pd_by_stage[pd_by_stage.creditos >= min_n]
    tables = {"ecl_por_etapa": by_stage, "ecl_estres": stress, "ecl_sensibilidad_sicr": sensitivity,
              "ecl_parametros_por_etapa": pd_by_stage}  # fmt: skip
    for name, t in tables.items():
        t.to_csv(TAB_DIR / f"{name}.csv", index=False)
    return tables


def _md(df: pd.DataFrame, digits: int = 4) -> str:
    def cell(v: object) -> str:
        if isinstance(v, float | np.floating):
            return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.{digits}f}"
        return str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    body = ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, "|" + "---|" * len(df.columns), *body])


def write_report(tables: dict, tree: dict, weights: pd.Series) -> None:
    w = ", ".join(f"{s} {weights[s]:.0%}".replace("%", " %") for s in scenarios.SCENARIOS)
    text = f"""# Pérdida esperada NIIF 9 al {value(tree, "portfolio.reporting_date")}

Generado por `python -m perdida_esperada.ecl`. Método en el docstring de
`src/perdida_esperada/ecl.py`. Montos en dólares de saldo de la muestra (no de toda la cartera de
Freddie Mac). Escenarios y pesos ilustrativos ({w}); ver `config/assumptions.yaml`.

## Por etapa

{_md(tables["ecl_por_etapa"])}

## Escenarios

`pe_etapas`: etapa 1 a 12 meses, etapa 2 de por vida, etapa 3 con PD 1.
`pe_toda_la_vida_todos`: todos los créditos con pérdida de por vida (cota superior).

{_md(tables["ecl_estres"])}

## Sensibilidad al umbral relativo de SICR

{_md(tables["ecl_sensibilidad_sicr"])}

## Parámetros promedio por etapa

{_md(tables["ecl_parametros_por_etapa"])}
"""
    REPORT_PATH.write_text(text, encoding="utf-8")


def summarize_saved() -> dict[str, pd.DataFrame]:
    """Rebuild the tables and the report from the saved loan-level results."""
    tree = load_assumptions()
    weights = scenarios.scenario_paths(tree).drop_duplicates("scenario").set_index("scenario")
    df = read_parquet(ECL_LOANS_PATH)
    tables = summarize(df, tree, weights["weight"])
    write_report(tables, tree, weights["weight"])
    return tables


if __name__ == "__main__":
    import sys

    out = summarize_saved() if "--summary-only" in sys.argv else run()
    for name, t in out.items():
        print(name)
        print(t.to_string(index=False))
