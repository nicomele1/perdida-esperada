# Exploración (fase 2)

Solo usa datos anteriores al periodo reservado: cortes de diciembre de 1999 a 2020, cuyas ventanas de
12 meses terminan a más tardar en diciembre de 2021, y meses de desempeño hasta diciembre de 2021.
Población: créditos a 30 años. Las cifras de cada gráfica están en `reports/tables/exploracion_*.csv`.
Se generan con `python -m perdida_esperada.explore`.

Incumplimiento: 90 días de mora o más (sin contar la que trae marca de desastre o forbearance), REO o
un código de terminación de evento de crédito (`config/assumptions.yaml`).

1. **PD a 12 meses y desempleo.** ![](../reports/figures/01_pd12_y_desempleo.png)
   El incumplimiento sube y baja con el desempleo alrededor de la crisis de 2008. En 2020 el desempleo
   salta por el COVID y el incumplimiento no, porque la mora en forbearance no cuenta: el desempleo solo
   no basta para el modelo satélite.

2. **Riesgo mensual por edad del crédito.** ![](../reports/figures/02_riesgos_por_edad.png)
   El incumplimiento casi no ocurre en el primer año, sube hasta los dos o tres años y después se
   estabiliza. El prepago es un orden de magnitud más frecuente, así que hay que tratarlo como riesgo
   competitivo.

3. **Incumplimiento acumulado por cohorte.** ![](../reports/figures/03_incumplimiento_acumulado_por_cohorte.png)
   Las originaciones de 2004–2007 incumplieron varias veces más que cualquier otro grupo. El año de
   originación y el momento del ciclo pesan tanto como las características del crédito.

4. **PD por FICO, LTV y DTI.** ![](../reports/figures/04_pd12_por_variable.png)
   El FICO es la variable que más separa el riesgo y su relación es monótona. El DTI faltante tiene
   menos riesgo que el DTI alto. Se concentra en 2009–2013, los años de HARP, y la guía dice que los
   créditos HARP se publican sin DTI. Debe ser una categoría propia, no imputarse.

5. **Severidad de la pérdida.** ![](../reports/figures/05_severidad.png)
   La severidad depende mucho del año de liquidación, por los precios de vivienda. Por LTV no es
   monótona: baja sobre 80 %, probablemente porque ahí el seguro hipotecario es obligatorio y la
   pérdida es neta de sus recuperaciones (se verifica en la fase 4). La LGD debe considerar el seguro,
   no solo el LTV. Los últimos años tienen pocas liquidaciones, y algunas pérdidas
   todavía no se informan.

6. **PD frente a precios de vivienda.** ![](../reports/figures/06_pd12_vs_precios_vivienda.png)
   Los años con caída de precios son los de mayor incumplimiento. El índice de precios de vivienda es
   candidato natural para el modelo satélite, junto con el desempleo.

7. **Mezcla de la cartera por año de originación.** ![](../reports/figures/07_mezcla_por_cosecha.png)
   Después de 2008 la originación se volvió más estricta (FICO más alto) y cambió la proporción de
   refinanciaciones. Por eso hay que medir la estabilidad (PSI) y validar fuera de tiempo.

8. **Prepago a 12 meses.** ![](../reports/figures/08_prepago_por_corte.png)
   El prepago se dispara en 2001–2003, 2012 y 2020, años de tasas hipotecarias a la baja (no verificado
   con una serie de tasas dentro del proyecto). Cambia la vida esperada de los créditos y, con ella, la
   pérdida esperada de toda la vida.
