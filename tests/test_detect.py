import io

import pandas as pd

from tracker.detect import find_subscriptions, merchant_pattern, refresh_subscriptions
from tracker.importers import read_amazon_csv
from tracker.master import add_to_master
from tracker.rules import load_rejected, load_rules, save_rules

HEADER = "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"


def sale(day: str, description: str, amount: float) -> str:
    d = pd.Timestamp(day).strftime("%m/%d/%Y")
    return f"{d},{d},{description},Entertainment,Sale,-{amount:.2f},\n"


def hulu_rows(until="2026-01-15"):
    rows = ""
    for day in pd.date_range("2024-01-01", until, freq="MS") + pd.Timedelta(days=14):
        price = 17.99 if day >= pd.Timestamp("2025-12-01") else 14.99
        rows += sale(day, "HULU 877-8244858 CA", price)
    return rows


def netflix_rows():
    return "".join(sale(d, "NETFLIX.COM 866-579-7172", 15.49)
                   for d in ["2026-08-03", "2026-09-03", "2026-10-03", "2026-11-03"])


SHOPPING = (
    sale("2026-08-10", "AMAZON MKTPL*AB12", 12.00)
    + sale("2026-09-10", "AMAZON MKTPL*CD34", 80.00)
    + sale("2026-10-10", "AMAZON MKTPL*EF56", 33.10)
    + sale("2026-11-10", "AMAZON MKTPL*GH78", 5.25)
)
COSTCO = sale("2025-03-02", "COSTCO MEMBERSHIP 99", 65.00) + sale("2026-03-01", "COSTCO MEMBERSHIP 99", 65.00)


def load(tmp_path, body):
    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    add_to_master(read_amazon_csv(io.StringIO(HEADER + body)), raw_p, master_p)
    return raw_p, master_p, tmp_path / "rules.json"


def test_merchant_pattern():
    assert merchant_pattern("HULU 877-8244858 CA") == "HULU"
    assert merchant_pattern("AMAZON MKTPL*TW6702ER3") == "AMAZON MKTPL"
    assert merchant_pattern("SQ *BLUE BOTTLE COFFEE 123") == "SQ *BLUE BOTTLE"
    assert merchant_pattern("12345 STORE") == ""


def test_finds_monthly_yearly_price_change_and_stop(tmp_path):
    raw_p, master_p, _ = load(tmp_path, hulu_rows() + netflix_rows() + SHOPPING + COSTCO)
    from tracker.master import load_raw

    found = {f.pattern: f for f in find_subscriptions(load_raw(raw_p, master_p))}
    assert set(found) == {"HULU", "NETFLIX.COM", "COSTCO MEMBERSHIP"}
    hulu = found["HULU"]
    assert hulu.frequency == "Monthly" and hulu.stopped and hulu.status == "Retired"
    assert hulu.price_history == [{"date": "2024-01-15", "amount": 14.99}, {"date": "2025-12-15", "amount": 17.99}]
    assert hulu.first == "2024-01-15" and hulu.end == "2026-01-15"
    assert found["NETFLIX.COM"].status == "Active" and not found["NETFLIX.COM"].stopped
    assert found["COSTCO MEMBERSHIP"].frequency == "Yearly"


def test_found_subscriptions_become_rules_to_review_and_set_category(tmp_path):
    raw_p, master_p, rules_p = load(tmp_path, hulu_rows() + netflix_rows() + SHOPPING)
    added = refresh_subscriptions(raw_p, master_p, rules_p)
    assert sorted(added) == ["Hulu", "Netflix.com"]
    rules = {r["pattern"]: r for r in load_rules(rules_p)}
    assert rules["HULU"]["confirmed"] is False and rules["HULU"]["source"] == "detected"
    assert rules["HULU"]["status"] == "Retired" and rules["HULU"]["company"] == "Amazon"
    master = pd.read_csv(master_p, keep_default_na=False)
    assert set(master[master["Description"].str.startswith("HULU")]["Category"]) == {"Subscription"}
    assert set(master[master["Description"].str.startswith("AMAZON")]["Category"]) == {"Entertainment"}
    # Running again adds nothing new.
    assert refresh_subscriptions(raw_p, master_p, rules_p) == []
    assert len(load_rules(rules_p)) == 2


def test_rejected_and_already_covered_are_not_suggested(tmp_path):
    raw_p, master_p, rules_p = load(tmp_path, hulu_rows() + netflix_rows())
    save_rules([{"pattern": "netflix", "category": "Streaming"}], rules_p, rejected=["Amazon|HULU"])
    assert refresh_subscriptions(raw_p, master_p, rules_p) == []
    assert load_rejected(rules_p) == ["Amazon|HULU"]
    assert len(load_rules(rules_p)) == 1


def test_tracked_rule_follows_price_change_and_restart(tmp_path):
    early = hulu_rows(until="2025-10-15")
    raw_p, master_p, rules_p = load(tmp_path, early + netflix_rows())
    refresh_subscriptions(raw_p, master_p, rules_p)
    hulu = next(r for r in load_rules(rules_p) if r["pattern"] == "HULU")
    # Hulu's last charge (Oct 2025) is long before the newest Netflix charge, so it looks stopped.
    assert hulu["status"] == "Retired" and hulu["end"] == "2025-10-15"

    # Later statements show it carried on at a new price.
    add_to_master(read_amazon_csv(io.StringIO(HEADER + hulu_rows(until="2026-11-15"))), raw_p, master_p)
    refresh_subscriptions(raw_p, master_p, rules_p)
    hulu = next(r for r in load_rules(rules_p) if r["pattern"] == "HULU")
    assert hulu["end"] is None and hulu["status"] == "Price changed"
    assert hulu["price_history"][-1] == {"date": "2025-12-15", "amount": 17.99}


def test_untracked_rule_is_left_alone(tmp_path):
    raw_p, master_p, rules_p = load(tmp_path, hulu_rows(until="2025-10-15") + netflix_rows())
    refresh_subscriptions(raw_p, master_p, rules_p)
    rules = load_rules(rules_p)
    for r in rules:
        r["track"] = False
        r["confirmed"] = True
    save_rules(rules, rules_p)
    add_to_master(read_amazon_csv(io.StringIO(HEADER + hulu_rows(until="2026-11-15"))), raw_p, master_p)
    refresh_subscriptions(raw_p, master_p, rules_p)
    hulu = next(r for r in load_rules(rules_p) if r["pattern"] == "HULU")
    assert hulu["end"] == "2025-10-15" and len(hulu["price_history"]) == 1


def test_one_description_with_two_amounts_becomes_two_subscriptions(tmp_path):
    from tracker.master import load_raw

    rows = ""
    for month in range(1, 12):
        day = pd.Timestamp(2026, month, 22)
        rows += sale(day, "Commerce Insurance", 121.28 if month == 10 else 116.37)
    for month in (1, 3, 5, 7, 9, 11):
        rows += sale(pd.Timestamp(2026, month, 24), "Commerce Insurance", 19.54)
    raw_p, master_p, rules_p = load(tmp_path, rows)
    found = {f.name: f for f in find_subscriptions(load_raw(raw_p, master_p))}
    assert set(found) == {"Commerce Insurance ($19.54)", "Commerce Insurance ($116.37)"}
    assert found["Commerce Insurance ($19.54)"].frequency == "Every 2 months"
    assert found["Commerce Insurance ($116.37)"].frequency == "Monthly"

    refresh_subscriptions(raw_p, master_p, rules_p)
    rules = {r["name"]: r for r in load_rules(rules_p)}
    small, big = rules["Commerce Insurance ($19.54)"], rules["Commerce Insurance ($116.37)"]
    assert small["max_amount"] < big["min_amount"]
    master = pd.read_csv(master_p, keep_default_na=False)
    assert set(master["Category"]) == {"Subscription"}
    # Nothing new on a second run.
    assert refresh_subscriptions(raw_p, master_p, rules_p) == []


def test_monthly_bill_with_changing_amount_is_suggested_as_utilities(tmp_path):
    from tracker.importers import read_bank_csv

    amounts = [182.10, 165.40, 120.33, 80.12, 62.50, 55.00, 58.75, 61.20, 70.90, 98.44, 140.10, 176.95]
    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    for month, amount in enumerate(amounts, start=1):
        body += f"4156,{month}/15/2026,,NATIONAL GRID GAS 0042,{amount},,Posted,1,\n"
    # Card payments repeat monthly with changing amounts too, but are never suggested.
    for month in range(1, 13):
        body += f"4156,{month}/20/2026,,CHASE CREDIT CRD AUTOPAY,{300 + month * 7},,Posted,1,CREDIT_CARD_PAYMENT\n"
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    assert refresh_subscriptions(raw_p, master_p, rules_p) == ["National Grid Gas"]
    rule = load_rules(rules_p)[0]
    assert rule["category"] == "Utilities" and rule["frequency"] == "Monthly, amount varies"
    assert rule["price_history"] == [] and rule["min_amount"] is None
    master = pd.read_csv(master_p, keep_default_na=False)
    assert set(master[master["Description"].str.startswith("NATIONAL")]["Category"]) == {"Utilities"}


def test_bill_that_swings_more_than_5x_is_still_found(tmp_path):
    """Real National Grid bills: about $25 in summer, almost $400 in winter, no Classification."""
    from tracker.importers import read_bank_csv

    amounts = [290.52, 393.28, 348.21, 221.15, 126.67, 40.66, 36.46, 27.12, 25.92, 27.12, 29.49]
    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    for month, amount in enumerate(amounts, start=1):
        body += f"4156,{month}/18/2026,,National Grid,{amount},,Posted,1,\n"
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    assert refresh_subscriptions(raw_p, master_p, rules_p) == ["National Grid"]
    assert load_rules(rules_p)[0]["category"] == "Utilities"


def test_few_wildly_different_charges_are_not_a_bill(tmp_path):
    from tracker.importers import read_bank_csv

    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    for month, amount in enumerate([12.00, 250.00, 18.00, 140.00], start=1):
        body += f"4156,{month}/18/2026,,CORNER STORE,{amount},,Posted,1,\n"
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    assert refresh_subscriptions(raw_p, master_p, rules_p) == []
