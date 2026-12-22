# LGD y EAD

Generado por `python -m perdida_esperada.lgd`. Definiciones en el docstring de
`src/perdida_esperada/lgd.py` y en `docs/decisions.md`.

## Resolución de los incumplimientos

Entrenamiento: incumplimientos hasta 2012-12, con la
resolución vista hasta 2015-12. Validación:
incumplimientos posteriores hasta 2015-12, con la
resolución vista hasta 2020-12.

| estado | entrenamiento | validacion |
|---|---|---|
| curado | 10877 | 1795 |
| liquidado | 13123 | 2015 |
| sin resolver | 5077 | 982 |

Los créditos sin resolver quedan fuera. Si las resoluciones largas tienen más pérdida (juicios
hipotecarios largos), la LGD medida está sesgada hacia abajo.

## Efecto del descuento (tasa del crédito)

| conjunto | creditos | lgd_contable | lgd_economica_sin_descontar | lgd_descontada | meses_de_resolucion_mediana |
|---|---|---|---|---|---|
| entrenamiento, liquidados | 13123 | 0.4570 | 0.3634 | 0.4266 | 18.0000 |

La LGD contable es la pérdida reportada sobre el saldo al incumplimiento; incluye los intereses
no pagados. La LGD económica no los cuenta como pérdida: el costo del tiempo entra por el descuento
a la tasa del crédito, que es lo que pide NIIF 9. Las tres son solo de créditos liquidados (sin
curas).

## Modelo y validación

LGD ponderada por saldo por banda de LTV actualizado al incumplimiento (curas con LGD 0).

| conjunto | banda_ltv | creditos | lgd_observada | tasa_liquidacion | lgd_modelo |
|---|---|---|---|---|---|
| entrenamiento | [-inf, 60) | 3224 | 0.1104 | 0.3303 | 0.1104 |
| entrenamiento | [60, 80) | 8383 | 0.2012 | 0.5001 | 0.2012 |
| entrenamiento | [80, 100) | 8335 | 0.2487 | 0.6017 | 0.2487 |
| entrenamiento | [100, 120) | 2934 | 0.2956 | 0.6823 | 0.2956 |
| entrenamiento | [120, inf) | 1124 | 0.3202 | 0.7553 | 0.3202 |
| validacion | [-inf, 60) | 682 | 0.0863 | 0.3079 | 0.1104 |
| validacion | [60, 80) | 1402 | 0.1502 | 0.4715 | 0.2012 |
| validacion | [80, 100) | 1162 | 0.1926 | 0.6050 | 0.2487 |
| validacion | [100, 120) | 371 | 0.2162 | 0.7520 | 0.2956 |
| validacion | [120, inf) | 193 | 0.3023 | 0.8394 | 0.3202 |

| modelo | lgd_media_predicha | error_absoluto_medio | lgd_media_observada | creditos |
|---|---|---|---|---|
| por banda de LTV | 0.2223 | 0.2049 | 0.1723 | 3810 |
| constante | 0.2317 | 0.2181 | 0.1723 | 3810 |

El modelo por bandas tiene menor error que la constante en validación.

Figura: `reports/figures/lgd_por_ltv.png`.

## EAD

La cartera es de hipotecas a tasa fija totalmente desembolsadas: no hay factor de conversión de
crédito (CCF). La EAD esperada es el saldo del calendario de amortización. La tabla compara el
saldo real al incumplimiento con el calendario, en mediana, por año de incumplimiento.

| anio_incumplimiento | creditos | razon_vs_calendario_mismo_mes | razon_vs_calendario_3_meses |
|---|---|---|---|
| 1999 | 15 | 1.0022 | 1.0000 |
| 2000 | 206 | 1.0019 | 1.0000 |
| 2001 | 722 | 1.0017 | 0.9996 |
| 2002 | 872 | 1.0018 | 0.9995 |
| 2003 | 856 | 1.0019 | 0.9994 |
| 2004 | 672 | 1.0020 | 0.9991 |
| 2005 | 683 | 1.0023 | 0.9991 |
| 2006 | 689 | 1.0027 | 0.9994 |
| 2007 | 1258 | 1.0025 | 0.9995 |
| 2008 | 3036 | 1.0026 | 0.9996 |
| 2009 | 6964 | 1.0028 | 0.9996 |
| 2010 | 5732 | 1.0028 | 0.9993 |
| 2011 | 4138 | 1.0029 | 0.9989 |
| 2012 | 3234 | 1.0029 | 0.9987 |
| 2013 | 2092 | 1.0032 | 0.9986 |
| 2014 | 1463 | 1.0031 | 0.9983 |
| 2015 | 1237 | 1.0032 | 0.9983 |
| todos | 33869 | 1.0027 | 0.9992 |
