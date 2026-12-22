# Protocolo de validación

Este documento se escribió y se commiteó **antes de entrenar cualquier modelo**. Cambiarlo después de
ver resultados exige una entrada en `docs/decisions.md` con el motivo.

## 1. Población y unidad de observación

- Créditos a 30 años de la muestra de Freddie Mac (versión 48).
- Unidad: crédito en un **corte de diciembre**. Entra si en ese mes está activo, no está en
  incumplimiento (menos de 90 días de mora, sin REO) y ya empezó a pagar.
- Etiqueta: incumplimiento en los 12 meses siguientes al corte, con la definición de
  `config/assumptions.yaml`. El prepago o la censura dentro de la ventana cuentan como no incumplimiento
  (PD a 12 meses incondicional al prepago, como se usa en la etapa 1 de NIIF 9).

## 2. Variables y fecha de conocimiento

Todas usan solo información conocida en el corte:

| Variable | Origen | Conocida en el corte porque |
|---|---|---|
| FICO, LTV, DTI (con categoría "faltante"), tasa original, propósito, tipo de vivienda | Originación | Se fijan al originar |
| Edad del crédito | Fechas | Corte − primer pago + 1 |
| Meses de mora en el corte (0, 1 o 2) | Desempeño del mes del corte | Es el estado reportado ese mes |
| LTV actualizado | Saldo del corte y HPI estatal de la FHFA | Usa el último trimestre publicado a la fecha del corte (`available_date`) |

No se usan variables macro dentro del modelo de PD. El ciclo entra por el modelo satélite (fase 5).
Hay una prueba automática que verifica que cambiar los meses posteriores al corte no cambia las
variables.

## 3. Particiones (fuera de tiempo)

| Conjunto | Cortes de diciembre | Ventanas hasta | Uso |
|---|---|---|---|
| Entrenamiento | 1999–2012 | 2013-12 | Ajuste de bins, WoE y modelos |
| Parada temprana de M1 | 2013–2015 (dentro del periodo de entrenamiento) | 2016-12 | Solo para elegir el número de árboles de M1 |
| Validación fuera de tiempo | 2016–2020 | 2021-12 | Comparar M0 y M1. Se puede mirar varias veces |
| **Reservado** | 2022-12, 2023-12, 2024-12 y 2025-06 | 2026-06 | **Una sola vez, en la fase 5, con permiso** |

El corte de diciembre de 2021 no se usa: su ventana se cruza con el periodo reservado. M0 se ajusta con
los cortes de 1999 a 2015 una vez fijados los bins con 1999–2012. M1 se ajusta con 1999–2012 y usa
2013–2015 solo para la parada temprana. Los dos se evalúan sobre los mismos cortes de 2016 a 2020.

Nunca se usa una partición aleatoria como evaluación principal.

## 4. Modelos

- **M0 (referencia):** regresión logística sobre WoE de las variables de la sección 2, con bins fijos y
  revisados para que el WoE sea monótono donde el negocio lo espera (FICO, LTV, DTI, mora).
- **M1:** gradient boosting (`xgboost-cpu`) con las **mismas variables**, para que la comparación mida
  la clase de modelo y no el conjunto de variables. Hiperparámetros fijos y modestos, escritos en
  `config/assumptions.yaml` antes de entrenar; solo el número de árboles sale de la parada temprana.

## 5. Métricas

Sobre la validación fuera de tiempo, para cada modelo:
- Discriminación: AUC, Gini = 2·AUC − 1 y KS.
- Calibración: Brier, curva de confiabilidad por deciles de PD y PD media frente a tasa observada por
  corte.
- Incertidumbre: intervalos al 95 % por bootstrap (200 remuestreos de observaciones) y el intervalo de
  la **diferencia** M1 − M0 en el mismo remuestreo.
- Interpretación de M1: importancia por permutación (caída de AUC).
- Estabilidad: PSI del puntaje y de cada variable entre entrenamiento y validación.

## 6. Regla de decisión (fijada antes de ver resultados)

M1 reemplaza a M0 solo si se cumplen las dos condiciones:
1. La mejora de Gini en validación es de **al menos 2 puntos** (0,02) y el intervalo al 95 % de la
   diferencia no incluye el cero.
2. El Brier de M1 no es peor que el de M0.

Si no, se queda M0, que es más fácil de auditar y explicar. El umbral de 2 puntos es una decisión propia:
es el orden de magnitud a partir del cual un área de riesgo suele aceptar el costo de un modelo menos
transparente.

## 7. Prueba final

El periodo reservado se usa una sola vez, en la fase 5, después de fijar todos los modelos (PD, LGD,
EAD y satélite) y con permiso explícito. Sus resultados se reportan tal como salgan, aunque sean malos.
