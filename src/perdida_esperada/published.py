"""Published benchmark: Freddie Mac single-family serious delinquency rate (Monthly Volume Summary).

Freddie Mac defines it as the share of single-family loans, by count, three or more monthly
payments past due or in foreclosure at period end. Each December summary (Table 6) has a row for
December of the previous year; its single-family total is the second-to-last percentage of that
row (the last one is multifamily). Text is extracted with ``pdftotext -layout`` (poppler-utils).

The benchmark covers Freddie Mac's whole single-family book, not only the loans of the
Single-Family Loan-Level Dataset, so it is an order-of-magnitude check, not an exact match.
"""

from __future__ import annotations

import re
import subprocess
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from perdida_esperada.config import ROOT

RAW_DIR = ROOT / "data" / "raw" / "published"
OUT_PATH = ROOT / "data" / "processed" / "published_serious_delinquency.csv"
URL = "https://www.freddiemac.com/investors/financials/pdf/12{yy:02d}mvs.pdf"
FIRST_SUMMARY_YEAR, LAST_SUMMARY_YEAR = 2013, 2025
USER_AGENT = "Mozilla/5.0 (compatible; perdida-esperada research code)"
PCT = re.compile(r"(-?\d+\.\d+)%")


def parse_december_rate(text: str, year: int) -> float:
    """Single-family serious delinquency rate (percent) for December of ``year``.

    Looks for the line that starts with ``Dec <year>`` after the ``TABLE 6`` heading.
    """
    start = text.find("TABLE 6")
    if start < 0:
        raise ValueError("TABLE 6 not found")
    for line in text[start:].splitlines():
        if line.strip().startswith(f"Dec {year}"):
            values = [float(v) for v in PCT.findall(line)]
            if len(values) < 2:
                raise ValueError(f"Too few percentages in row: {line!r}")
            return values[-2]
    raise ValueError(f"No 'Dec {year}' row in TABLE 6")


def fetch_all(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Download the December summaries, parse them and return one row per December."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    rows = []
    for summary_year in range(FIRST_SUMMARY_YEAR, LAST_SUMMARY_YEAR + 1):
        url = URL.format(yy=summary_year % 100)
        pdf = raw_dir / Path(url).name
        if not pdf.exists():
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as resp:
                pdf.write_bytes(resp.read())
        text = subprocess.run(
            ["pdftotext", "-layout", str(pdf), "-"], check=True, capture_output=True, text=True
        ).stdout
        year = summary_year - 1
        rows.append(
            {
                "year": year,
                "month": 12,
                "serious_delinquency_pct": parse_december_rate(text, year),
                "source": url,
                "retrieved": stamp,
            }
        )
    return pd.DataFrame(rows)
