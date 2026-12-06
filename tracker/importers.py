"""Read a card or bank CSV export and convert it to one shared layout.

Every importer returns a DataFrame with the columns in RAW_COLUMNS.
Amounts are signed: money going out (purchases, debits) is negative and
money coming in (payments, returns, deposits) is positive.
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
    "balance",
    "classification",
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
BANK_SOURCE = "Bank Account"


def _make_ids(df: pd.DataFrame) -> pd.Series:
    """Build a stable id for each row so re-importing a file adds no duplicates.

    Two genuinely identical purchases on the same day are kept apart by
    counting how many times that exact row has appeared so far in the file.
    """
    key_cols = ["source", "transaction_date", "post_date", "description", "type", "amount"]
    keys = df[key_cols].astype(str).agg("|".join, axis=1)
    occurrence = keys.groupby(keys).cumcount().astype(str)
    return (keys + "|" + occurrence).map(lambda k: hashlib.sha1(k.encode()).hexdigest()[:16])


def _to_number(values: pd.Series) -> pd.Series:
    """Turn text like "$1,234.50" into numbers; blanks become 0."""
    cleaned = values.astype(str).str.strip().str.replace(",", "").str.replace("$", "")
    return pd.to_numeric(cleaned.replace("", "0"))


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
    df["balance"] = ""
    df["classification"] = ""
    df["source"] = AMAZON_SOURCE
    df["id"] = _make_ids(df)
    return df[RAW_COLUMNS]


def read_bank_csv(file: str | IO) -> pd.DataFrame:
    """Read a bank account CSV export.

    Expected columns: Account Number, Post Date, Check, Description, Debit,
    Credit, Status, Balance, Classification. Debit is money out, Credit is
    money in; both are written as positive numbers in the file.
    """
    raw = pd.read_csv(file, dtype=str, keep_default_na=False)
    raw.columns = [c.strip() for c in raw.columns]

    missing = [c for c in ("Post Date", "Description", "Debit", "Credit") if c not in raw.columns]
    if missing:
        raise ValueError(
            "This doesn't look like a bank account CSV. Missing column(s): " + ", ".join(missing)
        )

    def col(name: str) -> pd.Series:
        return raw[name].astype(str).str.strip() if name in raw.columns else pd.Series("", index=raw.index)

    post_date = pd.to_datetime(col("Post Date"), format="mixed").dt.date
    df = pd.DataFrame(
        {
            # The bank file only has a Post Date, so it is also the transaction date.
            "transaction_date": post_date,
            "post_date": post_date,
            "description": col("Description"),
            "category": "",
            "type": "",
            "amount": (_to_number(col("Credit")).abs() - _to_number(col("Debit")).abs()).round(2),
            "memo": "",
            "balance": col("Balance").str.replace(",", "").str.replace("$", ""),
            "classification": col("Classification"),
        }
    )
    df["source"] = BANK_SOURCE
    df["id"] = _make_ids(df)
    return df[RAW_COLUMNS]


def read_savings_csv(file: str | IO) -> pd.DataFrame:
    """Read a bank export with one signed Amount column.

    Expected columns: Date, Description, Type, Amount, Current balance, Status.
    Amount is already negative for money out. The bank's Type (WITHDRAWAL,
    INTEREST_EARNED, DIRECT_DEPOSIT) goes in Classification, like the other
    bank file's Classification, and the row's own type stays blank so it is
    treated as a bank row (every row kept) rather than a card Sale.
    """
    raw = pd.read_csv(file, dtype=str, keep_default_na=False)
    raw.columns = [c.strip() for c in raw.columns]

    missing = [c for c in ("Date", "Description", "Amount") if c not in raw.columns]
    if missing:
        raise ValueError(
            "This doesn't look like a Date / Amount bank CSV. Missing column(s): " + ", ".join(missing)
        )

    def col(name: str) -> pd.Series:
        return raw[name].astype(str).str.strip() if name in raw.columns else pd.Series("", index=raw.index)

    date = pd.to_datetime(col("Date"), format="mixed").dt.date
    df = pd.DataFrame(
        {
            "transaction_date": date,
            "post_date": date,
            "description": col("Description"),
            "category": "",
            "type": "",
            "amount": _to_number(col("Amount")).round(2),
            "memo": "",
            "balance": col("Current balance").str.replace(",", "").str.replace("$", ""),
            "classification": col("Type"),
        }
    )
    df["source"] = BANK_SOURCE
    df["id"] = _make_ids(df)
    return df[RAW_COLUMNS]


# Company name shown in the app -> reader. Add new cards and banks here as they come.
IMPORTERS = {
    AMAZON_SOURCE: read_amazon_csv,
    BANK_SOURCE: read_bank_csv,
}
