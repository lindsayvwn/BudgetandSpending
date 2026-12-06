"""Figures for the Insights page, worked out from the master sheet.

Spending comes from the Expenditure tab: each row's Outgoing, less any
Incoming on a card row (a refund or return). Money coming into the bank on
the Expenditure tab (transfers, Venmo and the like) is not a refund, so it
doesn't lower spending. Credit card payments are on their own tab and are
left out, so nothing is counted twice.

Paychecks come from the Income tab (Classification PAYCHECK or Category
Paycheck): each row's Incoming.
"""

from __future__ import annotations

import pandas as pd

from .sheets import EXPENDITURE, INCOME, sheet_of

UNCATEGORIZED = "Uncategorized"
ALL_TIME = "All Time"


def _money(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0.0)


def _with_dates(df: pd.DataFrame) -> pd.DataFrame:
    df["date"] = pd.to_datetime(df["Date"])
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    return df


def spending_rows(master: pd.DataFrame) -> pd.DataFrame:
    """Expenditure rows with a `spent` column (positive = money spent, negative = refund)."""
    rows = master[sheet_of(master) == EXPENDITURE].copy()
    is_card = rows["Classification"].fillna("").astype(str).str.strip() == ""
    rows["spent"] = _money(rows["Outgoing"]) - _money(rows["Incoming"]).where(is_card, 0.0)
    rows = rows[rows["spent"] != 0]
    category = rows["Category"].fillna("").astype(str).str.strip()
    rows["category"] = category.where(category != "", UNCATEGORIZED)
    merchant = rows["Merchant"].fillna("").astype(str).str.strip()
    rows["merchant"] = merchant.where(merchant != "", rows["Description"].fillna("").astype(str).str.strip())
    return _with_dates(rows)


def paycheck_rows(master: pd.DataFrame) -> pd.DataFrame:
    """Income-tab rows with money coming in, as `amount`, oldest first."""
    rows = master[sheet_of(master) == INCOME].copy()
    rows["amount"] = _money(rows["Incoming"])
    rows = rows[rows["amount"] > 0]
    return _with_dates(rows).sort_values("date", kind="stable")


def years_in(*frames: pd.DataFrame) -> list[int]:
    """Every year with data in any of the frames, newest first."""
    years: set[int] = set()
    for df in frames:
        if len(df):
            years.update(int(y) for y in df["year"].unique())
    return sorted(years, reverse=True)


def in_year(df: pd.DataFrame, year: int | None) -> pd.DataFrame:
    return df if year is None else df[df["year"] == year]


def months_covered(df: pd.DataFrame, year: int | None = None, today: pd.Timestamp | None = None) -> int:
    """How many months the figures cover, for monthly averages.

    All time: from the first month with data to the last. One year: January to
    December, or to the last month with data when the year isn't over yet.
    """
    if df.empty:
        return 0
    first, last = df["month"].min(), df["month"].max()
    if year is not None:
        today = today or pd.Timestamp.today()
        first = pd.Timestamp(year=year, month=1, day=1)
        if year < today.year:
            last = pd.Timestamp(year=year, month=12, day=1)
        elif year == today.year:
            last = max(last, pd.Timestamp(year=year, month=today.month, day=1))
    return (last.year - first.year) * 12 + last.month - first.month + 1


def by_category(spend: pd.DataFrame) -> pd.DataFrame:
    """Spent per category, biggest first, with share of the total and transaction counts."""
    if spend.empty:
        return pd.DataFrame(columns=["category", "spent", "share", "transactions", "average"])
    out = spend.groupby("category", as_index=False).agg(spent=("spent", "sum"), transactions=("spent", "size"))
    out["spent"] = out["spent"].round(2)
    total = out.loc[out["spent"] > 0, "spent"].sum()
    out["share"] = out["spent"] / total if total > 0 else 0.0
    out["average"] = (out["spent"] / out["transactions"]).round(2)
    return out.sort_values("spent", ascending=False, kind="stable").reset_index(drop=True)


def by_merchant(spend: pd.DataFrame, top: int = 10) -> pd.DataFrame:
    if spend.empty:
        return pd.DataFrame(columns=["merchant", "spent", "transactions"])
    out = spend[spend["merchant"] != ""].groupby("merchant", as_index=False).agg(
        spent=("spent", "sum"), transactions=("spent", "size")
    )
    out["spent"] = out["spent"].round(2)
    return out.sort_values("spent", ascending=False, kind="stable").head(top).reset_index(drop=True)


def over_time(df: pd.DataFrame, column: str, period: str, year: int | None = None) -> pd.DataFrame:
    """Sum of `column` per Year or per Month, with a readable `label`.

    Months with nothing in them are shown as 0, so gaps are visible. With a
    year picked, the month view runs January to December.
    """
    if period == "Year":
        out = df.groupby("year", as_index=False)[column].sum() if len(df) else pd.DataFrame(columns=["year", column])
        out["label"] = out["year"].astype(str)
        return out.rename(columns={column: "value"})[["label", "value", "year"]]
    if year is not None:
        months = pd.date_range(f"{year}-01-01", f"{year}-12-01", freq="MS")
    elif len(df):
        months = pd.date_range(df["month"].min(), df["month"].max(), freq="MS")
    else:
        months = pd.DatetimeIndex([])
    sums = df.groupby("month")[column].sum() if len(df) else pd.Series(dtype=float)
    out = pd.DataFrame({"month": months})
    out["value"] = out["month"].map(sums).fillna(0.0)
    out["label"] = out["month"].dt.strftime("%b %Y")
    out["year"] = out["month"].dt.year
    return out[["label", "value", "year", "month"]]


def _change(now: float, before: float) -> float | None:
    if not before:
        return None
    return (now - before) / abs(before)


def spending_summary(spend_all: pd.DataFrame, pay_all: pd.DataFrame, year: int | None = None,
                     today: pd.Timestamp | None = None) -> dict:
    """The headline numbers for the period (all time, or one year)."""
    spend, pay = in_year(spend_all, year), in_year(pay_all, year)
    total = float(spend["spent"].sum())
    income = float(pay["amount"].sum())
    months = months_covered(spend, year, today)
    cats = by_category(spend)
    purchases = spend[spend["spent"] > 0]
    merchants = by_merchant(spend, top=1)
    out = {
        "spent": total,
        "income": income,
        "net": income - total,
        "savings_rate": (income - total) / income if income else None,
        "transactions": int((spend["spent"] > 0).sum()),
        "months": months,
        "monthly_average": total / months if months else 0.0,
        "top_category": None,
        "biggest_purchase": None,
        "top_merchant": None,
        "busiest_month": None,
        "vs_last_year": None,
    }
    if len(cats) and cats.iloc[0]["spent"] > 0:
        top = cats.iloc[0]
        out["top_category"] = {"name": top["category"], "spent": float(top["spent"]), "share": float(top["share"])}
    if len(purchases):
        big = purchases.loc[purchases["spent"].idxmax()]
        out["biggest_purchase"] = {
            "spent": float(big["spent"]),
            "what": big["merchant"] or big["Description"],
            "category": big["category"],
            "date": big["date"],
        }
    if len(merchants):
        m = merchants.iloc[0]
        out["top_merchant"] = {"name": m["merchant"], "spent": float(m["spent"]), "transactions": int(m["transactions"])}
    if len(spend):
        monthly = spend.groupby("month")["spent"].sum()
        out["busiest_month"] = {"month": monthly.idxmax(), "spent": float(monthly.max())}
    if year is not None:
        before = in_year(spend_all, year - 1)
        if len(before):
            out["vs_last_year"] = _change(total, float(before["spent"].sum()))
    return out


def paycheck_summary(pay_all: pd.DataFrame, year: int | None = None) -> dict:
    pay = in_year(pay_all, year)
    out = {
        "total": float(pay["amount"].sum()),
        "count": len(pay),
        "average": float(pay["amount"].mean()) if len(pay) else 0.0,
        "latest": None,
        "highest": None,
        "average_vs_last_year": None,
    }
    if len(pay):
        last = pay.iloc[-1]
        previous = float(pay.iloc[-2]["amount"]) if len(pay) > 1 else None
        out["latest"] = {"amount": float(last["amount"]), "date": last["date"], "previous": previous}
        high = pay.loc[pay["amount"].idxmax()]
        out["highest"] = {"amount": float(high["amount"]), "date": high["date"]}
    if year is not None and len(pay):
        before = in_year(pay_all, year - 1)
        if len(before):
            out["average_vs_last_year"] = _change(out["average"], float(before["amount"].mean()))
    return out


def cash_flow(spend: pd.DataFrame, pay: pd.DataFrame, year: int | None = None) -> pd.DataFrame:
    """Paychecks and spending per month, long format for a grouped bar chart."""
    if year is not None:
        months = pd.date_range(f"{year}-01-01", f"{year}-12-01", freq="MS")
    else:
        seen = pd.concat([spend["month"], pay["month"]])
        if seen.empty:
            return pd.DataFrame(columns=["month", "value", "kind", "label"])
        months = pd.date_range(seen.min(), seen.max(), freq="MS")
    parts = []
    for kind, df, col in (("Paychecks", pay, "amount"), ("Spent", spend, "spent")):
        sums = df.groupby("month")[col].sum() if len(df) else pd.Series(dtype=float)
        part = pd.DataFrame({"month": months, "kind": kind})
        part["value"] = part["month"].map(sums).fillna(0.0).round(2)
        parts.append(part)
    out = pd.concat(parts, ignore_index=True)
    out["label"] = out["month"].dt.strftime("%b %Y")
    return out
