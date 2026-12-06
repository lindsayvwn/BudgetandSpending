"""Read a card's CSV export and convert it to one shared layout.

Every importer returns a DataFrame with the columns in RAW_COLUMNS.
Amounts keep the card's sign convention: purchases are negative, credits
(payments and returns) are positive.
"""

from __future__ import annotations

import hashlib
from typing import IO

import pandas as pd

RAW_COLUMNS = [
    "id",
    "source",
    "transaction_date",
    "post_date",
    "description",
    "category",
    "type",
    "amount",
    "memo",
]

AMAZON_COLUMNS = {
    "Transaction Date": "transaction_date",
    "Post Date": "post_date",
    "Description": "description",
    "Category": "category",
    "Type": "type",
    "Amount": "amount",
    "Memo": "memo",
}

AMAZON_SOURCE = "Amazon"  # also fills the Company column


def _make_ids(df: pd.DataFrame) -> pd.Series:
    """Build a stable id for each row so re-importing a file adds no duplicates.

    Two genuinely identical purchases on the same day are kept apart by
    counting how many times that exact row has appeared so far in the file.
    """
    key_cols = ["source", "transaction_date", "post_date", "description", "type", "amount"]
    keys = df[key_cols].astype(str).agg("|".join, axis=1)
    occurrence = keys.groupby(keys).cumcount().astype(str)
    return (keys + "|" + occurrence).map(lambda k: hashlib.sha1(k.encode()).hexdigest()[:16])


def read_amazon_csv(file: str | IO) -> pd.DataFrame:
    """Read an Amazon credit card (Chase) CSV export."""
    raw = pd.read_csv(file, dtype=str, keep_default_na=False)
    raw.columns = [c.strip() for c in raw.columns]

    missing = [c for c in ("Transaction Date", "Description", "Type", "Amount") if c not in raw.columns]
    if missing:
        raise ValueError(
            "This doesn't look like an Amazon card CSV. Missing column(s): " + ", ".join(missing)
        )

    df = pd.DataFrame({new: raw[old] if old in raw.columns else "" for old, new in AMAZON_COLUMNS.items()})
    for col in ("description", "category", "type", "memo"):
        df[col] = df[col].astype(str).str.strip()
    df["transaction_date"] = pd.to_datetime(df["transaction_date"], format="mixed").dt.date
    df["post_date"] = pd.to_datetime(df["post_date"].replace("", None), format="mixed").dt.date
    df["amount"] = pd.to_numeric(df["amount"].str.replace(",", "").str.replace("$", ""))
    df["source"] = AMAZON_SOURCE
    df["id"] = _make_ids(df)
    return df[RAW_COLUMNS]


# Company name shown in the app -> reader. Add new cards here as they come.
IMPORTERS = {
    AMAZON_SOURCE: read_amazon_csv,
}
