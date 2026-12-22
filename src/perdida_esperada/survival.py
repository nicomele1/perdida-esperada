"""Lifetime default curve: discrete-time hazard with prepayment as a competing risk.

Usage: ``python -m perdida_esperada.survival``. The model is fitted on what was observed up to the
end of the early-stopping window (protocol: no data after 2015-12 enters any fit) and checked on
the December 2015 cohort over 2016-2020.

Each loan contributes one row per month at risk. Because the covariates are fixed at origination
and the age effect is piecewise constant, the likelihood depends only on the counts per cell
(age bucket, FICO band, LTV band, outcome); the model is fitted on those counts.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import duckdb
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from perdida_esperada import db
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import MODEL_DATASET_PATH, _sql_list, _write, read_parquet

EVENTS_PATH = ROOT / "data" / "processed" / "loan_events.parquet"
MODELS_DIR = ROOT / "data" / "processed" / "models"
TAB_DIR = ROOT / "reports" / "tables"
FIG_DIR = ROOT / "reports" / "figures"
BLUE, ORANGE, GREEN, INK, INK2, GRID = (
    "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e6e6e6"
)  # fmt: skip

CENSORED, DEFAULT, PREPAY = 0, 1, 2
# Piecewise-constant age effect: bucket starts, in months since the first payment (age 1 = first
# payment month). The last bucket also covers ages never observed in the fit window.
AGE_STARTS = [1, 4, 7, 13, 19, 25, 37, 49, 61, 85, 121, 181]
FICO_EDGES = [300, 620, 680, 740, 780, 851]
LTV_EDGES = [0, 60.5, 80.5, 90.5, 95.5, 1000]
MISSING = "Faltante"


def _months(later: pd.Series, earlier: pd.Series) -> pd.Series:
    return (later.dt.year - earlier.dt.year) * 12 + (later.dt.month - earlier.dt.month)


def loan_events(con: duckdb.DuckDBPyConnection, vintage: int, tree: dict) -> pd.DataFrame:
    """Event table of one vintage (sql/loan_events.sql)."""
    text = (db.SQL_DIR / "loan_events.sql").read_text(encoding="utf-8")
    codes = _sql_list(value(tree, "definitions.default_zero_balance_codes"))
    params = {
        "vintage": vintage,
        "term": value(tree, "data.original_term_months"),
        "cut1": value(tree, "pd_model.early_stopping_last_snapshot"),
        "cut2": value(tree, "pd_model.validation_last_snapshot"),
    }
    return con.execute(text.replace("$default_codes", codes), params).df()


def build_loan_events(path: Path = EVENTS_PATH) -> pd.DataFrame:
    """One row per 360-month loan with its first default date and its exit (all vintages)."""
    tree = load_assumptions()
    first, last = value(tree, "data.first_vintage"), value(tree, "data.last_vintage")
    con = db.connect(read_only=True)
    try:
        frames = [loan_events(con, v, tree) for v in range(first, last + 1)]
    finally:
        con.close()
    out = pd.concat(frames, ignore_index=True)
    _write(out, path)
    return out


def exits(events: pd.DataFrame, cutoff: date, prepay_codes: list[str]) -> pd.DataFrame:
    """Age at exit and outcome for every loan, seeing only what happened up to ``cutoff``.

    A default or prepayment after the cut-off is not seen: the loan is censored at its age at the
    cut-off. Other zero balance codes (for example loan sales) censor the loan where they occur.
    """
    cut = pd.Timestamp(cutoff)
    fpd = pd.to_datetime(events["first_payment_date"])
    default = pd.to_datetime(events["default_period"])
    zb = pd.to_datetime(events["zb_period"])
    last = pd.to_datetime(events["last_period"]).clip(upper=cut)
    is_default = default.notna() & (default <= cut)
    is_prepay = ~is_default & events["zb_code"].isin(prepay_codes) & zb.notna() & (zb <= cut)
    exit_date = last.where(~is_prepay, zb).where(~is_default, default)
    out = pd.DataFrame(
        {
            "loan_id": events["loan_id"],
            "age": _months(exit_date, fpd) + 1,
            "event": np.select([is_default, is_prepay], [DEFAULT, PREPAY], CENSORED),
            "fico_band": band(events["credit_score"], FICO_EDGES),
            "ltv_band": band(events["ltv"], LTV_EDGES),
        }
    )
    return out[(fpd <= cut) & (out["age"] >= 1)].reset_index(drop=True)


def band(x: pd.Series, edges: list[float]) -> pd.Series:
    """Right-open bands [a, b) labelled by their edges; missing values get their own band."""
    labels = [f"[{edges[i]:g}, {edges[i + 1]:g})" for i in range(len(edges) - 1)]
    out = pd.cut(pd.to_numeric(x), edges, right=False, labels=labels).astype(object)
    return out.where(out.notna(), MISSING).astype(str)


def life_table(ex: pd.DataFrame, by: list[str] | None = None) -> pd.DataFrame:
    """At-risk count, defaults and prepayments by age (and by the ``by`` columns).

    A loan is at risk at every age from 1 to its exit age; its event, if any, is at the exit age.
    """
    by = by or []
    keys = [*by, "age"]
    counts = (
        ex.assign(d=ex["event"] == DEFAULT, p=ex["event"] == PREPAY, n=1)
        .groupby(keys, observed=True)[["n", "d", "p"]].sum()
        .rename(columns={"n": "exits"})
    )  # fmt: skip
    tables = []
    groups = counts.groupby(level=by, observed=True) if by else [((), counts)]
    for key, g in groups:
        g = g.droplevel(by) if by else g
        ages = np.arange(1, int(g.index.max()) + 1)
        g = g.reindex(ages, fill_value=0)
        t = pd.DataFrame(
            {
                "age": ages,
                "at_risk": g["exits"][::-1].cumsum()[::-1].to_numpy(),
                "defaults": g["d"].to_numpy(),
                "prepayments": g["p"].to_numpy(),
            }
        )
        for col, k in zip(by, key if isinstance(key, tuple) else (key,), strict=True):
            t[col] = k
        tables.append(t)
    return pd.concat(tables, ignore_index=True)


def kaplan_meier_default(table: pd.DataFrame) -> np.ndarray:
    """1 - KM survival for default, treating prepayment as censoring."""
    h = table["defaults"].to_numpy() / table["at_risk"].to_numpy()
    return 1.0 - np.cumprod(1.0 - h)


def cumulative_incidence(hd: np.ndarray, hp: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Cumulative default and marginal default probability with competing hazards.

    S_t = prod_{k<=t} (1 - hd_k - hp_k); marginal_t = S_{t-1} hd_t; CIF_t = sum of marginals.
    With hp = 0 this is 1 - KM. With the observed hazards it is the Aalen-Johansen estimator.
    """
    surv = np.cumprod(1.0 - hd - hp)
    prev = np.concatenate([[1.0], surv[:-1]])
    marginal = prev * hd
    return np.cumsum(marginal), marginal


def age_bucket(age: np.ndarray) -> np.ndarray:
    return np.searchsorted(AGE_STARTS, age, side="right") - 1


def _design(cells: pd.DataFrame, fico_levels: list[str], ltv_levels: list[str]) -> np.ndarray:
    parts = [np.eye(len(AGE_STARTS))[cells["bucket"].to_numpy()]]
    for col, levels in (("fico_band", fico_levels), ("ltv_band", ltv_levels)):
        parts.append((cells[col].to_numpy()[:, None] == np.array(levels[1:])[None, :]) * 1.0)
    return np.hstack(parts)


def fit_hazard(table: pd.DataFrame) -> dict:
    """Multinomial logit for (no event, default, prepayment) on grouped person-months.

    Age buckets enter as dummies (no intercept); FICO and LTV bands as dummies against the first
    level. Returns a JSON-serializable dict.
    """
    cells = (
        table.assign(bucket=age_bucket(table["age"].to_numpy()))
        .groupby(["bucket", "fico_band", "ltv_band"], as_index=False)[
            ["at_risk", "defaults", "prepayments"]
        ].sum()
    )  # fmt: skip
    fico_levels = sorted(cells["fico_band"].unique())
    ltv_levels = sorted(cells["ltv_band"].unique())
    x = _design(cells, fico_levels, ltv_levels)
    none = cells["at_risk"] - cells["defaults"] - cells["prepayments"]
    weights = np.concatenate([none, cells["defaults"], cells["prepayments"]]).astype(float)
    y = np.repeat([CENSORED, DEFAULT, PREPAY], len(cells))
    xs = np.vstack([x, x, x])
    keep = weights > 0
    lr = LogisticRegression(C=1e6, max_iter=10_000, tol=1e-12, fit_intercept=False)
    lr.fit(xs[keep], y[keep], sample_weight=weights[keep] / weights.mean())
    return {
        "classes": lr.classes_.tolist(),
        "coef": lr.coef_.tolist(),
        "age_starts": AGE_STARTS,
        "fico_levels": fico_levels,
        "ltv_levels": ltv_levels,
    }


def predict_hazard(
    model: dict, age: np.ndarray, fico_band: str, ltv_band: str
) -> tuple[np.ndarray, np.ndarray]:
    """Monthly default and prepayment hazards at the given ages for one covariate cell."""
    cells = pd.DataFrame({"bucket": age_bucket(np.asarray(age)), "fico_band": fico_band,
                          "ltv_band": ltv_band})  # fmt: skip
    x = _design(cells, model["fico_levels"], model["ltv_levels"])
    eta = x @ np.asarray(model["coef"]).T
    prob = np.exp(eta - eta.max(axis=1, keepdims=True))
    prob /= prob.sum(axis=1, keepdims=True)
    cls = model["classes"]
    return prob[:, cls.index(DEFAULT)], prob[:, cls.index(PREPAY)]


def lifetime_pd(
    model: dict, age_now: int, fico_band: str, ltv_band: str, months: int, competing: bool = True
) -> np.ndarray:
    """Marginal default probability in each of the next ``months`` months for a loan that is
    active at age ``age_now``. With ``competing=False`` prepayment is ignored (censoring view).
    """
    ages = np.arange(age_now + 1, age_now + months + 1)
    hd, hp = predict_hazard(model, ages, fico_band, ltv_band)
    return cumulative_incidence(hd, hp if competing else np.zeros_like(hp))[1]


def load_model() -> dict:
    return json.loads((MODELS_DIR / "survival.json").read_text(encoding="utf-8"))


def _population_cif(model: dict, ex: pd.DataFrame, months: int, competing: bool) -> np.ndarray:
    """Model cumulative default from the first payment, averaged over the loans' cells."""
    weights = ex.groupby(["fico_band", "ltv_band"]).size()
    total = np.zeros(months)
    for (fico, ltv), n in weights.items():
        total += n * np.cumsum(lifetime_pd(model, 0, fico, ltv, months, competing))
    return total / weights.sum()


def oot_check(
    model: dict, events: pd.DataFrame, cohort: pd.DataFrame, years: int,
    after_col: str = "default_after_cut1",
) -> pd.DataFrame:  # fmt: skip
    """Observed and predicted cumulative default of a cohort of active loans, by year.

    ``after_col`` holds the first default after the cohort's cut-off: ``default_after_cut1`` when
    the cut-off is the event table's ``cut1``, or ``default_period`` for a cohort of loans that had
    never defaulted before its cut-off.

    ``cohort`` holds loan_id, snapshot, age_months, credit_score and ltv at the cut-off.
    """
    snap = pd.Timestamp(cohort["snapshot"].iloc[0])
    c = cohort[["loan_id", "age_months", "credit_score", "ltv"]].merge(
        events[["loan_id", after_col]], on="loan_id", how="left"
    )
    c["fico_band"] = band(c["credit_score"], FICO_EDGES)
    c["ltv_band"] = band(c["ltv"], LTV_EDGES)
    months = 12 * years
    after = _months(pd.to_datetime(c[after_col]), pd.Series(snap, index=c.index))
    observed = [float(((after >= 1) & (after <= 12 * y)).mean()) for y in range(1, years + 1)]
    pred = {True: np.zeros(months), False: np.zeros(months)}
    for (age, fico, ltv), n in c.groupby(["age_months", "fico_band", "ltv_band"]).size().items():
        for competing in (True, False):
            pred[competing] += n * np.cumsum(lifetime_pd(model, int(age), fico, ltv, months,
                                                         competing))  # fmt: skip
    rows = []
    for y in range(1, years + 1):
        rows.append({"anio": y, "creditos": len(c), "observada": observed[y - 1],
                     "modelo_riesgos_competitivos": pred[True][12 * y - 1] / len(c),
                     "modelo_prepago_como_censura": pred[False][12 * y - 1] / len(c)})  # fmt: skip
    return pd.DataFrame(rows)


def _style() -> None:
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
                         "font.size": 9.5, "lines.linewidth": 2,
                         "legend.frameon": False})  # fmt: skip


def _pct(ax: plt.Axes) -> None:
    ax.yaxis.set_major_formatter(lambda v, _: f"{100 * v:.0f} %")


def _figures(curves: pd.DataFrame, oot: pd.DataFrame) -> None:
    _style()
    fig, ax = plt.subplots(figsize=(7.5, 4))
    years = curves["age"] / 12
    for col, color, style, label in (
        ("km_incumplimiento", ORANGE, "-", "1 − Kaplan-Meier (prepago como censura)"),
        ("aj_incumplimiento", BLUE, "-", "Incidencia acumulada (Aalen-Johansen)"),
        ("modelo_incumplimiento", INK, "--", "Modelo de riesgo discreto, riesgos competitivos"),
    ):
        ax.plot(years, curves[col], color=color, linestyle=style, label=label)
    _pct(ax)
    ax.set_xlabel("Años desde el primer pago")
    ax.set_ylabel("Incumplimiento acumulado")
    ax.set_title("Incumplimiento acumulado por edad, datos hasta 2015", fontweight="bold")
    ax.legend(loc="upper left")
    fig.tight_layout()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "supervivencia_km_vs_competitivos.png", dpi=150, facecolor="white")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.5, 4))
    ax.plot(oot["anio"], oot["observada"], color=INK, marker="s", label="Observado")
    ax.plot(oot["anio"], oot["modelo_riesgos_competitivos"], color=BLUE, marker="o",
            label="Modelo, riesgos competitivos")  # fmt: skip
    ax.plot(oot["anio"], oot["modelo_prepago_como_censura"], color=ORANGE, marker="o",
            label="Modelo, prepago como censura")  # fmt: skip
    _pct(ax)
    ax.set_xticks(oot["anio"])
    ax.set_xlabel("Años después del corte de diciembre de 2015")
    ax.set_ylabel("Incumplimiento acumulado")
    ax.set_title("Cohorte activa en diciembre de 2015: observado frente a modelo",
                 fontweight="bold")  # fmt: skip
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "supervivencia_validacion_2015.png", dpi=150, facecolor="white")
    plt.close(fig)


def run() -> dict:
    tree = load_assumptions()
    cutoff = date.fromisoformat(value(tree, "pd_model.early_stopping_last_snapshot"))
    min_n = int(value(tree, "publication.min_cell_loans"))
    events = read_parquet(EVENTS_PATH)
    ex = exits(events, cutoff, value(tree, "definitions.prepayment_zero_balance_codes"))
    model = fit_hazard(life_table(ex, by=["fico_band", "ltv_band"]))
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    (MODELS_DIR / "survival.json").write_text(json.dumps(model), encoding="utf-8")

    t = life_table(ex)
    hd = t["defaults"].to_numpy() / t["at_risk"].to_numpy()
    hp = t["prepayments"].to_numpy() / t["at_risk"].to_numpy()
    aj_d, _ = cumulative_incidence(hd, hp)
    aj_p, _ = cumulative_incidence(hp, hd)
    curves = t.assign(
        km_incumplimiento=kaplan_meier_default(t),
        aj_incumplimiento=aj_d,
        aj_prepago=aj_p,
        modelo_incumplimiento=_population_cif(model, ex, len(t), competing=True),
    )
    curves = curves[curves["at_risk"] >= min_n].reset_index(drop=True)

    cohort = read_parquet(MODEL_DATASET_PATH)
    cohort = cohort[pd.to_datetime(cohort["snapshot"]) == pd.Timestamp(cutoff)]
    years = 5
    oot = oot_check(model, events, cohort, years)

    TAB_DIR.mkdir(parents=True, exist_ok=True)
    curves.to_csv(TAB_DIR / "supervivencia_curvas.csv", index=False)
    oot.to_csv(TAB_DIR / "supervivencia_validacion_2015.csv", index=False)
    summary = pd.DataFrame(
        [{"creditos": len(ex), "incumplimientos": int((ex.event == DEFAULT).sum()),
          "prepagos": int((ex.event == PREPAY).sum()),
          "censurados": int((ex.event == CENSORED).sum()), "edad_maxima_meses": int(ex.age.max()),
          "corte": cutoff.isoformat()}]
    )  # fmt: skip
    summary.to_csv(TAB_DIR / "supervivencia_muestra.csv", index=False)
    _figures(curves, oot)
    write_report(curves, oot, summary)
    return {"summary": summary, "oot": oot}


def _md(df: pd.DataFrame, digits: int = 4) -> str:
    def cell(v: object) -> str:
        return f"{v:.{digits}f}" if isinstance(v, float | np.floating) else str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    body = ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, "|" + "---|" * len(df.columns), *body])


def write_report(curves: pd.DataFrame, oot: pd.DataFrame, summary: pd.DataFrame) -> None:
    at = curves.set_index("age")
    marks = [a for a in (12, 36, 60, 120, 180) if a in at.index]
    points = at.loc[marks, ["at_risk", "km_incumplimiento", "aj_incumplimiento", "aj_prepago",
                            "modelo_incumplimiento"]].reset_index()  # fmt: skip
    last = oot.iloc[-1]
    text = f"""# Supervivencia: curva de incumplimiento de por vida

Generado por `python -m perdida_esperada.survival`. Solo usa datos observados hasta
{summary.corte.iloc[0][:7]}.

## Muestra

{_md(summary)}

## Prepago como censura o como riesgo competitivo

Una hipoteca termina por incumplimiento, por prepago o sigue viva. Kaplan-Meier con el prepago
como censura estima la probabilidad de incumplir *si nadie prepagara*: trata al que prepagó como si
siguiera expuesto. Pero un crédito prepagado ya no puede incumplir. La incidencia acumulada
(Aalen-Johansen) cuenta el prepago como una salida, y es la que corresponde a la pérdida esperada:
la PD marginal del mes t es la probabilidad de seguir vivo hasta t − 1 por cualquiera de las dos
salidas, por la probabilidad de incumplir en t.

El modelo es un logit multinomial de tiempo discreto (sin evento, incumplimiento, prepago) con
efecto por tramo de edad y bandas de FICO y LTV de originación.

{_md(points)}

Figura: `reports/figures/supervivencia_km_vs_competitivos.png`.

## Validación fuera de tiempo: cohorte activa en diciembre de 2015

{_md(oot)}

A {int(last.anio)} años, el incumplimiento observado es {last.observada:.4f}; el modelo con riesgos
competitivos da {last.modelo_riesgos_competitivos:.4f} y el modelo con prepago como censura
{last.modelo_prepago_como_censura:.4f}. El modelo no tiene variables macro: su nivel es el promedio
de 1999–2015, crisis incluida. El ajuste al ciclo es tarea del modelo satélite (fase 5).

Figura: `reports/figures/supervivencia_validacion_2015.png`.
"""
    (ROOT / "reports" / "supervivencia.md").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    out = run()
    print(out["summary"].to_string())
    print(out["oot"].to_string())
