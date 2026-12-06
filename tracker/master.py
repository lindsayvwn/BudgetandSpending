"""The master file: one CSV holding every transaction from every card."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .importers import MASTER_COLUMNS

DEFAULT_MASTER_PATH = Path(__file__).resolve().parent.parent / "data" / "master_transactions.csv"


def load_master(path: Path = DEFAULT_MASTER_PATH) -> pd.DataFrame:
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=MASTER_COLUMNS)
    df = pd.read_csv(path, dtype={"id": str}, keep_default_na=False)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"]).dt.date
    df["post_date"] = pd.to_datetime(df["post_date"].replace("", None)).dt.date
    df["amount"] = pd.to_numeric(df["amount"])
    return df[MASTER_COLUMNS]


def add_to_master(new_rows: pd.DataFrame, path: Path = DEFAULT_MASTER_PATH) -> tuple[int, int]:
    """Append rows to the master file, skipping any already there.

    Returns (rows added, rows skipped as duplicates).
    """
    path = Path(path)
    master = load_master(path)
    fresh = new_rows[~new_rows["id"].isin(set(master["id"]))]
    combined = pd.concat([master, fresh], ignore_index=True) if len(master) else fresh.copy()
    combined = combined.sort_values(["transaction_date", "source"], ascending=[False, True])
    path.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(path, index=False)
    return len(fresh), len(new_rows) - len(fresh)
