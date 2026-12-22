# Informe de validación independiente

Generado por `python -m perdida_esperada.report_validation` a partir de `reports/tables`. Ningún
número de este informe está escrito a mano. Alcance: PD a 12 meses (M0 y M1), modelo satélite,
curva de PD de por vida, LGD, EAD, etapas y pérdida esperada NIIF 9 al
2025-06-30. El validador revisa el trabajo del desarrollador (el mismo
proyecto); la independencia aquí es de método, no de persona, y eso es una limitación.

## 1. Conclusión

- **Discriminación: adecuada.** El Gini de M0 es 0.724 (IC 95 %
  [0.714, 0.734]) fuera de tiempo (2016–2020), y entre
  0.701 y 0.727 en el periodo reservado.
- **Calibración: deficiente en nivel.** La PD del ciclo de M0 sobrestima en todos los cortes. La
  razón PD media / tasa observada va de 1.46 a 3.41 en 2016–2020 y
  de 1.11 a 1.48 en el periodo reservado. El modelo satélite
  corrige parte. En ningún corte la PD media queda dentro del intervalo de la tasa observada.
- **Estabilidad: hay que vigilar.** En el periodo reservado 3 variables tienen PSI mayor
  a 0.25: mtm_ltv (0.69), dti (0.32), pd_m0 (0.25).
- **Riesgo de modelo de ciclo: alto.** Con datos hasta 2007 el modelo habría estimado una PD de
  1.52 % para 2008 frente a 4.29 % observada.
- **Decisión de campeón:** se mantiene M0, por la regla fijada antes de entrenar (protocolo,
  sección 6). En el periodo reservado M1 tiene mayor Gini en 2 de 4 cortes.

La prueba final sobre el periodo reservado corrió el 2026-12-22 con los cortes 2022-12, 2023-12, 2024-12, 2025-06. Un primer intento falló en el cálculo del PSI antes de escribir o mostrar ningún resultado; se corrigió ese cálculo (sin tocar modelos) y se corrió de nuevo. No hubo ajustes después de ver resultados.

## 2. PD a 12 meses

### Discriminación fuera de tiempo (2016–2020)

| Modelo | Gini | IC 95 % |
|---|---|---|
| M0 | 0.7244 | [0.7140, 0.7343] |
| M1 | 0.7564 | [0.7469, 0.7644] |
| M1 − M0 | 0.0320 | [0.0274, 0.0365] |

M1 discrimina mejor, pero su Brier no es menor que el de M0, así que por la regla pre-registrada se
queda M0 (`reports/pd12.md`).

### Periodo reservado

| corte | modelo | creditos | incumplimientos | auc | gini | ks | brier |
|---|---|---|---|---|---|---|---|
| 2022-12 | M0 | 194931 | 1257 | 0.8503 | 0.7006 | 0.5280 | 0.0056 |
| 2022-12 | M1 | 194931 | 1257 | 0.8472 | 0.6944 | 0.5358 | 0.0056 |
| 2023-12 | M0 | 229544 | 1941 | 0.8581 | 0.7163 | 0.5404 | 0.0071 |
| 2023-12 | M1 | 229544 | 1941 | 0.8589 | 0.7177 | 0.5364 | 0.0071 |
| 2024-12 | M0 | 258889 | 2382 | 0.8608 | 0.7215 | 0.5520 | 0.0076 |
| 2024-12 | M1 | 258889 | 2382 | 0.8599 | 0.7199 | 0.5524 | 0.0076 |
| 2025-06 | M0 | 271083 | 2680 | 0.8636 | 0.7272 | 0.5611 | 0.0081 |
| 2025-06 | M1 | 271083 | 2680 | 0.8678 | 0.7355 | 0.5712 | 0.0080 |

### Calibración

Fuera de tiempo, por corte:

| snapshot | n | observed | pd_m0 | pd_m1 |
|---|---|---|---|---|
| 2016-12-01 | 187353 | 0.0101 | 0.0148 | 0.0141 |
| 2017-12-01 | 202704 | 0.0083 | 0.0142 | 0.0137 |
| 2018-12-01 | 224155 | 0.0074 | 0.0125 | 0.0120 |
| 2019-12-01 | 234125 | 0.0059 | 0.0120 | 0.0118 |
| 2020-12-01 | 191327 | 0.0036 | 0.0122 | 0.0127 |

Modelo satélite: logit(PD) = logit(PD de M0) + 0.0387
+ 0.1494 · cambio del desempleo (puntos)
+ (-3.4008) · crecimiento del HPI. Los signos son los esperados. En la
validación (con la macro realizada):

| snapshot | creditos | observada | pd_ttc | pd_pit | unemployment_change_pp | hpi_growth |
|---|---|---|---|---|---|---|
| 2016-12-01 | 187353 | 0.0101 | 0.0148 | 0.0120 | -0.6000 | 0.0618 |
| 2017-12-01 | 202704 | 0.0083 | 0.0142 | 0.0124 | -0.2000 | 0.0533 |
| 2018-12-01 | 224155 | 0.0074 | 0.0125 | 0.0105 | -0.3000 | 0.0592 |
| 2019-12-01 | 234125 | 0.0059 | 0.0120 | 0.0132 | 3.1000 | 0.1173 |
| 2020-12-01 | 191327 | 0.0036 | 0.0122 | 0.0052 | -2.8000 | 0.1748 |

La ventana del corte 2019-12 es 2020: el desempleo subió, pero la mora en forbearance no cuenta como
incumplimiento, y el satélite no sabe de esa política. En ese corte el satélite empeora el nivel.

Periodo reservado (la fila "ex ante" usa el escenario base, no la macro realizada):

| modelo | creditos | observada | ic_observada_bajo | ic_observada_alto | pd_media | pd_dentro_del_ic | corte |
|---|---|---|---|---|---|---|---|
| M0 (del ciclo) | 194931 | 0.0064 | 0.0061 | 0.0068 | 0.0095 | no | 2022-12 |
| M0 + satélite, macro realizada | 194931 | 0.0064 | 0.0061 | 0.0068 | 0.0084 | no | 2022-12 |
| M0 + satélite, escenario base (ex ante) | 194931 | 0.0064 | 0.0061 | 0.0068 | 0.0093 | no | 2022-12 |
| M0 (del ciclo) | 229544 | 0.0085 | 0.0081 | 0.0088 | 0.0106 | no | 2023-12 |
| M0 + satélite, macro realizada | 229544 | 0.0085 | 0.0081 | 0.0088 | 0.0098 | no | 2023-12 |
| M0 + satélite, escenario base (ex ante) | 229544 | 0.0085 | 0.0081 | 0.0088 | 0.0102 | no | 2023-12 |
| M0 (del ciclo) | 258889 | 0.0092 | 0.0088 | 0.0096 | 0.0112 | no | 2024-12 |
| M0 + satélite, macro realizada | 258889 | 0.0092 | 0.0088 | 0.0096 | 0.0113 | no | 2024-12 |
| M0 + satélite, escenario base (ex ante) | 258889 | 0.0092 | 0.0088 | 0.0096 | 0.0109 | no | 2024-12 |
| M0 (del ciclo) | 271083 | 0.0099 | 0.0095 | 0.0103 | 0.0109 | no | 2025-06 |
| M0 + satélite, macro realizada | 271083 | 0.0099 | 0.0095 | 0.0103 | 0.0107 | no | 2025-06 |
| M0 + satélite, escenario base (ex ante) | 271083 | 0.0099 | 0.0095 | 0.0103 | 0.0106 | no | 2025-06 |

## 3. Estabilidad (PSI)

Referencia usual: menos de 0.1 estable; de 0.1 a 0.25 se vigila; más de
0.25 cambio importante.

| Variable | 1999–2015 frente a 2016–2020 | 1999–2015 frente al periodo reservado |
|---|---|---|
| pd_m0 | 0.119 | 0.255 |
| credit_score | 0.080 | 0.129 |
| ltv | 0.057 | 0.077 |
| dti | 0.129 | 0.325 |
| sato | 0.010 | 0.052 |
| age_months | 0.182 | 0.230 |
| months_delinquent | 0.004 | 0.006 |
| mtm_ltv | 0.167 | 0.690 |
| loan_purpose | 0.035 | 0.127 |
| property_type | 0.038 | 0.069 |

El LTV actualizado cambió por la subida de precios de vivienda de 2020–2024: la cartera tiene LTV
más bajos que los del desarrollo. No es un error de datos, pero el modelo trabaja en una zona de
LTV distinta de donde se estimó la mayoría de los incumplimientos.

## 4. PD de por vida

| creditos | incumplimientos | prepagos | censurados | edad_maxima_meses | corte |
|---|---|---|---|---|---|
| 579508 | 33866 | 371065 | 174577 | 202 | 2015-12-01 |

A 10 años desde el primer pago, 1 − Kaplan-Meier (prepago como censura) da 20.08 % y la
incidencia acumulada 7.91 %. La pérdida esperada usa la incidencia acumulada: un crédito
prepagado ya no incumple.

Cohorte activa en diciembre de 2015, fuera de tiempo:

| anio | creditos | observada | modelo_riesgos_competitivos | modelo_prepago_como_censura |
|---|---|---|---|---|
| 1 | 179816 | 0.0107 | 0.0162 | 0.0178 |
| 2 | 179816 | 0.0188 | 0.0304 | 0.0366 |
| 3 | 179816 | 0.0249 | 0.0418 | 0.0552 |
| 4 | 179816 | 0.0289 | 0.0507 | 0.0729 |
| 5 | 179816 | 0.0317 | 0.0574 | 0.0890 |

A 5 años el modelo con riesgos competitivos da 5.74 %
frente a 3.17 % observado. Sobrestima por la misma razón que la PD a 12 meses.

## 5. LGD y EAD

| status | entrenamiento | validacion |
|---|---|---|
| curado | 10877 | 1795 |
| liquidado | 13123 | 2015 |
| sin resolver | 5077 | 982 |

| conjunto | creditos | lgd_contable | lgd_economica_sin_descontar | lgd_descontada | meses_de_resolucion_mediana |
|---|---|---|---|---|---|
| entrenamiento, liquidados | 13123 | 0.4570 | 0.3634 | 0.4266 | 18.0000 |

| modelo | lgd_media_predicha | error_absoluto_medio | lgd_media_observada | creditos |
|---|---|---|---|---|
| por banda de LTV | 0.2223 | 0.2049 | 0.1723 | 3810 |
| constante | 0.2317 | 0.2181 | 0.1723 | 3810 |

El modelo por bandas de LTV tiene error absoluto medio 0.2049 frente a
0.2181 de la constante; los dos sobrestiman en validación
(0.2223 frente a 0.1723 observada). Los
incumplimientos sin resolver quedan fuera: si las resoluciones largas pierden más, la LGD está
sesgada hacia abajo.

EAD: el saldo real al incumplimiento sobre el calendario de tres meses antes tiene mediana
0.9992 en 33,869 incumplimientos. La EAD sin
CCF es adecuada para hipotecas totalmente desembolsadas.

## 6. Qué habría estimado el modelo antes de 2008

Se reajustaron M0, el satélite y la curva de por vida solo con datos conocidos a fines de 2007.

| corte | modelo | creditos | observada | pd_media | auc |
|---|---|---|---|---|---|
| 2007-12 | M0 ajustado hasta 2007 | 149691 | 0.0205 | 0.0116 | 0.8399 |
| 2007-12 | M0 hasta 2007 + satélite hasta 2007, macro realizada | 149691 | 0.0205 | 0.0121 | 0.8399 |
| 2007-12 | M0 campeón (vio la crisis: dentro de muestra) | 149691 | 0.0205 | 0.0166 | 0.8419 |
| 2008-12 | M0 ajustado hasta 2007 | 176326 | 0.0429 | 0.0152 | 0.8258 |
| 2008-12 | M0 hasta 2007 + satélite hasta 2007, macro realizada | 176326 | 0.0429 | 0.0162 | 0.8258 |
| 2008-12 | M0 campeón (vio la crisis: dentro de muestra) | 176326 | 0.0429 | 0.0220 | 0.8450 |

El orden de riesgo se sostiene (AUC alto), pero el nivel no: la crisis estaba fuera de los datos.
El satélite ajustado hasta 2007 tiene coeficiente de HPI 0.320, con signo
contrario al del satélite final (-3.401). En las 8 ventanas de ajuste
anteriores a 2008, el HPI cayó en 1 (mínimo
-3.4 %): el modelo casi no tenía caídas de precios de las que aprender.

| anio | creditos | observada | modelo_riesgos_competitivos | modelo_prepago_como_censura | modelo_campeon_riesgos_competitivos |
|---|---|---|---|---|---|
| 1 | 148535 | 0.0184 | 0.0093 | 0.0105 | 0.0190 |
| 2 | 148535 | 0.0547 | 0.0198 | 0.0288 | 0.0367 |
| 3 | 148535 | 0.0826 | 0.0275 | 0.0484 | 0.0514 |
| 4 | 148535 | 0.1014 | 0.0347 | 0.0707 | 0.0628 |
| 5 | 148535 | 0.1144 | 0.0421 | 0.1023 | 0.0712 |

A 5 años la curva ajustada hasta 2007 da 4.21 % frente a
11.44 % observado. El modelo con prepago como censura queda más cerca
(10.23 %), pero no por ser mejor: en la crisis el prepago se desplomó
(probablemente porque los deudores con LTV alto no podían refinanciar; no se verificó). La tasa de
prepago también depende del ciclo, y este modelo la trata como estable.

## 7. Pérdida esperada, escenarios y estrés

| stage | creditos | saldo | pe_ponderada | pe_base | pe_adverse | pe_severe | cobertura_ponderada |
|---|---|---|---|---|---|---|---|
| 1 | 267305 | 68,129,133,000 | 126,682,281 | 88,151,186 | 144,249,271 | 305,167,882 | 0.0019 |
| 2 | 4128 | 963,714,800 | 63,137,887 | 53,671,744 | 69,816,252 | 99,899,645 | 0.0655 |
| 3 | 1434 | 346,622,080 | 60,040,845 | 60,040,845 | 60,040,845 | 60,040,845 | 0.1732 |
| total | 272867 | 69,439,470,000 | 249,861,013 | 201,863,775 | 274,106,368 | 465,108,371 | 0.0036 |

| escenario | peso | pe_etapas | pe_toda_la_vida_todos | cobertura_etapas |
|---|---|---|---|---|
| base | 0.6000 | 201,863,775 | 586,600,007 | 0.0029 |
| adverse | 0.3000 | 274,106,368 | 713,561,705 | 0.0039 |
| severe | 0.1000 | 465,108,371 | 1,016,970,924 | 0.0067 |

La pérdida esperada ponderada es 0.360 % del saldo. En el escenario
severo, con la asignación de etapas actual, sube a 0.670 %
del saldo. Si todos los créditos pasaran a pérdida de por vida (cota superior), sería
1.465 % en el escenario severo.

Sensibilidad al umbral relativo de SICR:

| umbral_pd_relativo | creditos_etapa_2 | pe_ponderada |
|---|---|---|
| 1.5000 | 4129 | 249,866,011 |
| 2.0000 | 4128 | 249,861,013 |
| 3.0000 | 4128 | 249,861,013 |

La etapa 2 casi no depende del umbral relativo: hoy la mueven la mora de 30 días y los planes de
asistencia. Con precios de vivienda al alza, la PD actual casi nunca duplica la esperada al
originar. En una caída de precios es probable que el criterio relativo pese mucho más (no se
probó).

## 8. Hallazgos

| # | Severidad | Hallazgo | Acción |
|---|---|---|---|
| 1 | Alta | La PD del ciclo sobrestima en todos los cortes fuera de tiempo y reservados. | Usar siempre la PD con satélite; recalibrar el intercepto con datos recientes y vigilar la razón PD/observada cada trimestre. |
| 2 | Alta | Con datos hasta 2007 el modelo no habría anticipado la crisis (sección 6). | Tratar los escenarios severos como parte central, no como adorno; documentar el sesgo de muestra. |
| 3 | Media | PSI alto en el periodo reservado (mtm_ltv, dti, pd_m0). | Revisar bins y WoE con datos recientes; definir umbrales de alerta. |
| 4 | Media | El satélite no distingue la forbearance de 2020 y se ajusta con solo 17 cortes anuales. | Añadir una variable de política o excluir ventanas con moratorias. |
| 5 | Media | El prepago se modela estable en el tiempo. | Llevar el desempleo y el HPI también al riesgo de prepago. |
| 6 | Media | LGD sesgada por incumplimientos sin resolver; sin costo de modificaciones. | Estimar la pérdida de los no resueltos (por ejemplo, con la tasa de liquidación por antigüedad). |
| 7 | Baja | Escenarios y pesos ilustrativos, no oficiales. | Reemplazarlos por escenarios del área económica antes de cualquier uso real. |
| 8 | Baja | Validación hecha por el mismo equipo que desarrolló. | Revisión por una persona distinta. |

## 9. Qué se verificó y qué se supone

Verificado con código y pruebas: definición de incumplimiento, ausencia de información futura
en las variables, cálculos de Gini, KS, PSI, PD acumulada y pérdida esperada contra casos hechos a
mano, reproducibilidad con semilla fija, la tasa observada a 12 meses por dos caminos distintos,
la identidad de la pérdida en los datos y el uso único del periodo reservado.

Supuesto: tasa del crédito como tasa efectiva, recuperaciones al cierre de la resolución, escenarios
y pesos, umbrales de SICR, reversión al largo plazo desde el año
4, y que la muestra de Freddie Mac representa la cartera de
un banco (no lo hace: es crédito conforme, con seguro hipotecario, y de EE. UU.).
