"""Split the master sheet into tabs.

Tabs, checked in this order:

* Credit Card Payments: Classification starts with "CREDIT_CA" (covers
  CREDIT_CARD_PAYMENT and shortened forms like CREDIT_CAD_PAYM).
* Income: Classification is PAYCHECK, or Category is Paycheck.
* Expenditure: every other row.
* Master: all rows.
"""

from __future__ import annotations

import pandas as pd

EXPENDITURE = "Expenditure"
INCOME = "Income"
CARD_PAYMENTS = "Credit Card Payments"
MASTER = "Master"
SHEET_TABS = [EXPENDITURE, INCOME, CARD_PAYMENTS, MASTER]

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
