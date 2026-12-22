# Pérdida esperada NIIF 9 en una cartera hipotecaria

> En construcción. Todavía no hay resultados: esta página se completa en la fase 6 y todas sus cifras
> saldrán de archivos generados por el código.

## Pregunta

Un banco tiene una cartera de créditos hipotecarios. ¿Cuál es su pérdida esperada bajo NIIF 9, cómo
cambia en un escenario económico adverso y qué tan confiables son los modelos que la calculan?

## Datos

Muestra del Single-Family Loan-Level Dataset de Freddie Mac (créditos hipotecarios de tasa fija en
Estados Unidos). Los datos no se redistribuyen: cada persona los descarga con su propio registro
gratuito. Las instrucciones están en [data/raw/SOURCES.md](data/raw/SOURCES.md).

## Cómo reproducir

```
make setup
make data
make test
```

Reglas del proyecto: [AGENTS.md](AGENTS.md). Decisiones: [docs/decisions.md](docs/decisions.md).
