# Pérdida esperada NIIF 9 al 2025-06-30

Generado por `python -m perdida_esperada.ecl`. Método en el docstring de
`src/perdida_esperada/ecl.py`. Montos en dólares de saldo de la muestra (no de toda la cartera de
Freddie Mac). Escenarios y pesos ilustrativos (base 60 %, adverse 30 %, severe 10 %); ver `config/assumptions.yaml`.

## Por etapa

| stage | creditos | saldo | pe_ponderada | pe_base | pe_adverse | pe_severe | cobertura_ponderada |
|---|---|---|---|---|---|---|---|
| 1 | 267305 | 68,129,132,544 | 126,682,281 | 88,151,186 | 144,249,271 | 305,167,882 | 0.0019 |
| 2 | 4128 | 963,714,816 | 63,137,887 | 53,671,744 | 69,816,252 | 99,899,645 | 0.0655 |
| 3 | 1434 | 346,622,080 | 60,040,845 | 60,040,845 | 60,040,845 | 60,040,845 | 0.1732 |
| total | 272867 | 69,439,471,616 | 249,861,013 | 201,863,775 | 274,106,368 | 465,108,371 | 0.0036 |

## Escenarios

`pe_etapas`: etapa 1 a 12 meses, etapa 2 de por vida, etapa 3 con PD 1.
`pe_toda_la_vida_todos`: todos los créditos con pérdida de por vida (cota superior).

| escenario | peso | pe_etapas | pe_toda_la_vida_todos | cobertura_etapas |
|---|---|---|---|---|
| base | 0.6000 | 201,863,775 | 586,600,007 | 0.0029 |
| adverse | 0.3000 | 274,106,368 | 713,561,705 | 0.0039 |
| severe | 0.1000 | 465,108,371 | 1,016,970,924 | 0.0067 |

## Sensibilidad al umbral relativo de SICR

| umbral_pd_relativo | creditos_etapa_2 | pe_ponderada |
|---|---|---|
| 1.5000 | 4129 | 249,866,011 |
| 2.0000 | 4128 | 249,861,013 |
| 3.0000 | 4128 | 249,861,013 |

## Parámetros promedio por etapa

| stage | creditos | pd12_ttc_m0 | pd12_base | lgd_actual | ltv_actualizado_mediana |
|---|---|---|---|---|---|
| 1 | 267305 | 0.0077 | 0.0074 | 0.1530 | 51.3391 |
| 2 | 4128 | 0.2637 | 0.2583 | 0.1543 | 53.0988 |
| 3 | 1434 | 0.4837 | 0.4764 | 0.1596 | 56.7922 |
