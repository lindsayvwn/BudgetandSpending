"""Companies (cards and bank accounts) you can upload statements for.

Each company has a name, shown in the Company column, and a file layout that
says how to read its CSV. Amazon and Bank Account are built in. Ones you add
are saved in data/companies.json, so they stay off GitHub.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import IO

import pandas as pd

from .importers import AMAZON_SOURCE, BANK_SOURCE, _make_ids, read_amazon_csv, read_bank_csv, read_savings_csv

AMAZON_LAYOUT = "Card: Transaction Date, Description, Type, Amount (like Amazon/Chase)"
BANK_LAYOUT = "Bank: Post Date, Description, Debit, Credit (like Bank Account)"
SIGNED_BANK_LAYOUT = "Bank: Date, Description, Type, Amount, Current balance (one signed Amount)"
LAYOUTS = {AMAZON_LAYOUT: read_amazon_csv, BANK_LAYOUT: read_bank_csv, SIGNED_BANK_LAYOUT: read_savings_csv}
DETECT = "Detect from the file"
BUILT_IN = [{"name": AMAZON_SOURCE, "layout": AMAZON_LAYOUT}, {"name": BANK_SOURCE, "layout": BANK_LAYOUT}]


def companies_path(raw_path: Path) -> Path:
    return Path(raw_path).parent / "companies.json"


def load_companies(path: Path) -> list[dict]:
    """Built-in companies, then the ones you added."""
    path = Path(path)
    saved = json.loads(path.read_text(encoding="utf-8") or "[]") if path.exists() else []
    known = {c["name"].lower() for c in BUILT_IN}
    extra = [
        {"name": str(c["name"]).strip(), "layout": c["layout"] if c.get("layout") in LAYOUTS else BANK_LAYOUT}
        for c in saved
        if isinstance(c, dict) and str(c.get("name", "")).strip() and str(c["name"]).strip().lower() not in known
    ]
    return BUILT_IN + extra


def add_company(path: Path, name: str, layout: str) -> list[dict]:
    """Save a new company (no-op if the name exists, ignoring case). Returns all companies."""
    name = name.strip()
    companies = load_companies(path)
    if not name or name.lower() in {c["name"].lower() for c in companies}:
        return companies
    extra = [c for c in companies if c not in BUILT_IN] + [{"name": name, "layout": layout}]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(extra, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return load_companies(path)


def detect_layout(file: str | IO) -> str | None:
    """Guess the layout from the CSV's header row, or None if neither fits."""
    if hasattr(file, "seek"):
        file.seek(0)
    header = pd.read_csv(file, nrows=0)
    if hasattr(file, "seek"):
        file.seek(0)
    cols = {str(c).strip() for c in header.columns}
    if {"Debit", "Credit"} <= cols:
        return BANK_LAYOUT
    # Checked before the card layout, which also has Type and Amount.
    if "Current balance" in cols or ({"Date", "Amount"} <= cols and "Transaction Date" not in cols):
        return SIGNED_BANK_LAYOUT
    if {"Type", "Amount"} <= cols:
        return AMAZON_LAYOUT
    return None


def read_statement(file: str | IO, name: str, layout: str) -> tuple[pd.DataFrame, str]:
    """Read a statement and label its rows with the company name.

    With layout DETECT the layout is guessed from the header. Returns the rows
    and the layout used.
    """
    if layout == DETECT:
        layout = detect_layout(file)
        if layout is None:
            raise ValueError(
                "Couldn't tell what kind of file this is. It needs Debit and Credit columns (bank), "
                "Date and Amount columns (bank with one Amount) or Transaction Date, Type and Amount columns (card). Pick the layout yourself to see which columns are missing."
            )
    rows = LAYOUTS[layout](file)
    rows["source"] = name.strip()
    rows["id"] = _make_ids(rows)
    return rows, layout
