"""Backtests: what the models would have said before 2008, and the single test on the reserved
period (docs/protocolo.md, section 7).

Usage:
    python -m perdida_esperada.backtest pre2008
    python -m perdida_esperada.backtest holdout   # runs once; refuses if it already ran

The reserved test writes data/processed/holdout_used.json after writing its tables. Once that
file exists the test does not run again, so its results cannot be tuned.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd
import xgboost as xgb

from perdida_esperada import scenarios
from perdida_esperada.config import ROOT, load_assumptions, value
from perdida_esperada.features import HOLDOUT_DATASET_PATH, MODEL_DATASET_PATH, read_parquet
from perdida_esperada.pd_model import (
    FEATURES,
    MODELS_DIR,
    TAB_DIR,
    add_sato,
    bin_labels,
    fit_m0,
    predict_m0,
    predict_m1,
)
from perdida_esperada.survival import (
    EVENTS_PATH,
    exits,
    fit_hazard,
    life_table,
    load_model,
    oot_check,
)
from perdida_esperada.validation import auc, brier, gini, jeffreys_interval, ks, psi_from_values

HOLDOUT_MARKER = ROOT / "data" / "processed" / "holdout_used.json"
PRE2008_LAST_SNAPSHOT = date(2006, 12, 1)  # its 12-month window ends in December 2007


def _medians() -> pd.Series:
    m = pd.read_json(MODELS_DIR / "sato_medians.json", typ="series")
    m.index = m.index.astype(int)
    return m


def _rate_row(name: str, df: pd.DataFrame, col: str) -> dict:
    d = int(df["default_12m"].sum())
    lo, hi = jeffreys_interval(d, len(df))
    return {"modelo": name, "creditos": len(df), "observada": d / len(df),
            "ic_observada_bajo": lo, "ic_observada_alto": hi, "pd_media": float(df[col].mean()),
            "pd_dentro_del_ic": bool(lo <= df[col].mean() <= hi)}  # fmt: skip


def pre2008() -> dict[str, pd.DataFrame]:
    """Refit M0, the satellite and the survival model with data known by the end of 2007."""
    tree = load_assumptions()
    df = add_sato(read_parquet(MODEL_DATASET_PATH), _medians())
    snap = pd.to_datetime(df["snapshot"])
    fit = df[snap <= pd.Timestamp(PRE2008_LAST_SNAPSHOT)]
    m0_pre, _ = fit_m0(fit, fit)
    rows = []
    sat_fit = fit.assign(pd_ttc=predict_m0(m0_pre, fit))
    snaps = pd.Series(sorted(pd.to_datetime(sat_fit["snapshot"]).unique()))
    macro = scenarios.window_macro(snaps).assign(snapshot=snaps.to_numpy())
    variables = value(tree, "satellite.variables")
    sat_fit = sat_fit.merge(macro, on="snapshot")
    theta = scenarios.fit_satellite(sat_fit["pd_ttc"].to_numpy(), sat_fit[variables].to_numpy(),
                                    sat_fit["default_12m"].to_numpy())  # fmt: skip
    champion = scenarios.m0_scores(df)
    for year in (2007, 2008):
        mask = snap == pd.Timestamp(date(year, 12, 1))
        t = df[mask].copy()
        t["pd_pre"] = predict_m0(m0_pre, t)
        x = scenarios.window_macro(pd.Series(pd.to_datetime(t["snapshot"]).iloc[:1]))
        delta = scenarios.shift(theta, x[variables].to_numpy())
        t["pd_pre_pit"] = scenarios.apply_shift(t["pd_pre"].to_numpy(), delta)
        t["pd_champion"] = champion[mask.to_numpy()]
        for name, col in (
            ("M0 ajustado hasta 2007", "pd_pre"),
            ("M0 hasta 2007 + satélite hasta 2007, macro realizada", "pd_pre_pit"),
            ("M0 campeón (vio la crisis: dentro de muestra)", "pd_champion"),
        ):
            r = _rate_row(name, t, col)
            r.update({"corte": f"{year}-12", "auc": auc(t["default_12m"], t[col])})
            rows.append(r)
    pd12 = pd.DataFrame(rows)
    sat = pd.DataFrame({"parametro": ["alpha", *variables], "valor_hasta_2007": theta})

    events = read_parquet(EVENTS_PATH)
    cut = date(2007, 12, 1)
    ex = exits(events, cut, value(tree, "definitions.prepayment_zero_balance_codes"))
    surv_pre = fit_hazard(life_table(ex, by=["fico_band", "ltv_band"]))
    cohort = df[snap == pd.Timestamp(cut)]
    first_default = pd.to_datetime(events["default_period"])
    never = events.loc[first_default.isna() | (first_default > pd.Timestamp(cut)), "loan_id"]
    cohort = cohort[cohort["loan_id"].isin(never)]
    surv = oot_check(surv_pre, events, cohort, 5, after_col="default_period")
    surv_champion = oot_check(load_model(), events, cohort, 5, after_col="default_period")
    surv["modelo_campeon_riesgos_competitivos"] = surv_champion["modelo_riesgos_competitivos"]
    out = {"pre2008_pd12": pd12, "pre2008_satelite": sat, "pre2008_supervivencia": surv}
    for name, t in out.items():
        t.to_csv(TAB_DIR / f"{name}.csv", index=False)
    return out


def holdout() -> dict[str, pd.DataFrame]:
    """The single test on the reserved period. Reports whatever comes out."""
    if HOLDOUT_MARKER.exists():
        raise SystemExit(f"El periodo reservado ya se usó: {HOLDOUT_MARKER.read_text()}")
    tree = load_assumptions()
    medians = _medians()
    hold = add_sato(read_parquet(HOLDOUT_DATASET_PATH), medians)
    dev = add_sato(read_parquet(MODEL_DATASET_PATH), medians)
    dev = dev[pd.to_datetime(dev["snapshot"]) <= pd.Timestamp(value(tree,
              "satellite.fit_last_snapshot"))]  # fmt: skip
    hold["pd_m0"] = scenarios.m0_scores(hold)
    hold["pd_m1"] = predict_m1(_load_m1(), hold)
    sat = scenarios.load()
    theta = np.asarray(sat["theta"])
    snaps = pd.Series(sorted(pd.to_datetime(hold["snapshot"]).unique()))
    macro = scenarios.window_macro(snaps).assign(snapshot=snaps.to_numpy())
    hold = hold.merge(macro, on="snapshot")
    hold["pd_pit_realizada"] = scenarios.apply_shift(
        hold["pd_m0"].to_numpy(), scenarios.shift(theta, hold[sat["variables"]].to_numpy())
    )
    base = scenarios.scenario_paths(tree).query("scenario == 'base' and year == 1")
    hold["pd_pit_base"] = scenarios.apply_shift(
        hold["pd_m0"].to_numpy(), scenarios.shift(theta, base[sat["variables"]].to_numpy())[0]
    )

    disc, cal = [], []
    for s, g in hold.groupby("snapshot"):
        y = g["default_12m"].to_numpy()
        for name, col in (("M0", "pd_m0"), ("M1", "pd_m1")):
            disc.append({"corte": str(s)[:7], "modelo": name, "creditos": len(g),
                         "incumplimientos": int(y.sum()), "auc": auc(y, g[col]),
                         "gini": gini(y, g[col]), "ks": ks(y, g[col]),
                         "brier": brier(y, g[col])})  # fmt: skip
        for name, col in (
            ("M0 (del ciclo)", "pd_m0"),
            ("M0 + satélite, macro realizada", "pd_pit_realizada"),
            ("M0 + satélite, escenario base (ex ante)", "pd_pit_base"),
        ):
            r = _rate_row(name, g, col)
            r["corte"] = str(s)[:7]
            cal.append(r)
    disc, cal = pd.DataFrame(disc), pd.DataFrame(cal)
    dev = dev.assign(pd_m0=scenarios.m0_scores(dev))
    # same bins as the phase 3 stability table (pd12_psi.csv): deciles for the PD, model bins
    # for the features
    psi = pd.DataFrame(
        [{"variable": "pd_m0", "psi": psi_from_values(dev["pd_m0"], hold["pd_m0"])}]
        + [{"variable": v, "psi": psi_from_values(bin_labels(dev, v), bin_labels(hold, v))}
           for v in FEATURES]
    )  # fmt: skip
    out = {"holdout_discriminacion": disc, "holdout_calibracion": cal, "holdout_psi": psi,
           "holdout_macro": macro}  # fmt: skip
    for name, t in out.items():
        t.to_csv(TAB_DIR / f"{name}.csv", index=False)
    HOLDOUT_MARKER.write_text(json.dumps({"ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
                                          "snapshots": [str(s)[:10] for s in snaps]}),
                              encoding="utf-8")  # fmt: skip
    return out


def _load_m1() -> xgb.Booster:
    booster = xgb.Booster()
    booster.load_model(MODELS_DIR / "m1.json")
    return booster


if __name__ == "__main__":
    task = sys.argv[1] if len(sys.argv) > 1 else ""
    if task not in {"pre2008", "holdout"}:
        raise SystemExit("uso: python -m perdida_esperada.backtest pre2008|holdout")
    for name, t in (pre2008() if task == "pre2008" else holdout()).items():
        print(name)
        print(t.to_string(index=False))
