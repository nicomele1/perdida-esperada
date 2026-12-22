# Datos

## Fuente

**Freddie Mac Single-Family Loan-Level Dataset, versión 48** (publicada el 28-10-2026): originaciones
hasta el 30-06-2026 y desempeño mensual hasta el 30-06-2026. Se usa la **muestra oficial**: un muestreo
aleatorio simple de 50.000 créditos por año de originación completo, y una cantidad proporcional en el
año parcial (General User Guide, Release 48). Cómo descargarla: [data/raw/SOURCES.md](../data/raw/SOURCES.md).

Población del dataset estándar: créditos hipotecarios de tasa fija, con amortización completa y
documentación completa, comprados o garantizados por Freddie Mac. No incluye FHA/VA, tasa variable ni
créditos solo interés. Desde la versión 11 trae todos los plazos; el proyecto filtra a 360 meses en la
etapa de variables (no en la ingesta), así que las pruebas de calidad cubren toda la muestra.

**Macro**, de la fuente original y de dominio público:
- Desempleo, ajustado por estacionalidad: BLS, serie LNS14000000, API pública v1.
- Índice de precios de vivienda: FHFA `hpi_master.csv`. Se usan el índice mensual purchase-only
  ajustado de Estados Unidos y el trimestral all-transactions por estado.

Cada valor macro lleva `available_date`, el último día del mes en que se publicó, según los rezagos de
`config/assumptions.yaml`. Los datos descargados son la versión revisada de hoy, no la que se conocía
en su momento. Es una limitación documentada.

## Términos de uso

Los datos de Freddie Mac no se redistribuyen. Los zips y los Parquet están en `.gitignore`. En el
repositorio solo van agregados por año de originación. Las tablas que describen características de los
créditos ocultan las celdas con menos de `publication.min_cell_loans` créditos.

## Ingesta (`make data`)

1. Cada `sample_YYYY.zip` se lee en flujo, sin descomprimirlo en disco.
2. Los dos archivos internos (`sample_orig_YYYY.txt`, 31 campos; `sample_perf_YYYY.txt`, 35 campos)
   se guardan en Parquet **como texto, tal como vienen**, más la columna `vintage`. La ingesta falla si
   una fila no tiene el número de campos esperado o si el número de filas escritas no coincide con el
   número de líneas del archivo.
3. El saldo con interés (`interest_bearing_upb`) es casi siempre el saldo total menos el saldo sin
   interés, al centavo; es la mitad del espacio. Solo se guarda en las filas donde no se cumple esa
   identidad, en `interest_bearing_upb_exception`, y la vista lo reconstruye. No se pierde nada.
4. Se registra el SHA-256 de cada zip en `data/processed/manifest.csv`. Un zip con el mismo hash no se
   vuelve a procesar. Con `--delete-zips` el zip se borra solo después de escribir el Parquet y el hash.
5. `sql/views.sql` crea en DuckDB las vistas tipadas `origination` y `performance`. Ahí los códigos de
   "no disponible" de la guía pasan a NULL: 9999 en puntajes; 999 en LTV, CLTV, DTI, MI y ELTV; 99 en
   unidades, deudores y tipo de vivienda; 9 en ocupación, canal, propósito y primer comprador; 7 en
   método de valoración; XX en estado de mora.

Los nombres y el orden de las columnas siguen los archivos de encabezado oficiales
(`file_headers_july_2026.zip`), en [src/perdida_esperada/layout.py](../src/perdida_esperada/layout.py).

## Pruebas de calidad (`python -m perdida_esperada.quality`)

| Prueba | Qué revisa |
|---|---|
| `dup_loan_ids`, `dup_loan_months` | Créditos repetidos en originación; meses repetidos de un crédito |
| `perf_loans_without_orig`, `orig_loans_without_perf` | Créditos huérfanos entre los dos archivos |
| `loan_id_vintage_mismatch` | El año dentro del identificador no coincide con el año del zip |
| `missing_key_dates`, `maturity_not_after_first_payment` | Fechas faltantes o imposibles |
| `first_payment_before_vintage`, `first_payment_after_next_year` | Primer pago antes del año de originación o más de un año después |
| `term_mismatch` | El plazo no cumple plazo = vencimiento − primer pago + 1 (fórmula de la guía) |
| `periods_after_cutoff` | Meses de desempeño después del corte |
| `rows_before_first_payment` | Meses reportados antes del primer pago |
| `loan_age_mismatch_unmodified` | Edad del crédito distinta de periodo − primer pago + 1, en meses sin modificación |
| `monthly_gaps` | Meses faltantes en la historia de un crédito |
| `zero_balance_without_date`, `records_after_zero_balance` | Terminaciones sin fecha; meses después de la terminación |
| `negative_upb` | Saldos negativos |
| `upb_increase_unexplained` | El saldo sube sin modificación ni diferimiento (desde el mes 8; antes el saldo viene redondeado a miles) |
| `upb_above_schedule_current` | Crédito al día, sin modificación, con saldo más de 1 % por encima de su amortización contractual |
| `loss_outside_credit_events` | Pérdida informada en códigos de terminación que no son de evento de crédito |
| `ever_90dpd_or_reo_loans` | Créditos que alguna vez tuvieron 90 días de mora o REO (control de orden de magnitud) |

Tablas generadas en `reports/tables/`:
- `calidad_resumen.csv`: las pruebas anteriores, por año.
- `calidad_faltantes.csv`: porcentaje de valores faltantes por variable y año.
- `calidad_categorias.csv`: créditos por categoría y año, con supresión de celdas pequeñas.
- `calidad_cambios_categorias.csv`: categorías que no aparecen en todos los años, que son candidatas a
  un cambio de definición.
- `calidad_mora_mensual.csv`: proporción mensual de créditos activos con 90 días de mora o más.

## Cambios de definición conocidos (notas de versión)

- **Versión 47 (07-2026):** los componentes de pérdida cambiaron de signo. Las recuperaciones son
  negativas y los gastos, positivos. Se agregó VantageScore 4.0 y se cambiaron nombres de campos.
- **Versión 46:** el método de valoración se recodificó: 1 ACE, 2 tasación, 3 otro, 4 ACE+PDR,
  7 no disponible. Solo existe para originaciones desde 2017.
- **Versión 43:** cambió el criterio de inclusión del dataset estándar.
- **Versión 39:** la edad del crédito se reinicia solo con modificaciones, no con diferimientos.
- **Versión 27:** se agregaron créditos de 15, 20 y 40 años anteriores a 2005 y todos los HARP.
- **Ciclo contable:** cambió en mayo de 2019 y en octubre de 2025. Hasta septiembre de 2025, el estado
  "00" puede significar "al día" o "antes del primer pago".
- **Marca de mora por desastre y plan de alivio:** existen solo desde enero de 2014.
- **CLTV y número de deudores:** cambian de rango a partir de 2018T2.
- **DTI:** los valores mayores a 65 % se publican como no disponibles.
- **Pérdida realizada:** queda vacía para terminaciones en los tres meses anteriores al corte y para
  créditos con defecto.

## Comparación con cifras publicadas

Freddie Mac publica cada mes la **tasa de morosidad grave de su cartera unifamiliar**: el porcentaje de
créditos, por número, con tres o más cuotas vencidas o en ejecución al cierre del mes (Monthly Volume
Summary, Table 6). `make data` baja los resúmenes de diciembre de 2013 a 2025, que traen el dato de
diciembre del año anterior (de 2012 a 2024). Los anteriores a 2013 no están en línea y el de noviembre de
2026 devuelve acceso denegado.

En la muestra se calcula lo mismo cada diciembre: créditos activos con 90 días de mora o más, sin contar
los que ya son REO. La tabla está al final de este documento. No tienen por qué coincidir:
- La cifra publicada cubre toda la cartera de Freddie Mac. El dataset estándar excluye los créditos de
  más riesgo: tasa variable, FHA/VA, documentación incompleta y programas asequibles.
- La muestra pesa igual cada año de originación; la cartera real pesa según el volumen de cada año.

Lo que se espera es la misma forma en el tiempo y un nivel algo menor en la muestra. Lo que no está
explicado es por qué en 2020 y 2021 la muestra queda por encima de la cifra publicada. Puede ser el
efecto de pesar igual los años de originación, o diferencias en cómo se cuenta la mora en forbearance.
No está verificado.

## Hallazgos de calidad

Los conteos están en la sección generada. Lo que significan:
- **Sin problemas estructurales:** no hay créditos ni meses repetidos, no hay huérfanos (salvo créditos
  de 2025–2026 todavía sin historia mensual), no hay fechas faltantes ni imposibles, ni meses después
  del corte o de la terminación, ni saldos negativos, ni pérdidas fuera de los eventos de crédito.
- **Primer pago más de un año después del año de originación:** la guía lo explica para créditos
  modificados en manos del vendedor, convertidos o de construcción. Se conservan.
- **Meses antes del primer pago:** son el caso conocido del estado "00" antes de septiembre de 2025. Se
  excluyen al construir variables.
- **Edad del crédito:** desde octubre de 2025, con el nuevo ciclo contable, el campo da un mes menos que
  la fórmula de la guía. Casi todas las diferencias son de esos meses. Las variables usan la edad
  calculada con las fechas, que es consistente en toda la historia.
- **Saldo por encima de la amortización contractual** en créditos al día: se concentra en las
  originaciones de 1999 a 2008. En 2003, la mitad de esos créditos tuvo mora antes, así que el saldo
  refleja cuotas atrasadas que no se pagaron del todo. La diferencia típica es pequeña. No afecta la EAD,
  que parte del saldo observado en cada corte y proyecta desde ahí.
- **Saldo con interés no derivable:** muy pocas filas, por el redondeo a miles de los primeros meses.
  Se guardan tal cual (ver la ingesta).
- **Un identificador de 2008 con año 2009:** el crédito tiene primer pago en marzo de 2009. Se conserva.

## Resultados

<!-- BEGIN GENERATED -->

Generado por `python -m perdida_esperada.quality`. No editar a mano.

### Archivos procesados

| vintage | zip_name | sha256 | origination_rows | performance_rows |
|---|---|---|---|---|
| 1999 | sample_1999.zip | b6856604c4e033e01740221ee5cd80f6621ce6132f9d5ae507a1f6792c3e3660 | 50000 | 2503826 |
| 2000 | sample_2000.zip | 511c105da3caf34a19093a207b1e4ffc3b7b0f045db3d4c52a6e584c5e78f736 | 50000 | 1443310 |
| 2001 | sample_2001.zip | f4d9f32e37c43ac10dbd57bc0cadc5aa55e390a3359fadc244a19890480a7d38 | 50000 | 1977801 |
| 2002 | sample_2002.zip | 2242e100a42e02387d0114779b1f66b046abd7cfaabedc0897520d5266274318 | 50000 | 2497266 |
| 2003 | sample_2003.zip | 2b113dd630978eb907f38743de3d89eb3047a0d916be37179d7d3f7b3923c3af | 50000 | 4080343 |
| 2004 | sample_2004.zip | b3494418210179db76896464fcddc617bbb6921279bcbd72feb2b3cc233e3f76 | 50000 | 3988198 |
| 2005 | sample_2005.zip | 27a82584e56ae9c061a9ff58940be6783da585158a4234e2480bb4a9126a1803 | 50000 | 3880689 |
| 2006 | sample_2006.zip | 5a704b2ba4b8bfe4571331dccf6ed6cdd4b1e4181ede434932e2769518abee1a | 50000 | 3206738 |
| 2007 | sample_2007.zip | 7704cd03e7ddc2a373fd34fea0f0286d80863db19c7d4d9e6d32e5e0e03736b3 | 50000 | 3015985 |
| 2008 | sample_2008.zip | e279a97b0f899b5736a1a657b8137afb0aa1c22fc3208a606459f6db7e77d4f7 | 50000 | 2459814 |
| 2009 | sample_2009.zip | 3c4c986651f890dfc3c88bdf0380ce4abfd8e16c99bc96ef57e0ed4c38595702 | 50000 | 3166993 |
| 2010 | sample_2010.zip | c57625e99ef5ef615139ea3b912cda7b4c9a8f3313b88dae0fe95feae6bbc0ac | 50000 | 3455416 |
| 2011 | sample_2011.zip | a35a45170f16023e13ab24ef998f256a63e47b977ec4a54e636e84672165585b | 50000 | 3645574 |
| 2012 | sample_2012.zip | 05392148095fb323be1d06fb94eb0939a52c0f5620f9799e8f378fdf2bd0c992 | 50000 | 4538907 |
| 2013 | sample_2013.zip | e35f93f12bcc1408497de0c3ba7650d9dc4b05c0ac1c2077c7731cb5d7dd192a | 50000 | 4228916 |
| 2014 | sample_2014.zip | 09d4f890ba9ec4e2c01acc9f39abee439b7151ec77462b7c5f91de9903f1e57c | 50000 | 3420282 |
| 2015 | sample_2015.zip | b07254b7ad222a41572ca8ad5ced4c17412391bc3b1bfdaf73c70e67ce79d4c9 | 50000 | 3501425 |
| 2016 | sample_2016.zip | 6af6b0fd41756e6c101ff39c0ae33db087a3a2fc6b3b72df4c934db6d534aec1 | 50000 | 3421458 |
| 2017 | sample_2017.zip | de74a5bdda8d8a72b64709c75aec22c08fdc2b8e16d71b52f90e2e9818431834 | 50000 | 2837053 |
| 2018 | sample_2018.zip | 436616d0e628b85572fbaba144b2ce2c26e92cee6940116f9ebaf1e611aeb284 | 50000 | 2089132 |
| 2019 | sample_2019.zip | e943fe71352c414a3efd8b039a78689af0ffd422ab7a8e23423f5957918b9707 | 50000 | 1977122 |
| 2020 | sample_2020.zip | 2487090c7bfa88e3831183e2eb633109004d3a427e031cca64ea790c04a40ded | 50000 | 2611030 |
| 2021 | sample_2021.zip | cc31fd0fcc8206797c549353ddb4b57486cdf0fd4ef87fb2b2c9a48082faf787 | 50000 | 2657066 |
| 2022 | sample_2022.zip | 53055dcb1f49bde3263ec371d5051b4ad1ca7fb8c102a4a12279178da4c10bb1 | 50000 | 2151863 |
| 2023 | sample_2023.zip | b3645dfa849d1928828019721f643e21b54cb4429f0a5ea246c19cfcc6b5bb80 | 50000 | 1567055 |
| 2024 | sample_2024.zip | 757aa308feb66d4dd00061241cde08734f4a17d7daf3a96858e1ab8098d1bae4 | 50000 | 1074005 |
| 2025 | sample_2025.zip | 1881f7b452212cae43849dddd3b31a192ad2522cde8a987dd9930b1e146876e0 | 50000 | 541883 |
| 2026 | sample_2026.zip | 09a72bbce1706a2246033fd48fd58ee0ac291fc7b954bb10a8a5ad832affa364 | 25000 | 63330 |

### Pruebas de calidad por año de originación (conteos)

| prueba | 1999 | 2000 | 2001 | 2002 | 2003 | 2004 | 2005 | 2006 | 2007 | 2008 | 2009 | 2010 | 2011 | 2012 | 2013 | 2014 | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dup_loan_ids | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| dup_loan_months | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| perf_loans_without_orig | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| orig_loans_without_perf | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 12 |
| loan_id_vintage_mismatch | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| missing_key_dates | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| maturity_not_after_first_payment | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| first_payment_before_vintage | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| first_payment_after_next_year | 418 | 290 | 65 | 30 | 36 | 74 | 50 | 38 | 44 | 26 | 6 | 4 | 5 | 4 | 7 | 9 | 13 | 9 | 9 | 10 | 6 | 1 | 1 | 3 | 8 | 6 | 0 | 0 |
| term_mismatch | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| periods_after_cutoff | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rows_before_first_payment | 32840 | 39074 | 39089 | 41576 | 38906 | 42231 | 43168 | 41460 | 42091 | 45926 | 46047 | 44738 | 44396 | 43177 | 43386 | 43350 | 43823 | 44200 | 45227 | 44533 | 45767 | 48780 | 48343 | 48140 | 47534 | 48097 | 44639 | 21460 |
| loan_age_mismatch_unmodified | 27 | 70 | 20 | 28 | 61 | 78 | 92 | 96 | 111 | 128 | 159 | 380 | 960 | 1026 | 925 | 600 | 717 | 768 | 837 | 551 | 740 | 1146 | 1509 | 2588 | 5451 | 6152 | 4353 | 115 |
| monthly_gaps | 7 | 38 | 10 | 4 | 8 | 22 | 30 | 32 | 30 | 14 | 4 | 1 | 4 | 0 | 0 | 0 | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| zero_balance_without_date | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| records_after_zero_balance | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| negative_upb | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| upb_increase_unexplained | 2225 | 1659 | 1649 | 1559 | 2406 | 3249 | 4220 | 4997 | 5436 | 3436 | 1917 | 1967 | 1778 | 2053 | 2132 | 2075 | 2071 | 1826 | 1601 | 1211 | 1063 | 1162 | 1305 | 1236 | 830 | 494 | 102 | 0 |
| upb_above_schedule_current | 12831 | 7931 | 7467 | 12817 | 20673 | 16455 | 10386 | 6900 | 8194 | 4700 | 2541 | 3131 | 3530 | 3960 | 4319 | 3712 | 1545 | 1009 | 884 | 219 | 175 | 137 | 55 | 118 | 57 | 18 | 6 | 0 |
| loss_outside_credit_events | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| interest_bearing_upb_not_derivable | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 1 | 2 | 13 | 132 | 19 | 16 | 8 | 6 | 0 | 0 |
| ever_90dpd_or_reo_loans | 1732 | 1748 | 1617 | 1701 | 2035 | 3552 | 5503 | 7166 | 8244 | 4659 | 1594 | 1625 | 1547 | 1717 | 1917 | 1946 | 2058 | 2370 | 2927 | 2721 | 2799 | 1153 | 1055 | 1838 | 1309 | 748 | 150 | 4 |

### Morosidad grave en diciembre: muestra frente a la cifra publicada (%)

| year | serious_delinquency_pct | sample_serious_delinquency_pct | ratio_sample_to_published | active_loans |
|---|---|---|---|---|
| 2012 | 3.25 | 2.544 | 0.783 | 243088 |
| 2013 | 2.39 | 1.895 | 0.793 | 241972 |
| 2014 | 1.88 | 1.368 | 0.728 | 263309 |
| 2015 | 1.32 | 0.93 | 0.704 | 277999 |
| 2016 | 1.0 | 0.729 | 0.729 | 284883 |
| 2017 | 1.08 | 0.83 | 0.769 | 300892 |
| 2018 | 0.69 | 0.509 | 0.738 | 318990 |
| 2019 | 0.63 | 0.494 | 0.784 | 325206 |
| 2020 | 2.64 | 2.955 | 1.119 | 283251 |
| 2021 | 1.12 | 1.409 | 1.258 | 254028 |
| 2022 | 0.66 | 0.683 | 1.034 | 273511 |
| 2023 | 0.55 | 0.525 | 0.955 | 304699 |
| 2024 | 0.59 | 0.593 | 1.005 | 330343 |

Fuente de la cifra publicada: Freddie Mac, Monthly Volume Summary de diciembre, Table 6 (total unifamiliar). La URL de cada año está en `reports/tables/calidad_comparacion_publicada.csv`.

<!-- END GENERATED -->
