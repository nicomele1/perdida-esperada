PY ?= .venv/bin/python
PIP ?= .venv/bin/pip

.PHONY: setup data test lint format train validate report notebook clean

setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev,data,notebook]"

data:
	$(PY) -m perdida_esperada.ingest

lint:
	$(PY) -m ruff check .
	$(PY) -m ruff format --check .

format:
	$(PY) -m ruff format .
	$(PY) -m ruff check --fix .

test:
	$(PY) -m pytest

train:
	@echo "Pendiente: fase 3 (PD a 12 meses)." && exit 1

validate:
	@echo "Pendiente: fase 5 (validación)." && exit 1

report:
	@echo "Pendiente: fase 6 (presentación)." && exit 1

notebook:
	@echo "Pendiente: fase 6 (notebook generado)." && exit 1

clean:
	rm -rf data/interim/* data/processed/*.duckdb .pytest_cache .ruff_cache
