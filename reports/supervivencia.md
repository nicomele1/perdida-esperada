# Supervivencia: curva de incumplimiento de por vida

Generado por `python -m perdida_esperada.survival`. Solo usa datos observados hasta
2015-12.

## Muestra

| creditos | incumplimientos | prepagos | censurados | edad_maxima_meses | corte |
|---|---|---|---|---|---|
| 579508 | 33866 | 371065 | 174577 | 202 | 2015-12-01 |

## Prepago como censura o como riesgo competitivo

Una hipoteca termina por incumplimiento, por prepago o sigue viva. Kaplan-Meier con el prepago
como censura estima la probabilidad de incumplir *si nadie prepagara*: trata al que prepagó como si
siguiera expuesto. Pero un crédito prepagado ya no puede incumplir. La incidencia acumulada
(Aalen-Johansen) cuenta el prepago como una salida, y es la que corresponde a la pérdida esperada:
la PD marginal del mes t es la probabilidad de seguir vivo hasta t − 1 por cualquiera de las dos
salidas, por la probabilidad de incumplir en t.

El modelo es un logit multinomial de tiempo discreto (sin evento, incumplimiento, prepago) con
efecto por tramo de edad y bandas de FICO y LTV de originación.

| age | at_risk | km_incumplimiento | aj_incumplimiento | aj_prepago | modelo_incumplimiento |
|---|---|---|---|---|---|
| 12 | 490320 | 0.0056 | 0.0053 | 0.1093 | 0.0052 |
| 36 | 261309 | 0.0416 | 0.0310 | 0.4160 | 0.0308 |
| 60 | 130788 | 0.0918 | 0.0545 | 0.6076 | 0.0536 |
| 120 | 18707 | 0.2008 | 0.0791 | 0.8327 | 0.0754 |
| 180 | 1043 | 0.2695 | 0.0842 | 0.8817 | 0.0797 |

Figura: `reports/figures/supervivencia_km_vs_competitivos.png`.

## Validación fuera de tiempo: cohorte activa en diciembre de 2015

| anio | creditos | observada | modelo_riesgos_competitivos | modelo_prepago_como_censura |
|---|---|---|---|---|
| 1 | 179816 | 0.0107 | 0.0162 | 0.0178 |
| 2 | 179816 | 0.0188 | 0.0304 | 0.0366 |
| 3 | 179816 | 0.0249 | 0.0418 | 0.0552 |
| 4 | 179816 | 0.0289 | 0.0507 | 0.0729 |
| 5 | 179816 | 0.0317 | 0.0574 | 0.0890 |

A 5 años, el incumplimiento observado es 0.0317; el modelo con riesgos
competitivos da 0.0574 y el modelo con prepago como censura
0.0890. El modelo no tiene variables macro: su nivel es el promedio
de 1999–2015, crisis incluida. El ajuste al ciclo es tarea del modelo satélite (fase 5).

Figura: `reports/figures/supervivencia_validacion_2015.png`.
