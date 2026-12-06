"""Turn raw transactions into spending figures.

Rules:
* Spending comes from rows whose Type is "Sale".
* A credit row (Type "Payment" or "Return") whose amount exactly matches an
  earlier Sale cancels that Sale, so neither counts. Each Sale can only be
  cancelled once, and a credit is paired with the closest Sale on or before
  its date.
* A "Payment" that matches no Sale is treated as a bill payment and ignored.
* A "Return" that matches no Sale still lowers spending in the year it
  happened, since money came back for something bought earlier.
"""

from __future__ import annotations

import pandas as pd

SALE = "sale"
CREDIT_TYPES = {"payment", "return"}


def _cents(amount: float) -> int:
    return int(round(abs(float(amount)) * 100))


def match_credits_to_sales(transactions: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of the transactions with two extra columns.

    status: "spend", "cancelled sale", "cancelling credit",
            "unmatched return", "ignored payment" or "other".
    matched_id: for a paired row, the id of the row it was paired with.
    """
    df = transactions.copy()
    df["_type"] = df["type"].astype(str).str.strip().str.lower()
    df["_date"] = pd.to_datetime(df["transaction_date"])
    df["status"] = "other"
    df.loc[df["_type"] == SALE, "status"] = "spend"
    df["matched_id"] = ""

    # Open sales, grouped by card and amount in cents, ready for pairing.
    sales = df[df["_type"] == SALE]
    open_sales: dict[tuple[str, int], list[int]] = {}
    for idx in sales.sort_values("_date").index:
        key = (df.at[idx, "source"], _cents(df.at[idx, "amount"]))
        open_sales.setdefault(key, []).append(idx)

    credits = df[df["_type"].isin(CREDIT_TYPES)].sort_values("_date")
    for cidx in credits.index:
        key = (df.at[cidx, "source"], _cents(df.at[cidx, "amount"]))
        candidates = open_sales.get(key, [])
        credit_date = df.at[cidx, "_date"]
        earlier = [s for s in candidates if df.at[s, "_date"] <= credit_date]
        if earlier:
            sidx = earlier[-1]  # closest sale on or before the credit
            candidates.remove(sidx)
            df.at[sidx, "status"] = "cancelled sale"
            df.at[sidx, "matched_id"] = df.at[cidx, "id"]
            df.at[cidx, "status"] = "cancelling credit"
            df.at[cidx, "matched_id"] = df.at[sidx, "id"]
        elif df.at[cidx, "_type"] == "return":
            df.at[cidx, "status"] = "unmatched return"
        else:
            df.at[cidx, "status"] = "ignored payment"

    return df.drop(columns=["_type", "_date"])


def spending_rows(transactions: pd.DataFrame) -> pd.DataFrame:
    """Rows that count toward spending, with a positive `spent` column."""
    df = match_credits_to_sales(transactions)
    counted = df[df["status"].isin(["spend", "unmatched return"])].copy()
    # Sales are negative on the statement, so flip the sign: purchases are
    # positive spending, an unmatched return is negative spending.
    counted["spent"] = -counted["amount"]
    return counted


def spending_by_year(transactions: pd.DataFrame) -> pd.DataFrame:
    """Total spending per calendar year, by transaction date."""
    rows = spending_rows(transactions)
    if rows.empty:
        return pd.DataFrame(columns=["year", "spent"])
    rows["year"] = pd.to_datetime(rows["transaction_date"]).dt.year
    out = rows.groupby("year", as_index=False)["spent"].sum()
    out["spent"] = out["spent"].round(2)
    return out.sort_values("year")


def spending_by_month(transactions: pd.DataFrame) -> pd.DataFrame:
    """Total spending per month, labelled like "2024 January" (the Date Character)."""
    rows = spending_rows(transactions)
    if rows.empty:
        return pd.DataFrame(columns=["month", "date_character", "spent"])
    dates = pd.to_datetime(rows["transaction_date"])
    rows["month"] = dates.dt.to_period("M").dt.to_timestamp()
    out = rows.groupby("month", as_index=False)["spent"].sum().sort_values("month")
    out["date_character"] = out["month"].dt.year.astype(str) + " " + out["month"].dt.month_name()
    out["spent"] = out["spent"].round(2)
    return out[["month", "date_character", "spent"]].reset_index(drop=True)
