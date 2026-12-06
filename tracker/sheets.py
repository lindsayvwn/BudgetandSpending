"""Split the master sheet into tabs, and filter it.

Tabs, checked in this order:

* Credit Card Payments: Classification starts with "CREDIT_CA" (covers
  CREDIT_CARD_PAYMENT and shortened forms like CREDIT_CAD_PAYM).
* Income: Classification is PAYCHECK, or Category is Paycheck.
* Expenditure: every other row.
* Master: all rows.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

EXPENDITURE = "Expenditure"
INCOME = "Income"
CARD_PAYMENTS = "Credit Card Payments"
MASTER = "Master"
SHEET_TABS = [EXPENDITURE, INCOME, CARD_PAYMENTS, MASTER]

_SEARCH_COLUMNS = ["Description", "Company", "Category", "Notes", "Merchant", "Classification", "Rule"]


def sheet_of(master: pd.DataFrame) -> pd.Series:
    """Which tab (other than Master) each row belongs to."""
    classification = master["Classification"].fillna("").astype(str).str.strip().str.upper()
    category = master["Category"].fillna("").astype(str).str.strip().str.lower()
    sheet = pd.Series(EXPENDITURE, index=master.index, dtype=object)
    sheet[(classification == "PAYCHECK") | (category == "paycheck")] = INCOME
    sheet[classification.str.startswith("CREDIT_CA")] = CARD_PAYMENTS
    return sheet


def rows_for_tab(master: pd.DataFrame, tab: str) -> pd.DataFrame:
    if tab == MASTER:
        return master
    return master[sheet_of(master) == tab]


def filter_master(
    master: pd.DataFrame,
    search: str = "",
    companies: list[str] | None = None,
    categories: list[str] | None = None,
    start: date | None = None,
    end: date | None = None,
    min_amount: float | None = None,
    max_amount: float | None = None,
) -> pd.DataFrame:
    """Rows matching every filter given. Search looks in the text columns and the amounts."""
    keep = pd.Series(True, index=master.index)
    words = [w.lower() for w in str(search or "").split()]
    if words:
        columns = [c for c in _SEARCH_COLUMNS if c in master.columns]
        text = master[columns].fillna("").astype(str).agg(" ".join, axis=1)
        for col in ("Outgoing", "Incoming"):
            text += " " + master[col].map(lambda v: "" if pd.isna(v) else f"{v:.2f}")
        text = text.str.lower()
        for word in words:
            keep &= text.str.contains(word, regex=False)
    if companies:
        keep &= master["Company"].isin(companies)
    if categories:
        keep &= master["Category"].fillna("").replace("", "(blank)").isin(categories)
    dates = pd.to_datetime(master["Date"])
    if start:
        keep &= dates >= pd.Timestamp(start)
    if end:
        keep &= dates <= pd.Timestamp(end)
    amount = master["Outgoing"].fillna(master["Incoming"])
    if min_amount is not None:
        keep &= amount >= min_amount
    if max_amount is not None:
        keep &= amount <= max_amount
    return master[keep]


def merge_edits(original: pd.DataFrame, edited_tabs: list[pd.DataFrame], columns=("Category", "Notes")) -> pd.DataFrame:
    """Apply the cells changed in any tab's editor to a copy of the original sheet."""
    merged = original.copy()
    for edited in edited_tabs:
        ids = [i for i in edited.index if i in merged.index]
        for col in columns:
            before = original.loc[ids, col].fillna("").astype(str)
            after = edited.loc[ids, col].fillna("").astype(str)
            changed = before != after
            merged.loc[changed[changed].index, col] = after[changed]
    return merged
