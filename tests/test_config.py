"""Every assumption must carry value, unit and source."""

from __future__ import annotations

from pathlib import Path

import pytest

from perdida_esperada.config import iter_assumptions, load_assumptions, value


def test_all_assumptions_documented() -> None:
    leaves = iter_assumptions(load_assumptions())
    assert leaves
    for name, leaf in leaves:
        assert str(leaf["unit"]).strip(), name
        assert str(leaf["source"]).strip(), name


def test_value_lookup() -> None:
    tree = load_assumptions()
    assert value(tree, "definitions.default_days_past_due") == 90
    assert value(tree, "definitions.pd_horizon_months") == 12


def test_holdout_after_reporting_window() -> None:
    tree = load_assumptions()
    first = value(tree, "validation.holdout_first_snapshot")
    last = value(tree, "validation.holdout_last_snapshot")
    assert last == value(tree, "portfolio.reporting_date")
    assert first < last


def test_default_and_prepayment_codes_disjoint() -> None:
    tree = load_assumptions()
    groups = [
        set(value(tree, f"definitions.{k}_zero_balance_codes"))
        for k in ("default", "prepayment", "censoring")
    ]
    assert sum(len(g) for g in groups) == len(set().union(*groups))


def test_missing_source_rejected(tmp_path: Path) -> None:
    path = tmp_path / "a.yaml"
    path.write_text("group:\n  x:\n    value: 1\n    unit: pct\n", encoding="utf-8")
    with pytest.raises(ValueError, match="source"):
        load_assumptions(path)


def test_empty_source_rejected(tmp_path: Path) -> None:
    path = tmp_path / "a.yaml"
    path.write_text("x:\n  value: 1\n  unit: pct\n  source: ' '\n", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        load_assumptions(path)


def test_non_leaf_lookup_rejected() -> None:
    with pytest.raises(KeyError):
        value(load_assumptions(), "definitions")
