"""Macro series from their original public-domain sources, with the date each value was known.

- Unemployment rate, seasonally adjusted (BLS series LNS14000000), from the BLS public API v1.
- FHFA house price index: purchase-only monthly SA for the USA, and all-transactions quarterly
  NSA by state, from ``hpi_master.csv``.

FRED is not used: its terms forbid storing its content and using it to train models
(see docs/decisions.md). Each value gets an ``available_date``: the last day of the month in
which it was published, using the fixed publication lags in ``config/assumptions.yaml``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import urllib.request
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from perdida_esperada.config import ROOT, load_assumptions, value

RAW_DIR = ROOT / "data" / "raw" / "macro"
OUT_DIR = ROOT / "data" / "processed" / "macro"
BLS_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_SERIES = "LNS14000000"
FHFA_URL = "https://www.fhfa.gov/hpi/download/monthly/hpi_master.csv"
USER_AGENT = "perdida-esperada/0.1 (research code)"
BLS_MAX_YEARS = 10  # BLS API v1 limit per request


def month_end(year: int, month: int) -> date:
    """Last calendar day of a month."""
    return (pd.Timestamp(year=year, month=month, day=1) + pd.offsets.MonthEnd(0)).date()


def available_date(year: int, month: int, lag_months: int) -> date:
    """Last day of the month in which data for ``year-month`` is published."""
    shifted = pd.Timestamp(year=year, month=month, day=1) + pd.DateOffset(months=lag_months)
    return month_end(shifted.year, shifted.month)


def parse_bls(payload: dict, lag_months: int) -> pd.DataFrame:
    """Tidy one or more BLS API responses into ``ref_month, value, available_date``."""
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS request failed: {payload.get('status')} {payload.get('message')}")
    rows = []
    for series in payload["Results"]["series"]:
        for obs in series["data"]:
            if not obs["period"].startswith("M") or obs["period"] == "M13":
                continue
            year, month = int(obs["year"]), int(obs["period"][1:])
            try:
                val = float(obs["value"])
            except ValueError:  # e.g. "-" when a month was not collected
                continue
            rows.append(
                {
                    "ref_month": month_end(year, month),
                    "unemployment_rate": val,
                    "available_date": available_date(year, month, lag_months),
                }
            )
    return pd.DataFrame(rows)


def parse_fhfa(path: Path, monthly_lag: int, quarterly_lag: int) -> dict[str, pd.DataFrame]:
    """Extract the USA monthly purchase-only SA index and the state quarterly index."""
    usa, states = [], []
    with path.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["hpi_type"] != "traditional":
                continue
            year, period = int(r["yr"]), int(r["period"])
            if (
                r["hpi_flavor"] == "purchase-only"
                and r["frequency"] == "monthly"
                and r["place_id"] == "USA"
                and r["index_sa"]
            ):
                usa.append(
                    {
                        "ref_month": month_end(year, period),
                        "hpi_usa_sa": float(r["index_sa"]),
                        "available_date": available_date(year, period, monthly_lag),
                    }
                )
            elif (
                r["hpi_flavor"] == "all-transactions"
                and r["frequency"] == "quarterly"
                and r["level"] == "State"
                and r["index_nsa"]
            ):
                last_month = 3 * period
                states.append(
                    {
                        "state": r["place_id"],
                        "ref_quarter_end": month_end(year, last_month),
                        "hpi_state_nsa": float(r["index_nsa"]),
                        "available_date": available_date(year, last_month, quarterly_lag),
                    }
                )
    return {"hpi_usa_monthly": pd.DataFrame(usa), "hpi_state_quarterly": pd.DataFrame(states)}


def _post_json(url: str, body: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def _download(url: str, target: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp, target.open("wb") as fh:
        while block := resp.read(1 << 20):
            fh.write(block)


def fetch_all(raw_dir: Path = RAW_DIR, out_dir: Path = OUT_DIR) -> None:
    """Download BLS and FHFA data, keep the raw files and write tidy CSVs with a manifest."""
    tree = load_assumptions()
    first = value(tree, "macro.first_year")
    last = date.today().year
    lags = {k: value(tree, f"macro.lag_{k}_months") for k in ("unemployment", "hpi_monthly")}
    lags["hpi_quarterly"] = value(tree, "macro.lag_hpi_quarterly_months")
    raw_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []

    frames = []
    for start in range(first, last + 1, BLS_MAX_YEARS):
        end = min(start + BLS_MAX_YEARS - 1, last)
        body = {"seriesid": [BLS_SERIES], "startyear": str(start), "endyear": str(end)}
        payload = _post_json(BLS_URL, body)
        raw = raw_dir / f"bls_{BLS_SERIES}_{start}_{end}.json"
        raw.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        manifest.append((raw.name, f"{BLS_URL} {json.dumps(body)}"))
        frames.append(parse_bls(payload, lags["unemployment"]))
    unemployment = pd.concat(frames).drop_duplicates("ref_month").sort_values("ref_month")
    unemployment.to_csv(out_dir / "unemployment.csv", index=False)

    hpi_raw = raw_dir / "fhfa_hpi_master.csv"
    _download(FHFA_URL, hpi_raw)
    manifest.append((hpi_raw.name, FHFA_URL))
    for name, frame in parse_fhfa(hpi_raw, lags["hpi_monthly"], lags["hpi_quarterly"]).items():
        frame.to_csv(out_dir / f"{name}.csv", index=False)

    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with (out_dir / "manifest.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["file", "source", "sha256", "downloaded_at"])
        for fname, source in manifest:
            digest = hashlib.sha256((raw_dir / fname).read_bytes()).hexdigest()
            writer.writerow([fname, source, digest, stamp])
    print(f"Macro: {len(unemployment)} months of unemployment, FHFA HPI saved in {out_dir}")
