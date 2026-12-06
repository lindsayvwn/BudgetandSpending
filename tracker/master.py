"""Storage for transactions.

Two files live in the data/ folder:

* raw_transactions.csv keeps every row from every statement exactly as
  imported, plus your edits (category override and notes). It is the source
  of truth: duplicates are checked here and returns are matched here.
* master_transactions.csv is the tidy spending sheet with the columns
  Date, Date Character, Company, Spent, Remuneration, Category, Merchant,
  Notes. It is rebuilt from the raw file after every upload or edit, so make
  category and note changes in the app rather than in the CSV itself.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .importers import RAW_COLUMNS
from .spending import spending_rows

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_RAW_PATH = DATA_DIR / "raw_transactions.csv"
DEFAULT_MASTER_PATH = DATA_DIR / "master_transactions.csv"

EDIT_COLUMNS = ["category_override", "notes"]
STORE_COLUMNS = RAW_COLUMNS + EDIT_COLUMNS

MASTER_COLUMNS = [
    "Date",
    "Date Character",
    "Company",
    "Spent",
    "Remuneration",
    "Category",
    "Merchant",
    "Notes",
]

# Company names used by earlier versions of the app.
_OLD_SOURCE_NAMES = {"Amazon card": "Amazon"}


def _read_store_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in STORE_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df["source"] = df["source"].replace(_OLD_SOURCE_NAMES)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"]).dt.date
    df["post_date"] = pd.to_datetime(df["post_date"].replace("", None)).dt.date
    df["amount"] = pd.to_numeric(df["amount"])
    return df[STORE_COLUMNS]


def load_raw(raw_path: Path = DEFAULT_RAW_PATH, master_path: Path = DEFAULT_MASTER_PATH) -> pd.DataFrame:
    raw_path, master_path = Path(raw_path), Path(master_path)
    if raw_path.exists():
        return _read_store_csv(raw_path)
    # The first version of the app kept raw rows in master_transactions.csv.
    if master_path.exists():
        old = pd.read_csv(master_path, nrows=0)
        if "id" in old.columns:
            return _read_store_csv(master_path)
    return pd.DataFrame(columns=STORE_COLUMNS)


def build_master(raw: pd.DataFrame) -> pd.DataFrame:
    """Build the spending sheet. The index is each row's id, for saving edits."""
    rows = spending_rows(raw)
    dates = pd.to_datetime(rows["transaction_date"])
    override = rows["category_override"].fillna("").astype(str).str.strip()
    master = pd.DataFrame(
        {
            "Date": rows["transaction_date"],
            "Date Character": dates.dt.year.astype(str) + " " + dates.dt.month_name(),
            "Company": rows["source"],
            "Spent": rows["amount"],
            "Remuneration": "",
            "Category": override.where(override != "", rows["category"]),
            "Merchant": "",
            "Notes": rows["notes"].fillna(""),
        }
    )
    master.index = rows["id"].values
    master.index.name = "id"
    return master.sort_values("Date", ascending=False, kind="stable")[MASTER_COLUMNS]


def _save(raw: pd.DataFrame, raw_path: Path, master_path: Path) -> None:
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw.sort_values(["transaction_date", "source"], ascending=[False, True]).to_csv(raw_path, index=False)
    build_master(raw).to_csv(master_path, index=False)


def add_to_master(
    new_rows: pd.DataFrame,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
) -> tuple[int, int]:
    """Add a statement's rows, skipping any already stored.

    Returns (rows added, rows skipped as duplicates).
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path)
    fresh = new_rows[~new_rows["id"].isin(set(raw["id"]))].copy()
    for col in EDIT_COLUMNS:
        fresh[col] = ""
    combined = pd.concat([raw, fresh], ignore_index=True) if len(raw) else fresh[STORE_COLUMNS]
    _save(combined, raw_path, master_path)
    return len(fresh), len(new_rows) - len(fresh)


def save_edits(
    edited_master: pd.DataFrame,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
) -> None:
    """Store Category and Notes changes made to the spending sheet.

    `edited_master` is a build_master() result (indexed by id) after edits.
    A Category equal to the statement's own category clears the override.
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path).set_index("id")
    ids = [i for i in edited_master.index if i in raw.index]
    edits = edited_master.loc[ids]
    category = edits["Category"].fillna("").astype(str).str.strip()
    statement_category = raw.loc[ids, "category"].astype(str)
    raw.loc[ids, "category_override"] = category.where(category != statement_category, "").values
    raw.loc[ids, "notes"] = edits["Notes"].fillna("").astype(str).values
    _save(raw.reset_index()[STORE_COLUMNS], raw_path, master_path)
