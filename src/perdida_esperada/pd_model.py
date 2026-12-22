"""12-month PD: M0 (WoE logistic regression) and M1 (gradient boosting), per docs/protocolo.md.

Usage: ``python -m perdida_esperada.pd_model``. Writes tables to reports/tables (pd12_*.csv),
figures to reports/figures and the fitted models to data/processed/models.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LogisticRegression

from perdida_esperada import db
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import MODEL_DATASET_PATH, read_parquet
from perdida_esperada.validation import (
    auc,
    bootstrap,
    brier,
    jeffreys_interval,
    ks,
    psi_from_values,
    reliability_table,
)

MODELS_DIR = ROOT / "data" / "processed" / "models"
TAB_DIR = ROOT / "reports" / "tables"
FIG_DIR = ROOT / "reports" / "figures"
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"
MISSING = "Faltante"

# Fixed bins (protocol, section 4). Numeric edges are right-open: [a, b).
NUMERIC_BINS: dict[str, list[float]] = {
    "credit_score": [300, 620, 660, 700, 740, 780, 851],
    "ltv": [0, 60.5, 70.5, 80.5, 90.5, 95.5, 1000],
    "dti": [0, 20.5, 30.5, 36.5, 43.5, 50.5, 100],
    "sato": [-np.inf, -0.5, -0.25, 0, 0.25, 0.5, np.inf],
    "age_months": [0, 13, 25, 49, 85, np.inf],
    "months_delinquent": [0, 1, 2, 3],
    "mtm_ltv": [-np.inf, 60, 80, 90, 100, 120, np.inf],
}
CATEGORICAL = ["loan_purpose", "property_type"]
FEATURES = [*NUMERIC_BINS, *CATEGORICAL]


@dataclass
class WoeModel:
    """M0: bins, WoE per bin and a logistic regression on the WoE columns."""

    woe: dict[str, dict[str, float]] = field(default_factory=dict)
    coef: dict[str, float] = field(default_factory=dict)
    intercept: float = 0.0

    def to_json(self) -> str:
        return json.dumps({"woe": self.woe, "coef": self.coef, "intercept": self.intercept})


def bin_labels(df: pd.DataFrame, var: str) -> pd.Series:
    """Bin label of every row for one feature; missing values get their own bin."""
    if var in NUMERIC_BINS:
        cut = pd.cut(df[var].astype(float), NUMERIC_BINS[var], right=False)
        out = cut.astype(str)
        return out.where(cut.notna(), MISSING)
    return df[var].fillna(MISSING).astype(str)


def woe_table(bins: pd.Series, y: pd.Series, smoothing: float = 0.5) -> pd.DataFrame:
    """Defaults, non-defaults and WoE = ln(share of defaults / share of non-defaults) per bin.

    Positive WoE means riskier than average. ``smoothing`` is added to every count so that a bin
    without defaults still has a finite WoE.
    """
    t = pd.DataFrame({"bin": bins.to_numpy(), "y": y.to_numpy().astype(int)})
    g = t.groupby("bin")["y"].agg(n="size", defaults="sum")
    g["non_defaults"] = g["n"] - g["defaults"]
    bad = (g["defaults"] + smoothing) / (g["defaults"].sum() + smoothing * len(g))
    good = (g["non_defaults"] + smoothing) / (g["non_defaults"].sum() + smoothing * len(g))
    g["woe"] = np.log(bad / good)
    return g.reset_index()


def canonical_bin(label: str) -> str:
    """Same text for the same interval, whatever the column dtype: pandas writes "[740, 780)" for
    integer columns and "[740.0, 780.0)" for float columns."""
    m = re.fullmatch(r"\[([^,]+), ([^)]+)\)", label)
    return f"[{float(m[1])}, {float(m[2])})" if m else label


def woe_matrix(df: pd.DataFrame, model: WoeModel) -> pd.DataFrame:
    """WoE value of each row; bins unseen in training get WoE 0 (average risk)."""
    cols = {}
    for var, table in model.woe.items():
        lookup = {canonical_bin(k): v for k, v in table.items()}
        labels = bin_labels(df, var).map(canonical_bin)
        cols[var] = labels.map(lookup).fillna(0.0).astype(float)
    return pd.DataFrame(cols, index=df.index)


def fit_m0(fit_bins: pd.DataFrame, fit_coef: pd.DataFrame) -> tuple[WoeModel, pd.DataFrame]:
    """WoE from ``fit_bins`` (training cut-offs); logistic coefficients from ``fit_coef``."""
    model = WoeModel()
    tables = []
    for var in FEATURES:
        t = woe_table(bin_labels(fit_bins, var), fit_bins["default_12m"])
        model.woe[var] = dict(zip(t["bin"], t["woe"], strict=True))
        tables.append(t.assign(variable=var))
    x = woe_matrix(fit_coef, model)
    lr = LogisticRegression(C=1e6, max_iter=2000)
    lr.fit(x.to_numpy(), fit_coef["default_12m"].to_numpy().astype(int))
    model.coef = dict(zip(x.columns, lr.coef_[0].tolist(), strict=True))
    model.intercept = float(lr.intercept_[0])
    return model, pd.concat(tables, ignore_index=True)


def predict_m0(model: WoeModel, df: pd.DataFrame) -> np.ndarray:
    """PD from M0: logistic function of the intercept plus coefficient times WoE."""
    x = woe_matrix(df, model)
    z = model.intercept + sum(model.coef[c] * x[c] for c in x.columns)
    return 1.0 / (1.0 + np.exp(-z.to_numpy()))


def m1_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Numeric features as they are (NaN = missing) and one-hot categorical features."""
    x = df[list(NUMERIC_BINS)].astype(float)
    for var, cats in {
        "loan_purpose": ["P", "C", "N"],
        "property_type": ["SF", "PU", "CO", "MH", "CP"],
    }.items():
        for c in cats:
            x[f"{var}_{c}"] = (df[var] == c).astype(float)
    return x


def fit_m1(train: pd.DataFrame, early: pd.DataFrame, tree: dict) -> xgb.Booster:
    """XGBoost with fixed hyperparameters; only the number of trees is chosen (early stopping)."""
    params = {
        "objective": "binary:logistic",
        "eval_metric": "logloss",
        "tree_method": "hist",
        "max_depth": value(tree, "pd_model.m1_max_depth"),
        "eta": value(tree, "pd_model.m1_learning_rate"),
        "min_child_weight": value(tree, "pd_model.m1_min_child_weight"),
        "subsample": value(tree, "pd_model.m1_subsample"),
        "seed": value(tree, "pd_model.seed"),
        "nthread": 4,
    }
    dtrain = xgb.DMatrix(m1_matrix(train), label=train["default_12m"].astype(int))
    dearly = xgb.DMatrix(m1_matrix(early), label=early["default_12m"].astype(int))
    return xgb.train(
        params,
        dtrain,
        num_boost_round=value(tree, "pd_model.m1_max_rounds"),
        evals=[(dearly, "early")],
        early_stopping_rounds=50,
        verbose_eval=False,
    )


def predict_m1(model: xgb.Booster, df: pd.DataFrame) -> np.ndarray:
    """PD from M1 using the trees up to the early-stopping iteration."""
    rng = (0, model.best_iteration + 1)
    return model.predict(xgb.DMatrix(m1_matrix(df)), iteration_range=rng)


def add_sato(df: pd.DataFrame, medians: pd.Series) -> pd.DataFrame:
    """Spread at origination: rate minus the median rate of the loan's origination year."""
    return df.assign(sato=df["orig_rate"].astype(float) - df["vintage"].map(medians).astype(float))


def permutation_importance(
    model: xgb.Booster, df: pd.DataFrame, seed: int, repeats: int = 3
) -> pd.DataFrame:
    """Mean drop in AUC when one feature (its one-hot group, for categoricals) is shuffled."""
    rng = np.random.default_rng(seed)
    y = df["default_12m"].to_numpy()
    base = auc(y, predict_m1(model, df))
    rows = []
    for var in FEATURES:
        drops = []
        for _ in range(repeats):
            shuffled = df.copy()
            shuffled[var] = rng.permutation(shuffled[var].to_numpy())
            drops.append(base - auc(y, predict_m1(model, shuffled)))
        rows.append({"variable": var, "auc_drop": float(np.mean(drops)),
                     "auc_drop_sd": float(np.std(drops))})  # fmt: skip
    return pd.DataFrame(rows).sort_values("auc_drop", ascending=False)


def grade_test(df: pd.DataFrame, pd_col: str, n_grades: int = 10) -> pd.DataFrame:
    """Jeffreys test by risk grade (deciles of predicted PD): is the mean PD inside the interval?"""
    t = df[[pd_col, "default_12m"]].copy()
    t["grade"] = pd.qcut(t[pd_col].rank(method="first"), n_grades, labels=False) + 1
    rows = []
    for g, sub in t.groupby("grade"):
        d, n = int(sub["default_12m"].sum()), len(sub)
        lo, hi = jeffreys_interval(d, n)
        mean_pd = float(sub[pd_col].mean())
        rows.append({"grade": int(g), "n": n, "defaults": d, "observed": d / n,
                     "mean_pd": mean_pd, "jeffreys_low": lo, "jeffreys_high": hi,
                     "pd_inside_interval": lo <= mean_pd <= hi})  # fmt: skip
    return pd.DataFrame(rows)


def _figures(val: pd.DataFrame, importance: pd.DataFrame) -> None:
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
                         "font.size": 9.5, "lines.linewidth": 2,
                         "legend.frameon": False})  # fmt: skip
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8))
    for col, color, name in (("pd_m0", BLUE, "M0"), ("pd_m1", ORANGE, "M1")):
        r = reliability_table(val["default_12m"], val[col])
        a1.plot(r["pd_media"], r["tasa"], marker="o", markersize=5, color=color, label=name)
        by = val.groupby("snapshot")[col].mean()
        a2.plot(pd.to_datetime(by.index).year, by.to_numpy(), marker="o", markersize=5,
                color=color, label=name)  # fmt: skip
    lim = max(a1.get_xlim()[1], a1.get_ylim()[1])
    a1.plot([0, lim], [0, lim], color=INK2, linewidth=1, linestyle="--", label="Ideal")
    a1.set_xlabel("PD predicha (media por decil)")
    a1.set_ylabel("Tasa observada")
    a1.set_title("Curva de confiabilidad, validación 2016–2020", fontweight="bold")
    obs = val.groupby("snapshot")["default_12m"].mean()
    a2.plot(pd.to_datetime(obs.index).year, obs.to_numpy(), marker="s", markersize=5,
            color=INK, label="Observada")  # fmt: skip
    a2.set_title("PD media y tasa observada por corte", fontweight="bold")
    a2.set_xticks(sorted(pd.to_datetime(obs.index).year))
    a2.set_xlabel("Corte de diciembre")
    for ax in (a1, a2):
        ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}"))
        ax.legend()
    a1.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{100 * v:.1f} %"))
    for ax in (a1, a2):
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{100 * v:.1f} %"))
    fig.tight_layout()
    fig.savefig(FIG_DIR / "pd12_calibracion.png", dpi=140, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    imp = importance.iloc[::-1]
    ax.barh(imp["variable"], imp["auc_drop"], color=BLUE, height=0.6)
    ax.set_xlabel("Caída de AUC al permutar la variable")
    ax.set_title("M1: importancia por permutación (validación)", fontweight="bold")
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "pd12_importancia_m1.png", dpi=140, bbox_inches="tight",
                facecolor="white")  # fmt: skip
    plt.close(fig)


def run() -> pd.DataFrame:
    """Fit M0 and M1, evaluate them out of time and write every output; return the metrics."""
    tree = load_assumptions()
    seed = value(tree, "pd_model.seed")
    df = read_parquet(MODEL_DATASET_PATH)
    con = db.connect(read_only=True)
    term = value(tree, "data.original_term_months")
    medians = con.execute(
        f"SELECT vintage, median(orig_rate) FROM origination WHERE orig_term = {term} GROUP BY 1"
    ).df().set_index("vintage").iloc[:, 0]  # fmt: skip
    con.close()
    df = add_sato(df, medians)
    snap = pd.to_datetime(df["snapshot"])
    train_end = pd.Timestamp(value(tree, "pd_model.train_last_snapshot"))
    early_end = pd.Timestamp(value(tree, "pd_model.early_stopping_last_snapshot"))
    val_start = pd.Timestamp(value(tree, "pd_model.validation_first_snapshot"))
    val_end = pd.Timestamp(value(tree, "pd_model.validation_last_snapshot"))
    train = df[snap <= train_end]
    early = df[(snap > train_end) & (snap <= early_end)]
    val = df[(snap >= val_start) & (snap <= val_end)].copy()

    m0, woe = fit_m0(train, pd.concat([train, early]))
    m1 = fit_m1(train, early, tree)
    val["pd_m0"] = predict_m0(m0, val)
    val["pd_m1"] = predict_m1(m1, val)

    metrics = bootstrap(
        val["default_12m"].to_numpy(),
        {"M0": val["pd_m0"].to_numpy(), "M1": val["pd_m1"].to_numpy()},
        {"auc": auc, "ks": ks, "brier": brier},
        n_samples=value(tree, "pd_model.bootstrap_samples"),
        seed=seed,
    )
    gini = metrics[metrics.metric == "auc"].copy()
    gini["metric"] = "gini"
    is_diff = gini["model"].str.contains("-")
    for c in ("value", "ci_low", "ci_high"):
        gini[c] = np.where(is_diff, 2 * gini[c], 2 * gini[c] - 1)
    metrics = pd.concat([metrics, gini], ignore_index=True)

    fit_all = pd.concat([train, early])
    fit_all = fit_all.assign(pd_m0=predict_m0(m0, fit_all))
    stability = [{"variable": "pd_m0", "psi": psi_from_values(fit_all["pd_m0"], val["pd_m0"])}]
    stability += [
        {"variable": v, "psi": psi_from_values(bin_labels(fit_all, v), bin_labels(val, v))}
        for v in FEATURES
    ]
    importance = permutation_importance(m1, val.sample(300_000, random_state=seed), seed)
    by_snapshot = val.groupby("snapshot").agg(
        n=("default_12m", "size"), observed=("default_12m", "mean"),
        pd_m0=("pd_m0", "mean"), pd_m1=("pd_m1", "mean"),
    )  # fmt: skip
    grades = pd.concat(
        [grade_test(val, "pd_m0").assign(model="M0"), grade_test(val, "pd_m1").assign(model="M1")]
    )

    TAB_DIR.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(TAB_DIR / "pd12_metricas.csv", index=False)
    woe.to_csv(TAB_DIR / "pd12_m0_woe.csv", index=False)
    pd.DataFrame({"variable": list(m0.coef), "coef": list(m0.coef.values())}).assign(
        intercept=m0.intercept
    ).to_csv(TAB_DIR / "pd12_m0_coeficientes.csv", index=False)
    pd.DataFrame(stability).to_csv(TAB_DIR / "pd12_psi.csv", index=False)
    importance.to_csv(TAB_DIR / "pd12_m1_importancia.csv", index=False)
    by_snapshot.to_csv(TAB_DIR / "pd12_por_corte.csv")
    grades.to_csv(TAB_DIR / "pd12_jeffreys_por_grado.csv", index=False)
    pd.DataFrame(
        [{"set": "train", "n": len(train), "defaults": int(train.default_12m.sum())},
         {"set": "early_stopping", "n": len(early), "defaults": int(early.default_12m.sum())},
         {"set": "validation", "n": len(val), "defaults": int(val.default_12m.sum())},
         {"set": "m1_trees", "n": m1.best_iteration + 1, "defaults": 0}]
    ).to_csv(TAB_DIR / "pd12_muestras.csv", index=False)  # fmt: skip
    _figures(val, importance)

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    (MODELS_DIR / "m0.json").write_text(m0.to_json(), encoding="utf-8")
    m1.save_model(str(MODELS_DIR / "m1.json"))
    medians.to_json(MODELS_DIR / "sato_medians.json")
    return metrics


def decide(metrics: pd.DataFrame, min_gini_gain: float) -> dict[str, object]:
    """Apply the decision rule of docs/protocolo.md, section 6, to the validation metrics."""
    m = metrics.set_index(["model", "metric"])
    gain = m.loc[("M1 - M0", "gini")]
    brier_diff = float(m.loc[("M1 - M0", "brier"), "value"])
    gini_ok = bool(gain["value"] >= min_gini_gain and gain["ci_low"] > 0)
    brier_ok = brier_diff <= 0
    return {
        "gini_gain": float(gain["value"]),
        "gini_gain_low": float(gain["ci_low"]),
        "gini_gain_high": float(gain["ci_high"]),
        "brier_diff": brier_diff,
        "brier_ci_has_zero": bool(
            m.loc[("M1 - M0", "brier"), "ci_low"] <= 0 <= m.loc[("M1 - M0", "brier"), "ci_high"]
        ),
        "gini_condition": gini_ok,
        "brier_condition": brier_ok,
        "chosen": "M1" if gini_ok and brier_ok else "M0",
    }


def write_report(tab_dir: Path = TAB_DIR, out: Path = ROOT / "reports" / "pd12.md") -> dict:
    """Render reports/pd12.md from the generated tables (no number is typed by hand)."""
    tree = load_assumptions()
    metrics = pd.read_csv(tab_dir / "pd12_metricas.csv")
    decision = decide(metrics, value(tree, "pd_model.min_gini_gain"))
    samples = pd.read_csv(tab_dir / "pd12_muestras.csv")
    psi = pd.read_csv(tab_dir / "pd12_psi.csv")
    by_cut = pd.read_csv(tab_dir / "pd12_por_corte.csv")
    grades = pd.read_csv(tab_dir / "pd12_jeffreys_por_grado.csv")

    def fmt(v: float, d: int = 4) -> str:
        return f"{v:.{d}f}"

    rows = ["| Modelo | Métrica | Valor | IC 95 % |", "|---|---|---|---|"]
    for r in metrics.sort_values(["metric", "model"]).itertuples():
        d = 6 if r.metric == "brier" else 4
        rows.append(f"| {r.model} | {r.metric} | {fmt(r.value, d)} | "
                    f"[{fmt(r.ci_low, d)}, {fmt(r.ci_high, d)}] |")  # fmt: skip
    psi_rows = ["| Variable | PSI |", "|---|---|"] + [
        f"| {r.variable} | {fmt(r.psi, 3)} |" for r in psi.itertuples()
    ]
    cut_rows = ["| Corte | Créditos | Observada | PD M0 | PD M1 |", "|---|---|---|---|---|"] + [
        f"| {r.snapshot[:4]} | {r.n} | {fmt(r.observed)} | {fmt(r.pd_m0)} | {fmt(r.pd_m1)} |"
        for r in by_cut.itertuples()
    ]
    inside = grades.groupby("model")["pd_inside_interval"].sum().to_dict()
    sample_rows = ["| Conjunto | Observaciones | Incumplimientos |", "|---|---|---|"] + [
        f"| {r.set} | {r.n} | {r.defaults} |" for r in samples.itertuples() if r.set != "m1_trees"
    ]
    trees = int(samples.loc[samples.set == "m1_trees", "n"].iloc[0])
    verdict = (
        "M1 cumple las dos condiciones y reemplaza a M0."
        if decision["chosen"] == "M1"
        else "Se queda **M0**: "
        + (
            "la mejora de Gini no alcanza el umbral o su intervalo incluye el cero. "
            if not decision["gini_condition"]
            else "la mejora de Gini sí cumple la primera condición, pero el Brier de M1 no es "
            "menor o igual al de M0. La regla se aplica tal como se escribió antes de entrenar. "
        )
        + (
            "El intervalo de la diferencia de Brier incluye el cero: esa diferencia "
            "no se distingue del ruido, y la regla no fijó una tolerancia."
            if decision["brier_ci_has_zero"]
            else ""
        )
    )
    yes = {True: "cumple", False: "no cumple"}
    gini_line = (
        f"- Mejora de Gini de M1: {fmt(decision['gini_gain'])} "
        f"(IC 95 % [{fmt(decision['gini_gain_low'])}, {fmt(decision['gini_gain_high'])}]); "
        f"umbral {value(tree, 'pd_model.min_gini_gain')}. "
        f"Condición 1: {yes[decision['gini_condition']]}."
    )
    brier_line = (
        f"- Diferencia de Brier (M1 − M0): {decision['brier_diff']:.2e}. "
        f"Condición 2: {yes[decision['brier_condition']]}."
    )
    calibration = (
        "Los dos modelos sobrestiman la PD en todos los cortes de validación. La prueba de "
        "Jeffreys por decil de PD deja la PD media dentro del intervalo en "
        f"{inside.get('M0', 0)} de 10 grados para M0 y {inside.get('M1', 0)} de 10 para M1. "
        "Ordenan bien el riesgo, pero su nivel es el promedio del ciclo de entrenamiento (que "
        "incluye la crisis de 2008) y la validación es un periodo benigno. Para NIIF 9 la PD "
        "debe ser del momento y prospectiva: el nivel se ajusta con el modelo satélite en la "
        "fase 5."
    )
    text = f"""# PD a 12 meses: M0 frente a M1

Generado por `python -m perdida_esperada.pd_model`. Protocolo: `docs/protocolo.md`.

## Muestras

{chr(10).join(sample_rows)}

M1 usa {trees} árboles (parada temprana con los cortes 2013–2015).

## Validación fuera de tiempo (cortes de diciembre 2016–2020)

{chr(10).join(rows)}

## Decisión (protocolo, sección 6)

{gini_line}
{brier_line}

{verdict}

## Calibración

{calibration}

{chr(10).join(cut_rows)}

Tabla por grado: `reports/tables/pd12_jeffreys_por_grado.csv`. Figura:
`reports/figures/pd12_calibracion.png`.

## Estabilidad (PSI entre 1999–2015 y 2016–2020)

{chr(10).join(psi_rows)}

Referencia usual: menos de 0,10 estable; de 0,10 a 0,25 cambio moderado que se vigila; más de 0,25
cambio importante.

## Interpretación de M1

Importancia por permutación en `reports/tables/pd12_m1_importancia.csv` y
`reports/figures/pd12_importancia_m1.png`. Coeficientes y WoE de M0:
`reports/tables/pd12_m0_coeficientes.csv` y `reports/tables/pd12_m0_woe.csv`.
"""
    out.write_text(text, encoding="utf-8")
    return decision


def load_m0(path: Path = MODELS_DIR / "m0.json") -> WoeModel:
    """Read a saved M0."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return WoeModel(woe=raw["woe"], coef=raw["coef"], intercept=raw["intercept"])


if __name__ == "__main__":
    print(run().round(4).to_string(index=False))
    print(write_report())
