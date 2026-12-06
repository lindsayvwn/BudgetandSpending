import pandas as pd

from tracker.insights import (
    by_category,
    cash_flow,
    months_covered,
    over_time,
    paycheck_rows,
    paycheck_summary,
    spending_rows,
    spending_summary,
    years_in,
)


def master(rows):
    cols = ["Date", "Company", "Description", "Outgoing", "Incoming", "Category", "Merchant", "Notes", "Classification"]
    df = pd.DataFrame(rows, columns=cols)
    df["Date"] = pd.to_datetime(df["Date"]).dt.date
    return df


M = master([
    ("2025-12-20", "Amazon", "Amazon.com*A", 120.0, None, "Shopping", "AMAZON", "", ""),
    ("2026-01-05", "Amazon", "Amazon.com*B", 40.0, None, "Shopping", "AMAZON", "", ""),
    ("2026-01-09", "Amazon", "Amazon refund", None, 10.0, "Shopping", "AMAZON", "", ""),
    ("2026-02-01", "Bank", "Astound Broadband", 60.0, None, "Utilities", "ASTOUND", "", "BILLS_UTILITIES"),
    ("2026-02-02", "Bank", "Transfer from Venmo", None, 500.0, "", "", "", "TRANSFER"),
    ("2026-02-03", "Bank", "Chase card payment", 300.0, None, "", "", "", "CREDIT_CARD_PAYMENT"),
    ("2026-01-15", "Bank", "ACME PAYROLL", None, 2000.0, "Paycheck", "ACME", "", ""),
    ("2026-01-31", "Bank", "ACME PAYROLL", None, 2100.0, "", "ACME", "", "PAYCHECK"),
    ("2025-12-31", "Bank", "ACME PAYROLL", None, 1900.0, "Paycheck", "ACME", "", ""),
    ("2026-03-01", "Amazon", "Gift shop", 25.0, None, "", "", "", ""),
])


def test_spending_rows_net_card_refunds_but_not_bank_transfers_or_card_payments():
    s = spending_rows(M)
    assert s["spent"].sum() == 120 + 40 - 10 + 60 + 25
    assert "Transfer from Venmo" not in set(s["Description"])
    assert "Chase card payment" not in set(s["Description"])
    assert "ACME PAYROLL" not in set(s["Description"])
    assert s.loc[s["Description"] == "Gift shop", "category"].item() == "Uncategorized"
    assert s.loc[s["Description"] == "Gift shop", "merchant"].item() == "Gift shop"


def test_by_category_sorted_with_share():
    cats = by_category(spending_rows(M))
    assert cats["category"].tolist() == ["Shopping", "Utilities", "Uncategorized"]
    assert cats.loc[0, "spent"] == 150
    assert round(cats["share"].sum(), 6) == 1


def test_paychecks_and_years():
    p = paycheck_rows(M)
    assert p["amount"].tolist() == [1900, 2000, 2100]
    assert years_in(spending_rows(M), p) == [2026, 2025]
    summary = paycheck_summary(p, 2026)
    assert summary["count"] == 2 and summary["total"] == 4100
    assert summary["latest"]["amount"] == 2100 and summary["latest"]["previous"] == 2000
    assert round(summary["average_vs_last_year"], 4) == round((2050 - 1900) / 1900, 4)


def test_spending_summary_for_a_year():
    s = spending_summary(spending_rows(M), paycheck_rows(M), 2026, today=pd.Timestamp("2026-12-06"))
    assert s["spent"] == 115
    assert s["income"] == 4100 and s["net"] == 4100 - 115
    assert s["top_category"]["name"] == "Utilities"
    assert s["biggest_purchase"]["spent"] == 60
    assert s["months"] == 12
    assert s["vs_last_year"] == (115 - 120) / 120
    all_time = spending_summary(spending_rows(M), paycheck_rows(M))
    assert all_time["spent"] == 235 and all_time["vs_last_year"] is None
    assert all_time["top_merchant"]["name"] == "AMAZON"


def test_months_covered():
    s = spending_rows(M)
    assert months_covered(s) == 4  # Dec 2025 to Mar 2026
    assert months_covered(s[s["year"] == 2026], 2026, pd.Timestamp("2026-05-10")) == 5
    assert months_covered(s[s["year"] == 2025], 2025, pd.Timestamp("2026-05-10")) == 12


def test_over_time_fills_empty_months():
    s = spending_rows(M)
    months = over_time(s[s["year"] == 2026], "spent", "Month", 2026)
    assert len(months) == 12
    assert months["value"].tolist()[:4] == [30, 60, 25, 0]
    years = over_time(s, "spent", "Year")
    assert years["label"].tolist() == ["2025", "2026"]


def test_cash_flow():
    flow = cash_flow(spending_rows(M), paycheck_rows(M))
    assert set(flow["kind"]) == {"Paychecks", "Spent"}
    jan = flow[flow["label"] == "Jan 2026"].set_index("kind")["value"]
    assert jan["Paychecks"] == 4100 and jan["Spent"] == 30
