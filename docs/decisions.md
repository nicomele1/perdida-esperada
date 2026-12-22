# Registro de decisiones

Cada entrada: fecha, decisión y motivo. Los valores numéricos viven en `config/assumptions.yaml`.

## 2026-12-22 — Fuente: muestra del Single-Family Loan-Level Dataset de Freddie Mac, versión 48
La base completa (unos 49,5 millones de créditos y 2.910 millones de filas mensuales, según las notas
de la versión 48) no cabe en el equipo de desarrollo. La muestra oficial es un muestreo aleatorio simple
de 50.000 créditos por año de originación, así que no hace falta estratificar. Consecuencia: todos los
años pesan lo mismo en la muestra, no según su volumen real. Las cifras de cartera lo dicen o se
ponderan. Se fija la versión 48 y se registra el SHA-256 de cada zip en `docs/datos.md`.

## 2026-12-22 — Los datos no se redistribuyen
Los Terms and Conditions del dataset (rev. 03-11-2025) permiten publicar resultados de investigación
sin fines comerciales siempre que "no incluyan ni permitan derivar o recrear" parte de los datos, y
prohíben redistribuir los datos o productos derivados a terceros sin licencia. Por eso:
`data/raw/freddie/` va en `.gitignore`; en el repo y el tablero solo hay agregados con un mínimo de
créditos por celda; no se publican predicciones por crédito ni modelos entrenados. Es una lectura
propia de los términos, no asesoría legal.

## 2026-12-22 — Solo créditos a 30 años
Desde la versión 11 el dataset incluye todos los plazos de tasa fija. Se filtra a 360 meses para
tener una población homogénea en amortización y comportamiento de prepago.

## 2026-12-22 — Macro desde la fuente original, no desde FRED
Los términos de FRED dan licencia solo para uso personal no comercial, prohíben almacenar o archivar
su contenido y prohíben usarlo para entrenar modelos o sistemas de machine learning. El desempleo
(BLS) y el índice de precios de vivienda (FHFA) son de dominio público en su fuente original, así que
se descargan de ahí. Case-Shiller se descarta: S&P exige permiso previo. No se usa ALFRED (pide clave
de API); en su lugar, cada dato macro entra con un rezago de publicación fijo, que se documenta en la
fase 1. Los datos ya revisados pueden diferir de lo que se conocía en su fecha; es una limitación.

## 2026-12-22 — Incumplimiento: 90 días de mora o evento de crédito
Se usa 90 días (estado de mora 03 o mayor), adquisición REO o códigos de saldo cero 02, 03, 09 y 15.
Motivo: presunción refutable de NIIF 9 (B5.5.37) y umbral de Basilea. Los códigos son los mismos para
los que Freddie Mac calcula la pérdida realizada, lo que deja la LGD consistente con el evento.

## 2026-12-22 — Mora por desastre o plan de alivio (COVID)
En 2020–2021 muchos créditos llegaron a 90 días de mora en forbearance sin ser un incumplimiento en el
sentido económico. En el modelo principal esa mora, cuando trae la marca de desastre o de plan de
alivio, no dispara incumplimiento. Se reporta una sensibilidad que sí la cuenta.

## 2026-12-22 — Prepago como riesgo competitivo; 16 y 96 como censura
El prepago (código 01) impide observar un incumplimiento posterior. Ignorarlo (tratarlo como censura)
sobreestima la PD de toda la vida. Se modela como riesgo competitivo. Los códigos 16 y 96 sacan el
crédito de la muestra sin evento observado y se tratan como censura.

## 2026-12-22 — LGD neta de seguro hipotecario
La LGD se mide como la vería el banco tenedor: las recuperaciones del seguro hipotecario reducen la
pérdida. La LGD se calcula sobre todos los incumplimientos (los que se curan tienen pérdida cero) y no
solo sobre los liquidados, para no sesgarla hacia arriba.

## 2026-12-22 — Fecha de corte de la cartera y periodo reservado
Cartera al 30-06-2025: es el último corte con 12 meses completos de desempeño dentro del dataset.
El periodo reservado son los cortes de 2022-01 a 2025-06 y se usa una sola vez, en la fase 5 y con
permiso. Ninguna ventana de desempeño del entrenamiento puede pasar del 31-12-2021.

## 2026-12-22 — Gradient boosting con `xgboost-cpu`
El equipo no tiene AVX. `xgboost-cpu` 3.2.0 (sin CUDA, unos 6 MB) importó y entrenó en el equipo el
22-12-2026; también LightGBM 4.7.0. Se usará `xgboost-cpu` para M1. DuckDB queda en `>=1.1,<2`
porque las ruedas 2.x exigen AVX.

## 2026-12-22 — Ingesta en tandas y borrado de zips
El disco de desarrollo tiene menos de 1 GB libre. Los zips se guardan en Google Drive y se copian a
Linux en tandas. `make data DELETE_ZIPS=1` borra cada zip solo después de escribir su Parquet y su
SHA-256. Para reproducir hay que tener los 28 zips; el manifiesto permite comprobar que son los mismos.

## 2026-12-22 — Saldo con interés guardado solo cuando no se deriva
`interest_bearing_upb` ocupaba la mitad del Parquet y es el saldo total menos el saldo sin interés en
casi todas las filas (se comprobó en todas las de 1999 a 2006). El redondeo a miles de los primeros meses
rompe la identidad en unas pocas filas. Esas filas guardan el texto publicado y las demás se
reconstruyen en la vista. No hay pérdida de información.

## 2026-12-22 — Edad del crédito calculada con fechas
Desde octubre de 2025 el campo `loan_age` da un mes menos que la fórmula de la guía (periodo − primer
pago + 1). En la construcción de variables se usa la edad calculada con las fechas.

## 2026-12-22 — Cifra publicada de referencia: morosidad grave de Freddie Mac
Las estadísticas del dataset estándar solo están en Clarity, que pide registro, y las públicas son del
dataset no estándar, que es otra población. Se usa la tasa de morosidad grave de la cartera unifamiliar
del Monthly Volume Summary (diciembre, de 2012 a 2024). Es un control del orden de magnitud y de la forma
en el tiempo, no una igualdad. Leer los PDF necesita `pdftotext` (poppler-utils).

## 2026-12-22 — Cortes de diciembre para explorar
La exploración usa un corte por año (diciembre de 1999 a 2020) con la ventana de 12 meses siguiente,
de modo que ninguna ventana entra al periodo reservado. Un crédito entra al corte si está activo, no
está en incumplimiento (menos de 90 días de mora, sin REO) y ya empezó a pagar. La fase 3 define los
cortes del modelo en el protocolo.

## 2026-12-22 — Severidad ponderada por saldo
Unas pocas ventas cortas tienen un saldo removido de centavos, y la razón pérdida/saldo de esos casos
no tiene sentido. La severidad se resume como suma de pérdidas sobre suma de saldos liquidados, que es
la medida estándar y no se distorsiona con saldos diminutos.

## 2026-12-22 — Tasa como diferencial sobre la mediana del año (SATO)
La tasa original no es comparable entre épocas: en el entrenamiento las tasas son mucho más altas que en
la validación, así que un bin de "tasa alta" no significa lo mismo. Se usa el diferencial sobre la
mediana de la tasa de los créditos a 30 años del mismo año de originación (en la industria, spread at
origination). Se conoce al originar el crédito y conserva lo que la tasa dice del riesgo del deudor.

## 2026-12-22 — LTV actualizado con el HPI estatal publicado
El LTV del corte divide el saldo por el valor de origen ajustado con el HPI trimestral del estado (FHFA).
Solo se usan índices publicados en la fecha del corte. Si el índice del trimestre de originación aún no
estaba publicado, se usa el LTV amortizado (saldo sobre valor de origen).

## 2026-12-22 — Parquet se lee con DuckDB
pandas necesita pyarrow para leer Parquet y no cabe en el disco. Toda lectura de Parquet pasa por
DuckDB (`features.read_parquet`).

## 2026-12-22 — Supervivencia: prepago como riesgo competitivo
La curva de por vida es un logit multinomial de tiempo discreto (sin evento, incumplimiento, prepago)
con tramos de edad y bandas de FICO y LTV de originación. Se ajusta sobre los conteos por celda, que
dan la misma verosimilitud que la tabla crédito-mes y caben en memoria. Se usa la incidencia
acumulada y no 1 − Kaplan-Meier: un crédito prepagado ya no puede incumplir, y tratarlo como censura
sobreestima la PD de por vida. Kaplan-Meier se muestra como comparación. Solo entran datos hasta
diciembre de 2015; la validación es la cohorte activa en ese corte, seguida hasta 2020. El modelo no
tiene variables macro ni variables que cambian en el tiempo (LTV actualizado, mora): eso queda para
el modelo satélite de la fase 5. Las edades mayores a las observadas usan el último tramo (181+).

## 2026-12-22 — LGD: curas, descuento y resolución
LGD = 1 − recuperación neta descontada / saldo al incumplimiento. La recuperación neta sale de la
identidad del dataset (saldo removido + intereses no pagados − pérdida real), que ya incluye el seguro
hipotecario, los gastos y las otras recuperaciones; en esta muestra las recuperaciones vienen con
signo negativo y la pérdida con signo positivo (verificado con créditos individuales). Se descuenta a
la tasa del crédito desde la liquidación hasta el incumplimiento. Los curados (prepago total, o
activo y al día en el corte) tienen LGD 0; no se cuenta el costo de una modificación. Los que siguen
en resolución en el corte quedan fuera y se reporta cuántos son. El modelo es la LGD ponderada por
saldo por banda de LTV actualizado al incumplimiento; se compara con una constante, y si no la mejora
se usa la constante.

## 2026-12-22 — EAD sin CCF
Las hipotecas están totalmente desembolsadas: no hay línea sin usar y no hay CCF. La EAD esperada es
el saldo del calendario de amortización. Se mide contra el saldo real al incumplimiento; como a los 90
días faltan tres cuotas, la referencia es el calendario tres meses antes.

## 2026-12-22 — Modelo satélite condicional al escenario
La PD del momento es logit(PD) = logit(PD de M0) + α + β·(cambio del desempleo, crecimiento del HPI
de EE. UU.) en la ventana de 12 meses. Se ajusta con los cortes 1999–2015 y los valores realizados de
cada ventana: el modelo responde "si la macro hace esto, la PD es esta". En uso, la macro la pone
cada escenario, nunca la realizada. Los escenarios y sus pesos son ilustrativos y propios. Tres años
de escenario explícito; desde el cuarto, el desplazamiento promedio del periodo de ajuste.

## 2026-12-22 — Estructura de la PD de por vida
La forma mes a mes sale del modelo de supervivencia. El nivel del primer año es la PD de M0 del
crédito, que ve la mora y el LTV actuales. Desde el segundo año se usa la PD condicional de la celda
del crédito en el modelo de supervivencia: un crédito con mora ya incumplió o se curó. Si el nivel
propio se repitiera todos los años, la PD acumulada de un crédito con mora pasaría de 1 (lo vimos: la
cobertura de etapa 2 salía mayor que la de etapa 3). La PD acumulada se limita a 1.

## 2026-12-22 — SICR contra la PD esperada al originar para la misma edad
La PD de referencia usa la edad actual, mora cero y el LTV del calendario contractual. Con edad cero
casi cualquier crédito "duplicaba" su PD solo por envejecer (el primer año casi no hay
incumplimientos), y la etapa 2 salía con 17 % de la cartera. NIIF 9 B5.5.11 pide no confundir el paso
del tiempo con un aumento del riesgo.

## 2026-12-22 — Etiquetas de bins independientes del tipo de dato
pandas escribe "[740, 780)" para columnas enteras y "[740.0, 780.0)" para flotantes. Un dataset
armado en memoria no encontraba la WoE de FICO y la dejaba en 0. Ahora las etiquetas se normalizan al
buscar la WoE. Los resultados de la fase 3 no cambian (se verificó la PD media de 2018).

## 2026-12-22 — Prueba final sobre el periodo reservado
Corrió una vez, con permiso, después del commit 68c17a0, que fija PD, satélite, supervivencia, LGD,
EAD y pérdida esperada. Un primer intento se cayó en el cálculo del PSI (pandas 3 deja los faltantes
como NaN al convertir a texto) antes de escribir o imprimir resultados. Se corrigió solo ese cálculo
(el PSI de la fase 3 no cambia) y se corrió de nuevo. El archivo data/processed/holdout_used.json
impide otra corrida. Los resultados están en reports/tables/holdout_*.csv y en docs/validacion.md, tal
como salieron.
