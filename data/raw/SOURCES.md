# Fuentes de datos

Nada de esta carpeta se versiona salvo este archivo. Cada persona descarga los datos con su propio
registro.

## Freddie Mac Single-Family Loan-Level Dataset (versión 48)

1. Regístrate gratis en Clarity Data Intelligence desde
   https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset y acepta los Terms and Conditions.
2. En "Data Download", baja la muestra: `sample_1999.zip` a `sample_2026.zip` (un zip por año de
   originación; cada uno trae `sample_orig_YYYY.txt` y `sample_perf_YYYY.txt`).
3. Deja los zips sin descomprimir en `data/raw/freddie/`. Si falta espacio, cópialos en tandas y usa
   `make data DELETE_ZIPS=1`.

El file layout y los encabezados son públicos y no hace falta bajarlos: el orden de las columnas está
en `src/perdida_esperada/layout.py`, tomado de `file_headers_july_2026.zip`.

Los archivos van separados por `|` y no traen encabezado. Términos: uso personal o de investigación;
no redistribuir (ver `docs/decisions.md`).

## Macro (`make data` las descarga sin registro)

| Serie | Fuente | URL |
|---|---|---|
| Desempleo, SA (LNS14000000) | BLS, API pública v1 (POST, 10 años por consulta) | https://api.bls.gov/publicAPI/v1/timeseries/data/ |
| HPI purchase-only mensual SA (USA) y all-transactions trimestral NSA (estados) | FHFA | https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv |

Las dos son de dominio público. Los archivos originales quedan en `data/raw/macro/` y su SHA-256 y fecha
de descarga en `data/processed/macro/manifest.csv`.

## Cifra publicada de referencia

Freddie Mac, Monthly Volume Summary de diciembre, de 2013 a 2025:
`https://www.freddiemac.com/investors/financials/pdf/12YYmvs.pdf`. Se guardan en `data/raw/published/`.
