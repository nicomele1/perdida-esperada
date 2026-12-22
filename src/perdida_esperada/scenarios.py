"""Satellite model: from the through-the-cycle PD of M0 to a point-in-time PD under a scenario.

logit(PD_pit) = logit(PD_M0) + alpha + b_u * unemployment change + b_h * house price growth,

where both macro variables are the changes over the 12-month PD window. The model is conditional
on the scenario: it is fitted with the changes that were realized in each window, and used with the
changes of each scenario. Fitted on the December cut-offs up to ``satellite.fit_last_snapshot``.

Usage: ``python -m perdida_esperada.scenarios``.
"""

from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit, logit

from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import MODEL_DATASET_PATH, read_parquet
from perdida_esperada.pd_model import MODELS_DIR, TAB_DIR, add_sato, load_m0, predict_m0

MACRO_DIR = ROOT / "data" / "processed" / "macro"
SCENARIOS = ["base", "adverse", "severe"]
EPS = 1e-6


def load_macro() -> tuple[pd.Series, pd.Series]:
    """Monthly unemployment rate (%) and US house price index, indexed by reference month."""
    u = pd.read_csv(MACRO_DIR / "unemployment.csv", parse_dates=["ref_month"])
    h = pd.read_csv(MACRO_DIR / "hpi_usa_monthly.csv", parse_dates=["ref_month"])
    u_s = u.set_index(u["ref_month"].dt.to_period("M"))["unemployment_rate"]
    h_s = h.set_index(h["ref_month"].dt.to_period("M"))["hpi_usa_sa"]
    return u_s, h_s


def window_macro(snapshots: pd.Series, months: int = 12) -> pd.DataFrame:
    """Realized unemployment change (points) and HPI growth over each snapshot's PD window."""
    u, h = load_macro()
    start = pd.to_datetime(snapshots).dt.to_period("M")
    end = start + months
    return pd.DataFrame(
        {
            "unemployment_change_pp": u.reindex(end).to_numpy() - u.reindex(start).to_numpy(),
            "hpi_growth": h.reindex(end).to_numpy() / h.reindex(start).to_numpy() - 1,
        },
        index=snapshots.index,
    )


def _nll(theta: np.ndarray, offset: np.ndarray, x: np.ndarray, y: np.ndarray) -> tuple:
    z = offset + theta[0] + x @ theta[1:]
    p = expit(z)
    nll = -np.sum(y * np.log(p + 1e-300) + (1 - y) * np.log(1 - p + 1e-300))
    r = p - y
    grad = np.concatenate([[r.sum()], x.T @ r])
    return nll, grad


def fit_satellite(pd_ttc: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Maximum likelihood of (alpha, b) with logit(PD_ttc) as offset. Returns [alpha, *b]."""
    offset = logit(np.clip(pd_ttc, EPS, 1 - EPS))
    theta0 = np.zeros(1 + x.shape[1])
    res = minimize(_nll, theta0, args=(offset, x, y.astype(float)), jac=True, method="BFGS")
    if not res.success:
        raise RuntimeError(f"satellite fit did not converge: {res.message}")
    return res.x


def shift(theta: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Logit shift alpha + b·x for rows of macro values."""
    return theta[0] + np.atleast_2d(x) @ theta[1:]


def apply_shift(pd_ttc: np.ndarray, delta: np.ndarray | float) -> np.ndarray:
    return expit(logit(np.clip(pd_ttc, EPS, 1 - EPS)) + delta)


def scenario_paths(tree: dict) -> pd.DataFrame:
    """Scenario table: weight and the two macro changes for years 1 to 3."""
    rows = []
    for s in SCENARIOS:
        u = value(tree, f"scenarios.{s}.unemployment_change_pp")
        h = value(tree, f"scenarios.{s}.hpi_growth")
        for year, (du, dh) in enumerate(zip(u, h, strict=True), start=1):
            rows.append({"scenario": s, "weight": value(tree, f"scenarios.{s}.weight"),
                         "year": year, "unemployment_change_pp": du, "hpi_growth": dh})  # fmt: skip
    out = pd.DataFrame(rows)
    weights = out.drop_duplicates("scenario")["weight"]
    if not np.isclose(weights.sum(), 1.0):
        raise ValueError("scenario weights must add up to 1")
    return out


def m0_scores(df: pd.DataFrame) -> np.ndarray:
    medians = pd.read_json(MODELS_DIR / "sato_medians.json", typ="series")
    medians.index = medians.index.astype(int)
    return predict_m0(load_m0(), add_sato(df, medians))


def save(model: dict) -> None:
    (MODELS_DIR / "satellite.json").write_text(json.dumps(model), encoding="utf-8")


def load() -> dict:
    return json.loads((MODELS_DIR / "satellite.json").read_text(encoding="utf-8"))


def run() -> dict:
    tree = load_assumptions()
    variables = value(tree, "satellite.variables")
    fit_last = pd.Timestamp(date.fromisoformat(value(tree, "satellite.fit_last_snapshot")))
    val_last = pd.Timestamp(date.fromisoformat(value(tree, "pd_model.validation_last_snapshot")))
    df = read_parquet(MODEL_DATASET_PATH)
    df = df[pd.to_datetime(df["snapshot"]) <= val_last].reset_index(drop=True)
    df["pd_ttc"] = m0_scores(df)
    snaps = pd.Series(sorted(pd.to_datetime(df["snapshot"]).unique()))
    macro = window_macro(snaps).assign(snapshot=snaps.to_numpy())
    df = df.merge(macro, on="snapshot", how="left")

    fit = df[pd.to_datetime(df["snapshot"]) <= fit_last]
    theta = fit_satellite(fit["pd_ttc"].to_numpy(), fit[variables].to_numpy(),
                          fit["default_12m"].to_numpy())  # fmt: skip
    delta_fit = shift(theta, macro.loc[macro.snapshot <= fit_last, variables].to_numpy())
    model = {"variables": variables, "theta": theta.tolist(),
             "long_run_shift": float(delta_fit.mean()),
             "long_run_hpi_growth": float(macro.loc[macro.snapshot <= fit_last,
                                                    "hpi_growth"].mean())}  # fmt: skip
    save(model)

    df["pd_pit"] = apply_shift(df["pd_ttc"].to_numpy(), shift(theta, df[variables].to_numpy()))
    by_cut = (
        df.groupby("snapshot")
        .agg(creditos=("loan_id", "size"), observada=("default_12m", "mean"),
             pd_ttc=("pd_ttc", "mean"), pd_pit=("pd_pit", "mean"))
        .reset_index()
        .merge(macro, on="snapshot")
    )  # fmt: skip
    by_cut["conjunto"] = np.where(by_cut.snapshot <= fit_last, "ajuste", "validacion")
    coef = pd.DataFrame({"parametro": ["alpha", *variables], "valor": theta})
    TAB_DIR.mkdir(parents=True, exist_ok=True)
    by_cut.to_csv(TAB_DIR / "satelite_por_corte.csv", index=False)
    coef.to_csv(TAB_DIR / "satelite_coeficientes.csv", index=False)
    scenario_paths(tree).to_csv(TAB_DIR / "escenarios.csv", index=False)
    return {"model": model, "by_cut": by_cut}


if __name__ == "__main__":
    out = run()
    print(out["model"])
    print(out["by_cut"].round(4).to_string(index=False))
