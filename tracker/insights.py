"""Figures for the Insights page, worked out from the master sheet.

Spending is only money going out: the Outgoing of each row on the
Expenditure tab. Incoming money (refunds, transfers, Venmo) never lowers it,
so a month can't come out negative.

Credit card payments are left out, so a purchase isn't counted twice (once on
the card, again when the bill is paid): rows on the Credit Card Payments tab,
plus any row whose Category is a card payment (Payment, Credit Card Payment)
or whose Description reads like one (e.g. "CHASE CREDIT CRD AUTOPAY").

Rent (Category Rent) counts at your share (`rent_share`, half by default,
since it's split), or can be left out entirely with `exclude_rent`. Carnegie
Mellon purchases (school, reimbursed later) with `exclude_school`.

Some money going out isn't spending at all, like moving money into an
investment account (FID BKG SVC LLC is Fidelity). Those are kept in a list in
data/insights.json: a row is left out when its Description contains an entry,
or its Merchant or Category is one (case doesn't matter). Single
transactions can also be ignored by hand; their ids are kept there too.

Paychecks come from the Income tab (Classification PAYCHECK or Category
Paycheck): each row's Incoming.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .sheets import CARD_PAYMENTS, EXPENDITURE, INCOME, sheet_of

UNCATEGORIZED = "Uncategorized"
ALL_TIME = "All Time"


def _money(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0.0)


def _with_dates(df: pd.DataFrame) -> pd.DataFrame:
    df["date"] = pd.to_datetime(df["Date"])
    df["year"] = df["date"].dt.year
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    return df


CARD_PAYMENT_CATEGORIES = {"payment", "payments", "credit card payment", "credit card payments", "card payment"}
CARD_PAYMENT_WORDS = r"CREDIT CRD|CRCARDPMT|CREDIT CARD PAY|CARD PAYMENT|CARDMEMBER SERV|PAYMENT THANK YOU|EPAY.*CARD"
RENT_CATEGORIES = {"rent"}
SCHOOL_WORDS = "CARNEGIE MELLON"  # school costs that get reimbursed


def is_card_payment(master: pd.DataFrame) -> pd.Series:
    """Rows that pay off a credit card (they'd count the card's purchases twice)."""
    category = master["Category"].fillna("").astype(str).str.strip().str.lower()
    description = master["Description"].fillna("").astype(str).str.upper()
    return (
        (sheet_of(master) == CARD_PAYMENTS)
        | category.isin(CARD_PAYMENT_CATEGORIES)
        | description.str.contains(CARD_PAYMENT_WORDS, regex=True)
    )


def is_rent(rows: pd.DataFrame) -> pd.Series:
    return rows["Category"].fillna("").astype(str).str.strip().str.lower().isin(RENT_CATEGORIES)


def is_school(rows: pd.DataFrame) -> pd.Series:
    """Carnegie Mellon purchases (school, reimbursed later), by Description or Merchant."""
    text = rows["Description"].fillna("").astype(str) + " " + rows["Merchant"].fillna("").astype(str)
    return text.str.upper().str.contains(SCHOOL_WORDS, regex=False)


def left_out_payments(master: pd.DataFrame) -> pd.DataFrame:
    """Money-out rows left out of spending because they pay off a credit card."""
    rows = master[is_card_payment(master) & (sheet_of(master) != INCOME)].copy()
    rows["spent"] = _money(rows["Outgoing"])
    return _with_dates(rows[rows["spent"] > 0])


DEFAULT_NOT_SPENDING = ["FID BKG SVC LLC"]


def settings_path(data_dir: Path) -> Path:
    return Path(data_dir) / "insights.json"


def load_not_spending(path: Path) -> list[str]:
    """What's never counted as spending. Starts with Fidelity transfers until you change it."""
    path = Path(path)
    if not path.exists():
        return list(DEFAULT_NOT_SPENDING)
    try:
        items = json.loads(path.read_text(encoding="utf-8")).get("not_spending", [])
    except (ValueError, OSError):
        return list(DEFAULT_NOT_SPENDING)
    return [str(i).strip() for i in items if str(i).strip()]


def save_not_spending(path: Path, items: list[str]) -> None:
    path = Path(path)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    seen, clean = set(), []
    for i in items:
        i = str(i).strip()
        if i and i.casefold() not in seen:
            seen.add(i.casefold())
            clean.append(i)
    data["not_spending"] = clean
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


DEFAULT_RENT_SHARE = 0.5  # rent is split with someone


def load_rent_share(path: Path) -> float:
    """Your share of rent, 0 to 1. Half until you change it."""
    path = Path(path)
    try:
        value = float(json.loads(path.read_text(encoding="utf-8")).get("rent_share", DEFAULT_RENT_SHARE))
    except (OSError, ValueError, TypeError):
        return DEFAULT_RENT_SHARE
    return min(max(value, 0.0), 1.0)


def save_rent_share(path: Path, share: float) -> None:
    path = Path(path)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.setdefault("not_spending", list(DEFAULT_NOT_SPENDING))
    data["rent_share"] = round(min(max(float(share), 0.0), 1.0), 4)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_ignored(path: Path) -> list[str]:
    """Ids of single transactions you chose to ignore."""
    path = Path(path)
    if not path.exists():
        return []
    try:
        return [str(i) for i in json.loads(path.read_text(encoding="utf-8")).get("ignored", [])]
    except (ValueError, OSError):
        return []


def save_ignored(path: Path, ids) -> None:
    path = Path(path)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    data.setdefault("not_spending", list(DEFAULT_NOT_SPENDING))  # keep the default list as it was
    data["ignored"] = sorted({str(i) for i in ids})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def ignored_rows(master: pd.DataFrame, ids) -> pd.DataFrame:
    """Money-out rows you ignored, with `spent`."""
    rows = master[(sheet_of(master) == EXPENDITURE) & master.index.isin(set(ids))].copy()
    rows["spent"] = _money(rows["Outgoing"])
    return _with_dates(rows[rows["spent"] > 0])


def not_spending_match(master: pd.DataFrame, items) -> pd.Series:
    """For each row, the first entry of `items` it matches, or ""."""
    hit = pd.Series("", index=master.index, dtype=object)
    if master.empty:
        return hit
    description = master["Description"].fillna("").astype(str).str.casefold()
    merchant = master["Merchant"].fillna("").astype(str).str.strip().str.casefold()
    category = master["Category"].fillna("").astype(str).str.strip().str.casefold()
    for item in reversed([str(i).strip() for i in items or [] if str(i).strip()]):
        key = item.casefold()
        match = description.str.contains(key, regex=False) | (merchant == key) | (category == key)
        hit[match] = item
    return hit


def not_spending_rows(master: pd.DataFrame, items) -> pd.DataFrame:
    """Money-out rows left out because they match the not-spending list, with `spent` and `item`."""
    rows = master[(sheet_of(master) == EXPENDITURE) & ~is_card_payment(master)].copy()
    rows["item"] = not_spending_match(rows, items)
    rows["spent"] = _money(rows["Outgoing"])
    return _with_dates(rows[(rows["item"] != "") & (rows["spent"] > 0)])


def spending_rows(master: pd.DataFrame, exclude_rent: bool = False, not_spending=(),
                  exclude_school: bool = False, ignored=(), rent_share: float = 1.0) -> pd.DataFrame:
    """Expenditure rows with money going out, as a positive `spent` column.

    Rent rows count at `rent_share` (0.5 = your half when you split rent).
    """
    keep = (sheet_of(master) == EXPENDITURE) & ~is_card_payment(master)
    if ignored:
        keep &= ~master.index.isin(set(ignored))
    if exclude_rent:
        keep &= ~is_rent(master)
    if exclude_school:
        keep &= ~is_school(master)
    if not_spending:
        keep &= not_spending_match(master, not_spending) == ""
    rows = master[keep].copy()
    rows["spent"] = _money(rows["Outgoing"])
    rows = rows[rows["spent"] > 0]
    if rent_share != 1.0 and len(rows):
        rent = is_rent(rows)
        rows.loc[rent, "spent"] = (rows.loc[rent, "spent"] * rent_share).round(2)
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
