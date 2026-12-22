"""Phase 2 exploration: eight figures, using only data before the holdout period.

Every figure has its data written to ``reports/tables/exploracion_*.csv`` so any number quoted
from a figure can be traced. Usage: ``python -m perdida_esperada.explore``
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from perdida_esperada import db
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import SNAPSHOTS_PATH

FIG_DIR = ROOT / "reports" / "figures"
TAB_DIR = ROOT / "reports" / "tables"
# Validated default palette (dataviz skill, light mode): first three categorical slots.
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
SERIES = [BLUE, ORANGE, AQUA, "#f2a600", "#ee7fac"]
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"

FICO_BINS = [300, 620, 660, 700, 740, 780, 851]
FICO_LABELS = ["<620", "620–659", "660–699", "700–739", "740–779", "≥780"]
LTV_BINS = [0, 60, 70, 80, 90, 95, 200]
LTV_LABELS = ["≤60", "60–70", "70–80", "80–90", "90–95", ">95"]
DTI_BINS = [0, 20, 30, 36, 43, 50, 66]
DTI_LABELS = ["≤20", "20–30", "30–36", "36–43", "43–50", ">50"]


def _style() -> None:
    plt.rcParams.update(
        {
            "figure.dpi": 110,
            "savefig.dpi": 140,
            "font.size": 9.5,
            "axes.edgecolor": INK2,
            "axes.labelcolor": INK,
            "axes.titlesize": 10.5,
            "axes.titleweight": "bold",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.8,
            "xtick.color": INK2,
            "ytick.color": INK2,
            "lines.linewidth": 2,
            "legend.frameon": False,
            "axes.axisbelow": True,
        }
    )


def _pct_axis(ax: plt.Axes, decimals: int = 1) -> None:
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{100 * v:.{decimals}f} %"))


def band(series: pd.Series, bins: list[float], labels: list[str], right: bool = True) -> pd.Series:
    """Bin a numeric series; missing values become the label 'Faltante'."""
    out = pd.cut(series, bins=bins, labels=labels, right=right)
    return out.cat.add_categories(["Faltante"]).fillna("Faltante")


def _save(fig: plt.Figure, name: str) -> Path:
    path = FIG_DIR / f"{name}.png"
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def snapshots_with_features(con) -> pd.DataFrame:
    """December snapshots joined with origination characteristics."""
    return con.execute(
        f"""
        SELECT s.snapshot, s.loan_id, s.vintage, s.default_12m, s.prepay_12m,
               o.credit_score, o.ltv, o.dti
        FROM read_parquet('{SNAPSHOTS_PATH.as_posix()}') s
        JOIN origination o USING (loan_id)
        """
    ).df()


def fig_default_and_unemployment(snap: pd.DataFrame, unemp: pd.DataFrame) -> Path:
    rate = snap.groupby("snapshot").agg(loans=("loan_id", "size"), pd12=("default_12m", "mean"))
    rate.index = pd.to_datetime(rate.index)
    u = unemp.assign(ref_month=pd.to_datetime(unemp["ref_month"]))
    u = u[u["ref_month"].dt.month == 12].set_index("ref_month")["unemployment_rate"]
    u = u[(u.index >= rate.index.min()) & (u.index <= rate.index.max() + pd.DateOffset(years=1))]
    rate.to_csv(TAB_DIR / "exploracion_pd12_por_corte.csv")
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(7.5, 5), sharex=True, height_ratios=[3, 2])
    a1.plot(rate.index, rate["pd12"], color=BLUE, marker="o", markersize=4)
    a1.set_title("Incumplimiento en los 12 meses siguientes a cada corte de diciembre")
    _pct_axis(a1)
    a2.plot(u.index, u.to_numpy() / 100, color=ORANGE)
    a2.set_title("Desempleo en diciembre (BLS)")
    _pct_axis(a2, 0)
    a2.set_xlabel("Fecha de corte")
    fig.tight_layout()
    return _save(fig, "01_pd12_y_desempleo")


def hazards_by_age(con, last_period: str, term: int, max_age: int = 180) -> pd.DataFrame:
    """Monthly default and prepayment hazards by loan age, pooled over all vintages."""
    return con.execute(
        f"""
        WITH r AS (
            SELECT p.loan_id, p.period,
                   datediff('month', o.first_payment_date, p.period) + 1 AS age,
                   (p.months_delinquent >= 3
                       AND coalesce(p.disaster_delinquency, '') <> 'Y'
                       AND coalesce(p.borrower_assistance, '') <> 'F')
                   OR coalesce(p.reo_acquisition, false)
                   OR p.zero_balance_code IN ('02', '03', '09', '15') AS is_default,
                   p.zero_balance_code = '01' AS is_prepay
            FROM performance p JOIN origination o USING (loan_id)
            WHERE o.orig_term = {term} AND p.period <= DATE '{last_period}'
              AND p.period >= o.first_payment_date
        ),
        fd AS (SELECT loan_id, min(period) AS first_default FROM r WHERE is_default GROUP BY 1)
        SELECT age,
               count(*) AS at_risk,
               sum(CASE WHEN r.period = fd.first_default THEN 1 ELSE 0 END) AS defaults,
               sum(CASE WHEN coalesce(is_prepay, false) THEN 1 ELSE 0 END) AS prepays
        FROM r LEFT JOIN fd USING (loan_id)
        WHERE (fd.first_default IS NULL OR r.period <= fd.first_default) AND age <= {max_age}
        GROUP BY 1 ORDER BY 1
        """
    ).df()


def fig_hazards(haz: pd.DataFrame) -> Path:
    haz = haz.assign(h_default=haz.defaults / haz.at_risk, h_prepay=haz.prepays / haz.at_risk)
    haz.to_csv(TAB_DIR / "exploracion_riesgos_por_edad.csv", index=False)
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9, 3.4))
    a1.plot(haz.age, haz.h_default, color=BLUE)
    a1.set_title("Riesgo mensual de incumplimiento")
    _pct_axis(a1, 2)
    a2.plot(haz.age, haz.h_prepay, color=ORANGE)
    a2.set_title("Riesgo mensual de prepago")
    _pct_axis(a2, 1)
    for ax in (a1, a2):
        ax.set_xlabel("Meses desde el primer pago")
    fig.tight_layout()
    return _save(fig, "02_riesgos_por_edad")


def cumulative_default_by_cohort(con, last_period: str, term: int) -> pd.DataFrame:
    """Share of originated loans that have defaulted by each age, by group of vintages."""
    df = con.execute(
        f"""
        WITH d AS (
            SELECT p.loan_id,
                   min(datediff('month', o.first_payment_date, p.period) + 1) AS default_age
            FROM performance p JOIN origination o USING (loan_id)
            WHERE o.orig_term = {term} AND p.period <= DATE '{last_period}'
              AND ((p.months_delinquent >= 3 AND coalesce(p.disaster_delinquency, '') <> 'Y'
                    AND coalesce(p.borrower_assistance, '') <> 'F')
                   OR coalesce(p.reo_acquisition, false)
                   OR p.zero_balance_code IN ('02', '03', '09', '15'))
            GROUP BY 1
        )
        SELECT o.vintage, d.default_age
        FROM origination o LEFT JOIN d USING (loan_id)
        WHERE o.orig_term = {term} AND o.vintage <= {last_period[:4]}
        """
    ).df()
    groups = [(1999, 2003), (2004, 2007), (2008, 2012), (2013, 2017)]
    last_year = int(last_period[:4])
    rows = []
    for lo, hi in groups:
        sub = df[(df.vintage >= lo) & (df.vintage <= hi)]
        horizon = min(120, (last_year - hi) * 12 + 1)
        ages = np.arange(1, horizon + 1)
        defaulted = sub["default_age"].to_numpy()
        for a in ages:
            share = np.mean(np.nan_to_num(defaulted, nan=np.inf) <= a)
            rows.append({"grupo": f"{lo}–{hi}", "age": a, "share": share, "loans": len(sub)})
    return pd.DataFrame(rows)


def fig_cohorts(cum: pd.DataFrame) -> Path:
    cum.to_csv(TAB_DIR / "exploracion_incumplimiento_acumulado.csv", index=False)
    fig, ax = plt.subplots(figsize=(7.5, 4))
    for color, (name, g) in zip(SERIES, cum.groupby("grupo"), strict=False):
        ax.plot(g.age, g.share, color=color, label=name)
        ax.annotate(name, (g.age.iloc[-1], g.share.iloc[-1]), xytext=(4, 0),
                    textcoords="offset points", va="center", color=INK, fontsize=8.5)  # fmt: skip
    ax.set_title("Créditos que ya incumplieron, por grupo de años de originación")
    ax.set_xlabel("Meses desde el primer pago")
    _pct_axis(ax, 0)
    fig.tight_layout()
    return _save(fig, "03_incumplimiento_acumulado_por_cohorte")


def fig_bands(snap: pd.DataFrame, min_cell: int) -> Path:
    specs = [
        ("credit_score", FICO_BINS, FICO_LABELS, "Puntaje FICO", False),
        ("ltv", LTV_BINS, LTV_LABELS, "LTV original (%)", True),
        ("dti", DTI_BINS, DTI_LABELS, "DTI original (%)", True),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6), sharey=True)
    tables = []
    for ax, (col, bins, labels, title, right) in zip(axes, specs, strict=True):
        b = band(snap[col], bins, labels, right)
        t = snap.groupby(b, observed=True)["default_12m"].agg(["size", "mean"])
        t = t[t["size"] >= min_cell]
        tables.append(t.assign(variable=col).rename_axis("banda").reset_index())
        colors = [INK2 if lab == "Faltante" else BLUE for lab in t.index.astype(str)]
        ax.bar(t.index.astype(str), t["mean"], color=colors, width=0.7)
        ax.set_title(title)
        ax.tick_params(axis="x", rotation=40)
        ax.grid(axis="x", visible=False)
    _pct_axis(axes[0])
    axes[0].set_ylabel("PD a 12 meses observada")
    pd.concat(tables).to_csv(TAB_DIR / "exploracion_pd12_por_banda.csv", index=False)
    fig.suptitle("Tasa de incumplimiento a 12 meses por variable de originación (cortes 1999–2020)",
                 fontweight="bold", fontsize=10.5)  # fmt: skip
    fig.tight_layout()
    return _save(fig, "04_pd12_por_variable")


def severities(con, last_period: str, term: int) -> pd.DataFrame:
    """Loss over removal balance for liquidated loans disposed up to ``last_period``."""
    return con.execute(
        f"""
        SELECT year(p.zero_balance_date) AS year, o.ltv, p.actual_loss AS loss,
               p.zero_balance_removal_upb AS removal_upb
        FROM performance p JOIN origination o USING (loan_id)
        WHERE o.orig_term = {term} AND p.zero_balance_code IN ('02', '03', '09', '15')
          AND p.actual_loss IS NOT NULL AND p.zero_balance_removal_upb > 0
          AND p.zero_balance_date <= DATE '{last_period}'
        """
    ).df()


def _weighted_severity(df: pd.DataFrame, by: pd.Series | str, min_cell: int) -> pd.DataFrame:
    """Balance-weighted severity: sum of losses over sum of liquidated balances, per group."""
    g = df.groupby(by, observed=True).agg(
        liquidations=("loss", "size"), loss=("loss", "sum"), upb=("removal_upb", "sum")
    )
    g["severity"] = g["loss"] / g["upb"]
    return g[g["liquidations"] >= min_cell]


def fig_severity(sev: pd.DataFrame, min_cell: int) -> Path:
    by_year = _weighted_severity(sev, "year", min_cell)
    by_ltv = _weighted_severity(sev, band(sev["ltv"], LTV_BINS, LTV_LABELS), min_cell)
    by_year.to_csv(TAB_DIR / "exploracion_severidad_por_anio.csv")
    by_ltv.rename_axis("banda_ltv").to_csv(TAB_DIR / "exploracion_severidad_por_ltv.csv")
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    a1.bar(by_year.index.astype(str), by_year["severity"], color=BLUE, width=0.7)
    a1.set_title("Por año de liquidación")
    a1.tick_params(axis="x", rotation=60)
    a2.bar(by_ltv.index.astype(str), by_ltv["severity"], color=BLUE, width=0.7)
    a2.set_title("Por LTV original (%)")
    for ax in (a1, a2):
        ax.grid(axis="x", visible=False)
    _pct_axis(a1, 0)
    a1.set_ylabel("Pérdidas / saldos liquidados")
    fig.suptitle("Severidad de la pérdida en créditos liquidados", fontweight="bold",
                 fontsize=10.5)  # fmt: skip
    fig.tight_layout()
    return _save(fig, "05_severidad")


def fig_hpi(snap: pd.DataFrame, hpi: pd.DataFrame) -> Path:
    rate = snap.groupby("snapshot")["default_12m"].mean()
    rate.index = pd.to_datetime(rate.index)
    h = hpi.assign(ref_month=pd.to_datetime(hpi["ref_month"]))
    h = h[h.ref_month.dt.month == 12].set_index(h.ref_month[h.ref_month.dt.month == 12].dt.year)
    rows = []
    for snap_date, pd12 in rate.items():
        y = snap_date.year
        if y in h.index and y + 1 in h.index:
            change = h.loc[y + 1, "hpi_usa_sa"] / h.loc[y, "hpi_usa_sa"] - 1
            rows.append({"corte": y, "pd12": pd12, "hpi_change_next_12m": change})
    df = pd.DataFrame(rows)
    df.to_csv(TAB_DIR / "exploracion_pd12_vs_hpi.csv", index=False)
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    ax.scatter(df.hpi_change_next_12m, df.pd12, s=40, color=BLUE, edgecolor="white", linewidth=1)
    for _, r in df.iterrows():
        if r.corte in (2006, 2007, 2008, 2009, 2012, 2019, 2020):
            ax.annotate(str(int(r.corte)), (r.hpi_change_next_12m, r.pd12), xytext=(5, 3),
                        textcoords="offset points", fontsize=8.5, color=INK)  # fmt: skip
    ax.axvline(0, color=INK2, linewidth=0.8)
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{100 * v:.0f} %"))
    _pct_axis(ax)
    ax.set_xlabel("Variación del índice de precios de vivienda (FHFA) en los 12 meses siguientes")
    ax.set_ylabel("PD a 12 meses observada")
    ax.set_title("Más incumplimiento cuando caen los precios de vivienda")
    fig.tight_layout()
    return _save(fig, "06_pd12_vs_precios_vivienda")


def fig_mix(con, term: int, last_vintage: int) -> Path:
    mix = con.execute(
        f"""
        SELECT vintage, median(credit_score) AS fico_mediana, median(ltv) AS ltv_mediana,
               avg(CASE WHEN dti IS NULL THEN 1 ELSE 0 END) AS dti_faltante,
               avg(CASE WHEN loan_purpose = 'P' THEN 1 ELSE 0 END) AS compra
        FROM origination WHERE orig_term = {term} AND vintage <= {last_vintage}
        GROUP BY 1 ORDER BY 1
        """
    ).df()
    mix.to_csv(TAB_DIR / "exploracion_mezcla_por_cosecha.csv", index=False)
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.3))
    axes[0].plot(mix.vintage, mix.fico_mediana, color=BLUE)
    axes[0].set_title("FICO mediano")
    axes[1].plot(mix.vintage, mix.compra, color=BLUE)
    axes[1].set_title("Créditos de compra (no refinanciación)")
    _pct_axis(axes[1], 0)
    axes[2].plot(mix.vintage, mix.dti_faltante, color=BLUE)
    axes[2].set_title("DTI faltante")
    _pct_axis(axes[2], 0)
    for ax in axes:
        ax.set_xlabel("Año de originación")
    fig.suptitle("La cartera cambia de un año de originación a otro", fontweight="bold",
                 fontsize=10.5)  # fmt: skip
    fig.tight_layout()
    return _save(fig, "07_mezcla_por_cosecha")


def fig_outcomes(snap: pd.DataFrame) -> Path:
    shares = snap.groupby("snapshot").agg(
        incumple=("default_12m", "mean"), prepaga=("prepay_12m", "mean")
    )
    shares.index = pd.to_datetime(shares.index)
    shares.to_csv(TAB_DIR / "exploracion_prepago_por_corte.csv")
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    ax.plot(shares.index, shares["prepaga"], color=ORANGE, marker="o", markersize=4)
    ax.set_title("Prepago en los 12 meses siguientes a cada corte de diciembre")
    ax.set_xlabel("Fecha de corte")
    _pct_axis(ax, 0)
    fig.tight_layout()
    return _save(fig, "08_prepago_por_corte")


def run() -> list[Path]:
    """Build every exploration figure and its data table."""
    _style()
    tree = load_assumptions()
    term = value(tree, "data.original_term_months")
    min_cell = value(tree, "publication.min_cell_loans")
    holdout = value(tree, "validation.holdout_first_snapshot")
    last_period = f"{int(holdout[:4]) - 1}-12-01"
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    con = db.connect(read_only=True)
    try:
        snap = snapshots_with_features(con)
        unemp = con.execute("SELECT * FROM unemployment").df()
        hpi = con.execute("SELECT * FROM hpi_usa_monthly").df()
        paths = [
            fig_default_and_unemployment(snap, unemp),
            fig_hazards(hazards_by_age(con, last_period, term)),
            fig_cohorts(cumulative_default_by_cohort(con, last_period, term)),
            fig_bands(snap, min_cell),
            fig_severity(severities(con, last_period, term), min_cell),
            fig_hpi(snap, hpi),
            fig_mix(con, term, int(last_period[:4])),
            fig_outcomes(snap),
        ]
    finally:
        con.close()
    return paths


if __name__ == "__main__":
    for p in run():
        print(p.relative_to(ROOT))
