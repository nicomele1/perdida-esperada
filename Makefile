PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: setup data explore test lint format train validate report notebook clean

setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev,notebook]"

# Ingest every sample zip in data/raw/freddie, download macro and benchmark data, then run the
# quality checks. Use `make data DELETE_ZIPS=1` to remove each zip once its Parquet and SHA-256
# are written (needs pdftotext from poppler-utils for the benchmark PDFs).
data:
	$(PY) -m perdida_esperada.ingest $(if $(DELETE_ZIPS),--delete-zips,)
	$(PY) -m perdida_esperada.quality

# Exploration figures (phase 2): only data before the holdout period.
explore:
	$(PY) -c "from perdida_esperada.features import build_december_snapshots; build_december_snapshots()"
	$(PY) -m perdida_esperada.explore

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

format:
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

test:
	$(PY) -m pytest

data/processed/pd12_dataset.parquet:
	$(PY) -c "from perdida_esperada import features as f; f.build_model_dataset()"

data/processed/loan_events.parquet:
	$(PY) -c "from perdida_esperada import survival as s; s.build_loan_events()"

train: data/processed/pd12_dataset.parquet data/processed/loan_events.parquet
	$(PY) -m perdida_esperada.pd_model
	$(PY) -m perdida_esperada.survival
	$(PY) -m perdida_esperada.lgd

validate:
	@echo "Pendiente: fase 5 (validación)." && exit 1

report:
	@echo "Pendiente: fase 6 (presentación)." && exit 1

notebook:
	@echo "Pendiente: fase 6 (notebook generado)." && exit 1

clean:
	rm -rf data/interim/* data/processed/*.duckdb .pytest_cache .ruff_cache
