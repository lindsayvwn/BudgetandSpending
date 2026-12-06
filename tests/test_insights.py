import pandas as pd

from tracker.insights import (
    by_category,
    cash_flow,
    left_out_payments,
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
    ("2026-03-05", "Bank", "CHASE CREDIT CRD AUTOPAY", 410.0, None, "", "", "", "BILLS_UTILITIES"),
    ("2026-03-06", "Bank", "Card bill", 90.0, None, "Payment", "", "", "OTHER"),
    ("2026-03-01", "Bank", "Landlord LLC", 1500.0, None, "Rent", "", "", "HOUSING"),
])


def test_spending_counts_only_money_going_out():
    s = spending_rows(M, exclude_rent=True)
    assert s["spent"].sum() == 120 + 40 + 60 + 25
    assert (s["spent"] > 0).all()
    assert "Amazon refund" not in set(s["Description"])
    assert "CHASE CREDIT CRD AUTOPAY" not in set(s["Description"])
    assert "Card bill" not in set(s["Description"])
    assert "Landlord LLC" not in set(s["Description"])
    assert spending_rows(M)["spent"].sum() == 120 + 40 + 60 + 25 + 1500


def test_left_out_payments():
    paid = left_out_payments(M)
    assert sorted(paid["spent"]) == [90, 300, 410]


def test_card_payments_never_count():
    s = spending_rows(M)
    assert "Transfer from Venmo" not in set(s["Description"])
    assert "Chase card payment" not in set(s["Description"])
    assert "ACME PAYROLL" not in set(s["Description"])
    assert s.loc[s["Description"] == "Gift shop", "category"].item() == "Uncategorized"
    assert s.loc[s["Description"] == "Gift shop", "merchant"].item() == "Gift shop"


def test_by_category_sorted_with_share():
    cats = by_category(spending_rows(M, exclude_rent=True))
    assert cats["category"].tolist() == ["Shopping", "Utilities", "Uncategorized"]
    assert cats.loc[0, "spent"] == 160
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
    spend = spending_rows(M, exclude_rent=True)
    s = spending_summary(spend, paycheck_rows(M), 2026, today=pd.Timestamp("2026-12-06"))
    assert s["spent"] == 125
    assert s["income"] == 4100 and s["net"] == 4100 - 125
    assert s["top_category"]["name"] == "Utilities"
    assert s["biggest_purchase"]["spent"] == 60
    assert s["months"] == 12
    assert s["vs_last_year"] == (125 - 120) / 120
    all_time = spending_summary(spend, paycheck_rows(M))
    assert all_time["spent"] == 245 and all_time["vs_last_year"] is None
    assert all_time["top_merchant"]["name"] == "AMAZON"


def test_months_covered():
    s = spending_rows(M)
    assert months_covered(s) == 4  # Dec 2025 to Mar 2026
    assert months_covered(s[s["year"] == 2026], 2026, pd.Timestamp("2026-05-10")) == 5
    assert months_covered(s[s["year"] == 2025], 2025, pd.Timestamp("2026-05-10")) == 12


def test_over_time_fills_empty_months():
    s = spending_rows(M, exclude_rent=True)
    months = over_time(s[s["year"] == 2026], "spent", "Month", 2026)
    assert len(months) == 12
    assert months["value"].tolist()[:4] == [40, 60, 25, 0]
    years = over_time(s, "spent", "Year")
    assert years["label"].tolist() == ["2025", "2026"]


def test_cash_flow():
    flow = cash_flow(spending_rows(M, exclude_rent=True), paycheck_rows(M))
    assert set(flow["kind"]) == {"Paychecks", "Spent"}
    jan = flow[flow["label"] == "Jan 2026"].set_index("kind")["value"]
    assert jan["Paychecks"] == 4100 and jan["Spent"] == 40


def test_not_spending_list(tmp_path):
    from tracker.insights import load_not_spending, not_spending_rows, save_not_spending, settings_path

    m = pd.concat([M, master([
        ("2026-10-01", "SOFI", "FID BKG SVC LLC", 10000.0, None, "Investing", "", "", "DIRECT_PAY"),
        ("2026-10-05", "Bank", "Robinhood", 200.0, None, "Brokerage", "", "", "OTHER"),
    ])])
    path = settings_path(tmp_path)
    items = load_not_spending(path)
    assert items == ["FID BKG SVC LLC"]  # the default until you change it
    assert "FID BKG SVC LLC" in set(spending_rows(m)["Description"])
    s = spending_rows(m, not_spending=items)
    assert "FID BKG SVC LLC" not in set(s["Description"])
    skipped = not_spending_rows(m, items)
    assert skipped["spent"].sum() == 10000 and set(skipped["item"]) == {"FID BKG SVC LLC"}

    save_not_spending(path, ["fid bkg", "brokerage", "FID BKG", " "])
    assert load_not_spending(path) == ["fid bkg", "brokerage"]
    s = spending_rows(m, not_spending=load_not_spending(path))
    assert not ({"FID BKG SVC LLC", "Robinhood"} & set(s["Description"]))
    save_not_spending(path, [])
    assert load_not_spending(path) == []


def test_exclude_school():
    m = pd.concat([M, master([
        ("2026-09-01", "Chase Freedom", "CARNEGIE MELLON UNIV", 800.0, None, "Education", "", "", ""),
        ("2026-09-03", "Chase Freedom", "BOOKSTORE 12", 40.0, None, "Education", "Carnegie Mellon", "", ""),
    ])])
    with_school = spending_rows(m)["spent"].sum()
    without = spending_rows(m, exclude_school=True)["spent"].sum()
    assert with_school - without == 840


def test_ignore_single_transactions(tmp_path):
    from tracker.insights import ignored_rows, load_ignored, load_not_spending, save_ignored, settings_path

    m = M.copy()
    m.index = [f"id{i}" for i in range(len(m))]
    path = settings_path(tmp_path)
    assert load_ignored(path) == []
    save_ignored(path, ["id0", "id3"])  # Amazon 120 and Astound 60
    assert load_not_spending(path) == ["FID BKG SVC LLC"]  # saving ignores keeps the default list
    ignored = load_ignored(path)
    full = spending_rows(m)["spent"].sum()
    assert full - spending_rows(m, ignored=ignored)["spent"].sum() == 180
    assert ignored_rows(m, ignored)["spent"].sum() == 180
    save_ignored(path, [])
    assert spending_rows(m, ignored=load_ignored(path))["spent"].sum() == full


def test_rent_counts_at_your_share(tmp_path):
    from tracker.insights import load_rent_share, save_rent_share, settings_path

    path = settings_path(tmp_path)
    assert load_rent_share(path) == 0.5  # split by default
    full = spending_rows(M)["spent"].sum()
    half = spending_rows(M, rent_share=load_rent_share(path))
    assert full - half["spent"].sum() == 750
    assert half.loc[half["Description"] == "Landlord LLC", "spent"].item() == 750
    assert "Landlord LLC" not in set(spending_rows(M, exclude_rent=True, rent_share=0.5)["Description"])
    save_rent_share(path, 1)
    assert load_rent_share(path) == 1.0
