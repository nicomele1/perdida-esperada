"""Write docs/validacion.md, the independent validation report, from the generated tables.

Usage: ``python -m perdida_esperada.report_validation``. Every number comes from a file in
reports/tables; the text only interprets them. Run after ``make validate``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from perdida_esperada.backtest import HOLDOUT_MARKER
from perdida_esperada.config import ROOT, load_assumptions, value

TAB = ROOT / "reports" / "tables"
OUT = ROOT / "docs" / "validacion.md"
PSI_WATCH, PSI_ACT = 0.10, 0.25  # usual industry reference (see reports/pd12.md)


def t(name: str) -> pd.DataFrame:
    return pd.read_csv(TAB / f"{name}.csv")


def md(df: pd.DataFrame, digits: int = 4) -> str:
    def cell(v: object) -> str:
        if isinstance(v, bool | np.bool_):
            return "sí" if v else "no"
        if isinstance(v, float | np.floating):
            if np.isnan(v):
                return ""
            return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.{digits}f}"
        return str(v)

    head = "| " + " | ".join(map(str, df.columns)) + " |"
    body = ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False)]
    return "\n".join([head, "|" + "---|" * len(df.columns), *body])


def pct(x: float, d: int = 2) -> str:
    return f"{100 * x:.{d}f} %"


def build() -> str:
    tree = load_assumptions()
    met = t("pd12_metricas").set_index(["model", "metric"])
    g0, g1 = met.loc[("M0", "gini")], met.loc[("M1", "gini")]
    gain = met.loc[("M1 - M0", "gini")]
    by_cut = t("pd12_por_corte")
    psi_val, psi_hold = t("pd12_psi"), t("holdout_psi")
    disc, cal = t("holdout_discriminacion"), t("holdout_calibracion")
    sat, sat_coef = t("satelite_por_corte"), t("satelite_coeficientes")
    surv, surv_n = t("supervivencia_validacion_2015"), t("supervivencia_muestra")
    curves = t("supervivencia_curvas").set_index("age")
    lgd_val, lgd_res, lgd_disc = t("lgd_validacion"), t("lgd_resolucion"), t("lgd_descuento")
    ead_chk = t("ead_saldo_al_incumplimiento")
    pre_pd, pre_sat, pre_surv = t("pre2008_pd12"), t("pre2008_satelite"), t("pre2008_supervivencia")
    stage, stress, sens = t("ecl_por_etapa"), t("ecl_estres"), t("ecl_sensibilidad_sicr")
    marker = json.loads(HOLDOUT_MARKER.read_text()) if HOLDOUT_MARKER.exists() else None

    m0_hold = disc[disc.modelo == "M0"]
    m1_hold = disc[disc.modelo == "M1"]
    m1_wins = int((m1_hold.gini.to_numpy() > m0_hold.gini.to_numpy()).sum())
    ttc = cal[cal.modelo.str.startswith("M0 (del")]
    ratio_val = (by_cut.pd_m0 / by_cut.observed).to_numpy()
    ratio_hold = (ttc.pd_media / ttc.observada).to_numpy()
    sat_val = sat[sat.conjunto == "validacion"]
    n_fit = int((sat.conjunto == "ajuste").sum())
    pre_win = sat[pd.to_datetime(sat.snapshot) <= pd.Timestamp("2006-12-01")]
    hold_psi = psi_hold.set_index("variable")["psi"]
    big_psi = psi_hold[psi_hold.psi > PSI_ACT].sort_values("psi", ascending=False)
    coef = dict(zip(sat_coef.parametro, sat_coef.valor, strict=True))
    pre_coef = dict(zip(pre_sat.parametro, pre_sat.valor_hasta_2007, strict=True))
    pre08 = pre_pd[(pre_pd.corte == "2008-12") & pre_pd.modelo.str.startswith("M0 ajustado")].iloc[
        0
    ]
    s5, p5 = surv.iloc[-1], pre_surv.iloc[-1]
    lgd_band, lgd_const = lgd_val.iloc[0], lgd_val.iloc[1]
    total = stage[stage.stage == "total"].iloc[0]
    st = stress.set_index("escenario")
    ead_all = ead_chk[ead_chk.anio_incumplimiento == "todos"].iloc[0]
    km120, aj120 = curves.loc[120, "km_incumplimiento"], curves.loc[120, "aj_incumplimiento"]
    items = [
        ("Alta", "La PD del ciclo sobrestima en todos los cortes fuera de tiempo y reservados.",
         "Usar siempre la PD con satélite; recalibrar el intercepto con datos recientes y vigilar "
         "la razón PD/observada cada trimestre."),
        ("Alta", "Con datos hasta 2007 el modelo no habría anticipado la crisis (sección 6).",
         "Tratar los escenarios severos como parte central, no como adorno; documentar el sesgo "
         "de muestra."),
        ("Media", f"PSI alto en el periodo reservado ({', '.join(big_psi.variable)}).",
         "Revisar bins y WoE con datos recientes; definir umbrales de alerta."),
        ("Media", "El satélite no distingue la forbearance de 2020 y se ajusta con solo "
         f"{n_fit} cortes anuales.", "Añadir una variable de política o excluir ventanas con "
         "moratorias."),
        ("Media", "El prepago se modela estable en el tiempo.",
         "Llevar el desempleo y el HPI también al riesgo de prepago."),
        ("Media", "LGD sesgada por incumplimientos sin resolver; sin costo de modificaciones.",
         "Estimar la pérdida de los no resueltos (por ejemplo, con la tasa de liquidación por "
         "antigüedad)."),
        ("Baja", "Escenarios y pesos ilustrativos, no oficiales.",
         "Reemplazarlos por escenarios del área económica antes de cualquier uso real."),
        ("Baja", "Validación hecha por el mismo equipo que desarrolló.",
         "Revisión por una persona distinta."),
    ]  # fmt: skip
    findings = "\n".join(
        f"| {i} | {sev} | {what} | {action} |" for i, (sev, what, action) in enumerate(items, 1)
    )
    holdout_line = (
        f"La prueba final sobre el periodo reservado corrió el {marker['ran_at'][:10]} con los "
        f"cortes {', '.join(s[:7] for s in marker['snapshots'])}. Un primer intento falló en el "
        "cálculo del PSI antes de escribir o mostrar ningún resultado; se corrigió ese cálculo "
        "(sin tocar modelos) y se corrió de nuevo. No hubo ajustes después de ver resultados."
        if marker
        else "**La prueba final sobre el periodo reservado no ha corrido.**"
    )

    return (
        f"""# Informe de validación independiente

Generado por `python -m perdida_esperada.report_validation` a partir de `reports/tables`. Ningún
número de este informe está escrito a mano. Alcance: PD a 12 meses (M0 y M1), modelo satélite,
curva de PD de por vida, LGD, EAD, etapas y pérdida esperada NIIF 9 al
{
            value(tree, "portfolio.reporting_date")
        }. El validador revisa el trabajo del desarrollador (el mismo
proyecto); la independencia aquí es de método, no de persona, y eso es una limitación.

## 1. Conclusión

- **Discriminación: adecuada.** El Gini de M0 es {g0.value:.3f} (IC 95 %
  [{g0.ci_low:.3f}, {g0.ci_high:.3f}]) fuera de tiempo (2016–2020), y entre
  {m0_hold.gini.min():.3f} y {m0_hold.gini.max():.3f} en el periodo reservado.
- **Calibración: deficiente en nivel.** La PD del ciclo de M0 sobrestima en todos los cortes. La
  razón PD media / tasa observada va de {ratio_val.min():.2f} a {ratio_val.max():.2f} en 2016–2020 y
  de {ratio_hold.min():.2f} a {ratio_hold.max():.2f} en el periodo reservado. El modelo satélite
  corrige parte. En ningún corte la PD media queda dentro del intervalo de la tasa observada.
- **Estabilidad: hay que vigilar.** En el periodo reservado {
            len(big_psi)
        } variables tienen PSI mayor
  a {PSI_ACT}: {", ".join(f"{r.variable} ({r.psi:.2f})" for r in big_psi.itertuples())}.
- **Riesgo de modelo de ciclo: alto.** Con datos hasta 2007 el modelo habría estimado una PD de
  {pct(pre08.pd_media)} para 2008 frente a {pct(pre08.observada)} observada.
- **Decisión de campeón:** se mantiene M0, por la regla fijada antes de entrenar (protocolo,
  sección 6). En el periodo reservado M1 tiene mayor Gini en {m1_wins} de {len(m1_hold)} cortes.

{holdout_line}

## 2. PD a 12 meses

### Discriminación fuera de tiempo (2016–2020)

| Modelo | Gini | IC 95 % |
|---|---|---|
| M0 | {g0.value:.4f} | [{g0.ci_low:.4f}, {g0.ci_high:.4f}] |
| M1 | {g1.value:.4f} | [{g1.ci_low:.4f}, {g1.ci_high:.4f}] |
| M1 − M0 | {gain.value:.4f} | [{gain.ci_low:.4f}, {gain.ci_high:.4f}] |

M1 discrimina mejor, pero su Brier no es menor que el de M0, así que por la regla pre-registrada se
queda M0 (`reports/pd12.md`).

### Periodo reservado

{md(disc)}

### Calibración

Fuera de tiempo, por corte:

{md(by_cut)}

Modelo satélite: logit(PD) = logit(PD de M0) + {coef["alpha"]:.4f}
+ {coef["unemployment_change_pp"]:.4f} · cambio del desempleo (puntos)
+ ({coef["hpi_growth"]:.4f}) · crecimiento del HPI. Los signos son los esperados. En la
validación (con la macro realizada):

{
            md(
                sat_val[
                    [
                        "snapshot",
                        "creditos",
                        "observada",
                        "pd_ttc",
                        "pd_pit",
                        "unemployment_change_pp",
                        "hpi_growth",
                    ]
                ]
            )
        }

La ventana del corte 2019-12 es 2020: el desempleo subió, pero la mora en forbearance no cuenta como
incumplimiento, y el satélite no sabe de esa política. En ese corte el satélite empeora el nivel.

Periodo reservado (la fila "ex ante" usa el escenario base, no la macro realizada):

{md(cal)}

## 3. Estabilidad (PSI)

Referencia usual: menos de {PSI_WATCH} estable; de {PSI_WATCH} a {PSI_ACT} se vigila; más de
{PSI_ACT} cambio importante.

| Variable | 1999–2015 frente a 2016–2020 | 1999–2015 frente al periodo reservado |
|---|---|---|
"""
        + "\n".join(
            f"| {r.variable} | {r.psi:.3f} | {hold_psi[r.variable]:.3f} |"
            for r in psi_val.itertuples()
        )
        + f"""

El LTV actualizado cambió por la subida de precios de vivienda de 2020–2024: la cartera tiene LTV
más bajos que los del desarrollo. No es un error de datos, pero el modelo trabaja en una zona de
LTV distinta de donde se estimó la mayoría de los incumplimientos.

## 4. PD de por vida

{md(surv_n)}

A 10 años desde el primer pago, 1 − Kaplan-Meier (prepago como censura) da {pct(km120)} y la
incidencia acumulada {pct(aj120)}. La pérdida esperada usa la incidencia acumulada: un crédito
prepagado ya no incumple.

Cohorte activa en diciembre de 2015, fuera de tiempo:

{md(surv)}

A {int(s5.anio)} años el modelo con riesgos competitivos da {pct(s5.modelo_riesgos_competitivos)}
frente a {pct(s5.observada)} observado. Sobrestima por la misma razón que la PD a 12 meses.

## 5. LGD y EAD

{md(lgd_res)}

{md(lgd_disc)}

{md(lgd_val)}

El modelo por bandas de LTV tiene error absoluto medio {lgd_band.error_absoluto_medio:.4f} frente a
{lgd_const.error_absoluto_medio:.4f} de la constante; los dos sobrestiman en validación
({lgd_band.lgd_media_predicha:.4f} frente a {lgd_band.lgd_media_observada:.4f} observada). Los
incumplimientos sin resolver quedan fuera: si las resoluciones largas pierden más, la LGD está
sesgada hacia abajo.

EAD: el saldo real al incumplimiento sobre el calendario de tres meses antes tiene mediana
{ead_all.razon_vs_calendario_3_meses:.4f} en {int(ead_all.creditos):,} incumplimientos. La EAD sin
CCF es adecuada para hipotecas totalmente desembolsadas.

## 6. Qué habría estimado el modelo antes de 2008

Se reajustaron M0, el satélite y la curva de por vida solo con datos conocidos a fines de 2007.

{md(pre_pd[["corte", "modelo", "creditos", "observada", "pd_media", "auc"]])}

El orden de riesgo se sostiene (AUC alto), pero el nivel no: la crisis estaba fuera de los datos.
El satélite ajustado hasta 2007 tiene coeficiente de HPI {pre_coef["hpi_growth"]:.3f}, con signo
contrario al del satélite final ({coef["hpi_growth"]:.3f}). En las {len(pre_win)} ventanas de ajuste
anteriores a 2008, el HPI cayó en {int((pre_win.hpi_growth < 0).sum())} (mínimo
{pct(pre_win.hpi_growth.min(), 1)}): el modelo casi no tenía caídas de precios de las que aprender.

{md(pre_surv)}

A 5 años la curva ajustada hasta 2007 da {pct(p5.modelo_riesgos_competitivos)} frente a
{pct(p5.observada)} observado. El modelo con prepago como censura queda más cerca
({pct(p5.modelo_prepago_como_censura)}), pero no por ser mejor: en la crisis el prepago se desplomó
(probablemente porque los deudores con LTV alto no podían refinanciar; no se verificó). La tasa de
prepago también depende del ciclo, y este modelo la trata como estable.

## 7. Pérdida esperada, escenarios y estrés

{md(stage)}

{md(stress)}

La pérdida esperada ponderada es {pct(total.cobertura_ponderada, 3)} del saldo. En el escenario
severo, con la asignación de etapas actual, sube a {pct(st.loc["severe", "cobertura_etapas"], 3)}
del saldo. Si todos los créditos pasaran a pérdida de por vida (cota superior), sería
{pct(st.loc["severe", "pe_toda_la_vida_todos"] / total.saldo, 3)} en el escenario severo.

Sensibilidad al umbral relativo de SICR:

{md(sens)}

La etapa 2 casi no depende del umbral relativo: hoy la mueven la mora de 30 días y los planes de
asistencia. Con precios de vivienda al alza, la PD actual casi nunca duplica la esperada al
originar. En una caída de precios es probable que el criterio relativo pese mucho más (no se
probó).

## 8. Hallazgos

| # | Severidad | Hallazgo | Acción |
|---|---|---|---|
{findings}

## 9. Qué se verificó y qué se supone

Verificado con código y pruebas: definición de incumplimiento, ausencia de información futura
en las variables, cálculos de Gini, KS, PSI, PD acumulada y pérdida esperada contra casos hechos a
mano, reproducibilidad con semilla fija, la tasa observada a 12 meses por dos caminos distintos,
la identidad de la pérdida en los datos y el uso único del periodo reservado.

Supuesto: tasa del crédito como tasa efectiva, recuperaciones al cierre de la resolución, escenarios
y pesos, umbrales de SICR, reversión al largo plazo desde el año
{value(tree, "satellite.reversion_year")}, y que la muestra de Freddie Mac representa la cartera de
un banco (no lo hace: es crédito conforme, con seguro hipotecario, y de EE. UU.).
"""
    )


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8")
    print(f"escrito {OUT}")
