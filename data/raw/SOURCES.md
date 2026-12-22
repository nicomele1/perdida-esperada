# Fuentes de datos

Nada de esta carpeta se versiona salvo este archivo. Cada persona descarga los datos con su propio
registro.

## Freddie Mac Single-Family Loan-Level Dataset (versión 48)

1. Regístrate gratis en Clarity Data Intelligence desde
   https://www.freddiemac.com/research/datasets/sf-loanlevel-dataset y acepta los Terms and Conditions.
2. En "Data Download", baja la muestra: `sample_1999.zip` a `sample_2026.zip` (un zip por año de
   originación; cada uno trae `sample_orig_YYYY.txt` y `sample_perf_YYYY.txt`).
3. Baja también el file layout y los encabezados de la versión 48.
4. Deja todo sin descomprimir en `data/raw/freddie/`.

Los archivos van separados por `|` y no traen encabezado. Términos: uso personal o de investigación;
no redistribuir (ver `docs/decisions.md`).

## Macro (fase 1)

Desempleo del BLS e índice de precios de vivienda de la FHFA, ambos de dominio público. Las URL exactas
y la fecha de descarga se registran aquí cuando se implemente `make data`.
