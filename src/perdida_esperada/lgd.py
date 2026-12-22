"""Loss given default and the check of the exposure at default.

Usage: ``python -m perdida_esperada.lgd`` (after ``perdida_esperada.survival``, which builds the
loan event table). Writes reports/tables (lgd_*.csv, ead_*.csv), a figure and reports/lgd_ead.md.

LGD of a defaulted loan, measured at a resolution cut-off:
- liquidated (credit-event zero balance code with a reported loss): one minus the net recovery,
  discounted from the liquidation month to the default month at the loan's note rate, over the
  balance at default. Net recovery = removal balance + accrued interest - actual loss, which is net
  of mortgage insurance (config: lgd.mortgage_insurance);
- cured (prepaid in full, or active and current at the cut-off): zero;
- anything else (still in workout, sold, loss not reported): unresolved, left out and counted.
"""

from __future__ import annotations

from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from perdida_esperada import db, ead
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import read_parquet
from perdida_esperada.survival import EVENTS_PATH, _months, band

TAB_DIR = ROOT / "reports" / "tables"
FIG_DIR = ROOT / "reports" / "figures"
REPORT_PATH = ROOT / "reports" / "lgd_ead.md"
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"
# Updated LTV at default, in percent; right-open bands [a, b).
MTM_LTV_EDGES = [-np.inf, 60, 80, 100, 120, np.inf]
LIQUIDATED, CURED, UNRESOLVED = "liquidado", "curado", "sin resolver"

MTM_AT_DEFAULT_SQL = """
WITH e AS (SELECT loan_id, state, default_period, first_payment_date, orig_upb, ltv,
                  upb_at_default FROM ev WHERE default_period IS NOT NULL),
h AS (SELECT state, ref_quarter_end, hpi_state_nsa, available_date FROM hpi_state_quarterly),
cut AS (SELECT e.loan_id, h.hpi_state_nsa AS hpi_def
        FROM e ASOF LEFT JOIN h ON e.state = h.state AND e.default_period >= h.available_date),
orig AS (SELECT e.loan_id, h.hpi_state_nsa AS hpi_orig
         FROM e ASOF LEFT JOIN h
           ON e.state = h.state AND e.first_payment_date - INTERVAL 1 MONTH >= h.ref_quarter_end)
SELECT e.loan_id,
       CASE WHEN e.ltv > 0 THEN 100 * e.upb_at_default
            / (e.orig_upb / (e.ltv / 100.0) * coalesce(c.hpi_def / g.hpi_orig, 1)) END AS mtm_ltv
FROM e JOIN cut c USING (loan_id) JOIN orig g USING (loan_id)
"""


def realized_lgd(
    defaults: pd.DataFrame, cutoff: date, default_codes: list[str], prepay_codes: list[str],
    status_col: str,
) -> pd.DataFrame:  # fmt: skip
    """Resolution status and LGD of defaulted loans, using only what is reported by ``cutoff``.

    ``status_col`` holds the delinquency status reported on or before the cut-off.
    """
    cut = pd.Timestamp(cutoff)
    d = defaults.copy()
    zb = pd.to_datetime(d["zb_period"])
    default = pd.to_datetime(d["default_period"])
    zb_known = zb.notna() & (zb <= cut)
    liquidated = zb_known & d["zb_code"].isin(default_codes) & d["actual_loss"].notna()
    prepaid = zb_known & d["zb_code"].isin(prepay_codes)
    active_current = ~zb_known & (pd.to_datetime(d["last_period"]) >= cut) & (d[status_col] == 0)
    d["status"] = np.select([liquidated, prepaid | active_current], [LIQUIDATED, CURED], UNRESOLVED)
    balance = d["upb_at_default"]
    recovery = d["removal_upb"].fillna(balance) + d["accrued_interest"].fillna(0) - d["actual_loss"]
    months = _months(zb, default).clip(lower=0)
    discount = np.power(1 + d["orig_rate"] / 1200.0, -months)
    d["workout_months"] = months.where(liquidated)
    d["lgd_undiscounted"] = np.where(liquidated, d["actual_loss"] / balance, 0.0)
    d["lgd_economic_undiscounted"] = np.where(liquidated, 1 - recovery / balance, 0.0)
    d["lgd"] = np.where(liquidated, 1 - recovery * discount / balance, 0.0)
    for col in ("lgd", "lgd_undiscounted", "lgd_economic_undiscounted"):
        d[col] = d[col].clip(0, 1).where(d["status"] != UNRESOLVED)
    return d


def fit_lgd(train: pd.DataFrame) -> pd.Series:
    """Balance-weighted mean LGD by updated-LTV band (the simple model)."""
    r = train[train["status"] != UNRESOLVED]
    loss = (r["lgd"] * r["upb_at_default"]).groupby(r["ltv_band"]).sum()
    return loss / r.groupby("ltv_band")["upb_at_default"].sum()


def weighted_mean(x: pd.Series, w: pd.Series) -> float:
    return float((x * w).sum() / w.sum())


def _defaults_with_ltv(events: pd.DataFrame) -> pd.DataFrame:
    d = events[events["default_period"].notna() & (events["upb_at_default"] > 0)].copy()
    con = db.connect(read_only=True)
    try:
        con.register("ev", d)
        mtm = con.execute(MTM_AT_DEFAULT_SQL).df()
    finally:
        con.close()
    d = d.merge(mtm, on="loan_id", how="left")
    d["ltv_band"] = band(d["mtm_ltv"], MTM_LTV_EDGES)
    return d


def run() -> dict:
    tree = load_assumptions()
    events = read_parquet(EVENTS_PATH)
    codes = value(tree, "definitions.default_zero_balance_codes")
    prepay = value(tree, "definitions.prepayment_zero_balance_codes")
    train_end = date.fromisoformat(value(tree, "pd_model.train_last_snapshot"))
    cut1 = date.fromisoformat(value(tree, "pd_model.early_stopping_last_snapshot"))
    cut2 = date.fromisoformat(value(tree, "pd_model.validation_last_snapshot"))
    d = _defaults_with_ltv(events)
    dp = pd.to_datetime(d["default_period"])
    train = realized_lgd(d[dp <= pd.Timestamp(train_end)], cut1, codes, prepay,
                         "months_delinquent_cut1")  # fmt: skip
    val_mask = (dp > pd.Timestamp(train_end)) & (dp <= pd.Timestamp(cut1))
    val = realized_lgd(d[val_mask], cut2, codes, prepay, "months_delinquent_cut2")

    table = fit_lgd(train)
    overall = weighted_mean(train.loc[train.status != UNRESOLVED, "lgd"],
                            train.loc[train.status != UNRESOLVED, "upb_at_default"])  # fmt: skip
    rv = val[val.status != UNRESOLVED].copy()
    rv["pred_band"] = rv["ltv_band"].map(table).fillna(overall)
    w = rv["upb_at_default"]
    metrics = pd.DataFrame(
        [
            {"modelo": "por banda de LTV", "lgd_media_predicha": weighted_mean(rv.pred_band, w),
             "error_absoluto_medio": weighted_mean((rv.lgd - rv.pred_band).abs(), w)},
            {"modelo": "constante", "lgd_media_predicha": overall,
             "error_absoluto_medio": weighted_mean((rv.lgd - overall).abs(), w)},
        ]
    )  # fmt: skip
    metrics["lgd_media_observada"] = weighted_mean(rv.lgd, w)
    metrics["creditos"] = len(rv)

    status = pd.concat(
        [s.groupby("status").size().rename(name) for name, s in (("entrenamiento", train),
                                                               ("validacion", val))], axis=1
    ).fillna(0).astype(int)  # fmt: skip
    by_band = _by_band(train, val, table, int(value(tree, "publication.min_cell_loans")))
    liq = train[train.status == LIQUIDATED]
    discount_effect = pd.DataFrame(
        [{"conjunto": "entrenamiento, liquidados", "creditos": len(liq),
          "lgd_contable": weighted_mean(liq.lgd_undiscounted, liq.upb_at_default),
          "lgd_economica_sin_descontar": weighted_mean(liq.lgd_economic_undiscounted,
                                                       liq.upb_at_default),
          "lgd_descontada": weighted_mean(liq.lgd, liq.upb_at_default),
          "meses_de_resolucion_mediana": float(liq.workout_months.median())}]
    )  # fmt: skip
    ead_check = default_balance_check(d[dp <= pd.Timestamp(cut1)])

    TAB_DIR.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(TAB_DIR / "lgd_validacion.csv", index=False)
    status.to_csv(TAB_DIR / "lgd_resolucion.csv")
    by_band.to_csv(TAB_DIR / "lgd_por_banda.csv", index=False)
    discount_effect.to_csv(TAB_DIR / "lgd_descuento.csv", index=False)
    ead_check.to_csv(TAB_DIR / "ead_saldo_al_incumplimiento.csv", index=False)
    table.rename("lgd").to_csv(TAB_DIR / "lgd_modelo.csv")
    _figure(by_band)
    write_report(metrics, status, by_band, discount_effect, ead_check, tree)
    return {"metrics": metrics, "status": status}


def _by_band(train: pd.DataFrame, val: pd.DataFrame, table: pd.Series, min_n: int) -> pd.DataFrame:
    rows = []
    for name, s in (("entrenamiento", train), ("validacion", val)):
        r = s[s.status != UNRESOLVED]
        for b, g in r.groupby("ltv_band"):
            rows.append({"conjunto": name, "banda_ltv": b, "creditos": len(g),
                         "lgd_observada": weighted_mean(g.lgd, g.upb_at_default),
                         "tasa_liquidacion": float((g.status == LIQUIDATED).mean()),
                         "lgd_modelo": float(table.get(b, np.nan))})  # fmt: skip
    out = pd.DataFrame(rows)
    low = out.banda_ltv.str.extract(r"^\[([^,]+),", expand=False).astype(float)
    out = out.assign(_low=low).sort_values(["conjunto", "_low"]).drop(columns="_low")
    return out[out.creditos >= min_n].reset_index(drop=True)


def default_balance_check(defaults: pd.DataFrame) -> pd.DataFrame:
    """Balance at default over the contractual schedule, by year of default.

    At 90 days past due three payments are missing, so the schedule three months earlier is the
    natural expectation; the schedule at the default month is shown for comparison.
    """
    d = defaults.copy()
    age = _months(pd.to_datetime(d["default_period"]), pd.to_datetime(d["first_payment_date"])) + 1
    for lag, name in ((0, "razon_vs_calendario_mismo_mes"), (3, "razon_vs_calendario_3_meses")):
        sched = ead.scheduled_balance(d["orig_upb"], d["orig_rate"], 360, (age - lag).clip(lower=0))
        d[name] = d["upb_at_default"] / sched
    d["anio_incumplimiento"] = pd.to_datetime(d["default_period"]).dt.year
    cols = ["razon_vs_calendario_mismo_mes", "razon_vs_calendario_3_meses"]
    out = d.groupby("anio_incumplimiento")[cols].median()
    out.insert(0, "creditos", d.groupby("anio_incumplimiento").size())
    total = d[cols].median().to_frame().T.assign(creditos=len(d))
    total.index = ["todos"]
    out = pd.concat([out, total[out.columns]])
    out.index.name = "anio_incumplimiento"
    return out.reset_index()


def _band_label(b: str) -> str:
    low, high = b.strip("[)").split(", ")
    if low == "-inf":
        return f"< {high}"
    return f"≥ {low}" if high == "inf" else f"{low}–{high}"


def _figure(by_band: pd.DataFrame) -> None:
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
                         "font.size": 9.5, "legend.frameon": False})  # fmt: skip
    fig, ax = plt.subplots(figsize=(7, 3.8))
    bands = [b for b in by_band.banda_ltv.unique() if b != "Faltante"]
    order = sorted(bands, key=lambda b: float(b.split(",")[0][1:]))
    x = np.arange(len(order))
    for i, (name, color, label) in enumerate(
        (
            ("entrenamiento", BLUE, "Incumplimientos ≤ 2012"),
            ("validacion", ORANGE, "Incumplimientos 2013–2015"),
        )
    ):
        s = by_band[by_band.conjunto == name].set_index("banda_ltv").reindex(order)
        ax.bar(x + (i - 0.5) * 0.38, s.lgd_observada, width=0.36, color=color, label=label)
    ax.set_xticks(x, [_band_label(b) for b in order])
    ax.set_xlabel("LTV actualizado al incumplimiento (%)")
    ax.set_ylabel("LGD ponderada por saldo")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0%}".replace("%", " %"))
    ax.grid(axis="x", visible=False)
    ax.set_title("LGD realizada por LTV actualizado (curas incluidas con LGD 0)",
                 fontweight="bold")  # fmt: skip
    ax.legend()
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "lgd_por_ltv.png", dpi=150, facecolor="white")
    plt.close(fig)


def _md(df: pd.DataFrame, digits: int = 4) -> str:
    def cell(v: object) -> str:
        if isinstance(v, float | np.floating):
            return f"{v:.{digits}f}"
        return str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    sep = "|" + "---|" * len(df.columns)
    body = ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join([head, sep, *body])


def write_report(
    metrics: pd.DataFrame, status: pd.DataFrame, by_band: pd.DataFrame,
    discount_effect: pd.DataFrame, ead_check: pd.DataFrame, tree: dict,
) -> None:  # fmt: skip
    band_wins = metrics.error_absoluto_medio.iloc[0] < metrics.error_absoluto_medio.iloc[1]
    verdict = (
        "El modelo por bandas tiene menor error que la constante en validación."
        if band_wins
        else "El modelo por bandas **no** mejora a la constante en validación: se usa la constante."
    )
    text = f"""# LGD y EAD

Generado por `python -m perdida_esperada.lgd`. Definiciones en el docstring de
`src/perdida_esperada/lgd.py` y en `docs/decisions.md`.

## Resolución de los incumplimientos

Entrenamiento: incumplimientos hasta {value(tree, "pd_model.train_last_snapshot")[:7]}, con la
resolución vista hasta {value(tree, "pd_model.early_stopping_last_snapshot")[:7]}. Validación:
incumplimientos posteriores hasta {value(tree, "pd_model.early_stopping_last_snapshot")[:7]}, con la
resolución vista hasta {value(tree, "pd_model.validation_last_snapshot")[:7]}.

{_md(status.reset_index().rename(columns={"status": "estado"}))}

Los créditos sin resolver quedan fuera. Si las resoluciones largas tienen más pérdida (juicios
hipotecarios largos), la LGD medida está sesgada hacia abajo.

## Efecto del descuento (tasa del crédito)

{_md(discount_effect)}

La LGD contable es la pérdida reportada sobre el saldo al incumplimiento; incluye los intereses
no pagados. La LGD económica no los cuenta como pérdida: el costo del tiempo entra por el descuento
a la tasa del crédito, que es lo que pide NIIF 9. Las tres son solo de créditos liquidados (sin
curas).

## Modelo y validación

LGD ponderada por saldo por banda de LTV actualizado al incumplimiento (curas con LGD 0).

{_md(by_band)}

{_md(metrics)}

{verdict}

Figura: `reports/figures/lgd_por_ltv.png`.

## EAD

La cartera es de hipotecas a tasa fija totalmente desembolsadas: no hay factor de conversión de
crédito (CCF). La EAD esperada es el saldo del calendario de amortización. La tabla compara el
saldo real al incumplimiento con el calendario, en mediana, por año de incumplimiento.

{_md(ead_check)}
"""
    REPORT_PATH.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    out = run()
    print(out["status"])
    print(out["metrics"].to_string())
