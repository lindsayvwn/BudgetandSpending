import io

import pandas as pd

from tracker.importers import read_bank_csv
from tracker.master import add_to_master, build_master, load_raw, rebuild_master
from tracker.merchants import add_merchant_rule, needs_merchant, suggest_name
from tracker.rules import clean_rule, load_not_merchants, load_rules, save_not_merchants, save_rules

BANK = (
    "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    "4156,9/24/2025,,WDRL-POS VZWRLSS*APOCC V 899 HEATHROW,317.23,,Posted,1,BILLS\n"
    "4156,1/24/2026,,Verizon,99.82,,Posted,1,BILLS\n"
    "4156,2/10/2026,,Check #166,250,,Posted,1,\n"
    "4156,2/11/2026,,Check #167,250,,Posted,1,\n"
    "4156,2/12/2026,,AMAZON MKTPL*AB12,12,,Posted,1,\n"
    "4156,2/13/2026,,Amazon.com*CD34,15,,Posted,1,\n"
    "4156,2/14/2026,,VENMO - PAYMENT 1023,40,,Posted,1,\n"
)


def setup(tmp_path):
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    add_to_master(read_bank_csv(io.StringIO(BANK)), raw_p, master_p)
    return raw_p, master_p, rules_p


def test_suggestions():
    assert suggest_name("WDRL-POS VZWRLSS") == "VERIZON"
    assert suggest_name("AMAZON MKTPL") == "AMAZON"
    assert suggest_name("Amazon.com") == "AMAZON"
    assert suggest_name("VENMO - PAYMENT") == "VENMO"
    assert suggest_name("DEPOSIT - ACH TEKsystems, Inc.") == "TEKSYSTEMS"
    assert suggest_name("Commerce Insurance") == "COMMERCE INSURANCE"


def test_needs_merchant_groups_and_flags_checks(tmp_path):
    raw_p, master_p, _ = setup(tmp_path)
    groups = needs_merchant(build_master(load_raw(raw_p, master_p)), []).set_index("Pattern")
    assert groups.loc["Check", "Count"] == 2 and bool(groups.loc["Check", "Not a merchant?"])
    assert groups.loc["VZWRLSS", "Suggested"] == "VERIZON"
    assert not bool(groups.loc["Verizon", "Not a merchant?"])


def test_merchant_rules_fill_merchant_column(tmp_path):
    raw_p, master_p, rules_p = setup(tmp_path)
    rules = [clean_rule({"pattern": "venmo", "category": "Transfers", "merchant": "Venmo"})]
    rules = add_merchant_rule(rules, "Verizon", "VZWRLSS")
    rules = add_merchant_rule(rules, "verizon", "Verizon")  # same merchant: added to its row
    rules = add_merchant_rule(rules, "Amazon", "AMAZON")
    assert [(r["merchant"], r["pattern"], r["category"]) for r in rules] == [
        ("VENMO", "venmo", "Transfers"), ("VERIZON", "VZWRLSS | Verizon", ""), ("AMAZON", "AMAZON", "")]
    save_rules(rules, rules_p)
    save_not_merchants(rules_p, ["check"])
    save_rules(load_rules(rules_p), rules_p)  # saving rules keeps the not-a-merchant list
    assert load_not_merchants(rules_p) == ["check"]
    rebuild_master(raw_p, master_p)
    m = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert m.loc["WDRL-POS VZWRLSS*APOCC V 899 HEATHROW", "Merchant"] == "VERIZON"
    assert m.loc["Verizon", "Merchant"] == "VERIZON"
    assert m.loc["Verizon", "Category"] == ""  # a merchant-only row leaves the Category alone
    assert m.loc["Amazon.com*CD34", "Merchant"] == "AMAZON"
    assert m.loc["VENMO - PAYMENT 1023", "Merchant"] == "VENMO"
    assert m.loc["Check #166", "Merchant"] == ""
    master = build_master(load_raw(raw_p, master_p), load_rules(rules_p))
    assert needs_merchant(master, load_not_merchants(rules_p)).empty


def test_merchant_and_category_come_from_the_first_rule_that_sets_each():
    from tracker.rules import rule_field

    rows = pd.DataFrame({"description": ["VERIZON 19.99", "VERIZON 80"], "source": "Bank Account",
                         "transaction_date": "2026-01-05", "amount": ["-19.99", "-80"], "classification": ""})
    rules = [
        clean_rule({"id": "w", "pattern": "Verizon", "min_amount": 19.99, "max_amount": 19.99, "category": "Mom's Wifi"}),
        clean_rule({"id": "v", "pattern": "VERIZON", "merchant": "VERIZON", "category": "Phone"}),
    ]
    assert list(rule_field(rows, rules, "category")) == ["Mom's Wifi", "Phone"]
    assert list(rule_field(rows, rules, "merchant")) == ["VERIZON", "VERIZON"]


def test_add_merchant_rule_with_a_category():
    rules = add_merchant_rule([], "Exxon", "EXXONMOBIL", "Gas")
    rules = add_merchant_rule(rules, "EXXON", "EXXON 4471")  # no category: joins the existing row
    rules = add_merchant_rule(rules, "EXXON", "EXXON CAR WASH", "Car")  # a different category: its own row
    assert [(r["merchant"], r["pattern"], r["category"]) for r in rules] == [
        ("EXXON", "EXXONMOBIL | EXXON 4471", "Gas"), ("EXXON", "EXXON CAR WASH", "Car")]
    assert rules[0]["name"] == "EXXON"


def test_bank_prefixes_are_dropped_from_patterns():
    from tracker.merchants import merchant_key

    assert merchant_key("Deposit - ACH TEKsystems, Inc. - ACH") == "TEKsystems, Inc."
    assert merchant_key("WDRL-ACH COMCAST-XFINITY 8155") == "COMCAST-XFINITY"
    assert merchant_key("Check #166") == "Check"


def test_consolidate_old_merchant_entries():
    from tracker.merchants import consolidate

    assert consolidate([{"name": "Lyft", "pattern": "LYFT *AIRPORT"}, {"name": "LYFT", "pattern": "LYFT", "category": "Travel"}]) == [
        {"name": "LYFT", "pattern": "LYFT *AIRPORT | LYFT", "category": "Travel"}]


def test_one_pattern_covers_every_ride_from_the_same_merchant():
    from tracker.merchants import merchant_key
    from tracker.rules import rule_field

    assert merchant_key("LYFT *AIRPORT 11-10") == merchant_key("LYFT *RIDE SUN 7AM") == "LYFT"
    assert merchant_key("PPY*Thriveworks") == "Thriveworks"
    assert merchant_key("AMAZON MKTPL*TW6702ER3") == "AMAZON MKTPL"
    rows = pd.DataFrame({"description": ["LYFT *AIRPORT 11-10", "LYFT *RIDE SUN 7AM"], "source": "Chase",
                         "transaction_date": "2026-01-01"})
    rules = add_merchant_rule([], "Lyft", merchant_key("LYFT *AIRPORT 11-10"))
    assert list(rule_field(rows, rules, "merchant")) == ["LYFT"] * 2


def test_extra_spaces_in_descriptions_do_not_stop_a_match():
    from tracker.rules import rule_field

    rows = pd.DataFrame({"description": ["LYFT   *AIRPORT 11-10"], "source": "Chase", "transaction_date": "2026-01-01"})
    assert list(rule_field(rows, add_merchant_rule([], "Lyft", "LYFT *AIRPORT"), "merchant")) == ["LYFT"]


def test_merchant_category_fills_in_but_earlier_rules_and_hand_edits_win(tmp_path):
    from tracker.master import save_edits

    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    body += "1,1/5/2026,,EXXONMOBIL 4471,40,,Posted,1,\n1,1/9/2026,,EXXONMOBIL 9921,35,,Posted,1,\n"
    body += "1,1/7/2026,,LYFT *RIDE,20,,Posted,1,\n"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    rules = [clean_rule({"pattern": "LYFT", "category": "Travel"})]
    save_rules(add_merchant_rule(add_merchant_rule(rules, "Exxon", "EXXONMOBIL", "Gas"), "Lyft", "LYFT", "Rides"), rules_p)
    rebuild_master(raw_p, master_p, rules_p)
    master = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert master.loc["EXXONMOBIL 4471", "Category"] == "Gas"
    assert master.loc["LYFT *RIDE", "Category"] == "Travel"  # the higher rule wins
    assert master.loc["LYFT *RIDE", "Merchant"] == "LYFT"
    # A hand-picked Category stays.
    m = build_master(load_raw(raw_p, master_p), load_rules(rules_p))
    m.loc[m["Description"] == "EXXONMOBIL 9921", "Category"] = "Car"
    save_edits(m, raw_p, master_p, rules_p)
    master = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert master.loc["EXXONMOBIL 9921", "Category"] == "Car" and master.loc["EXXONMOBIL 4471", "Category"] == "Gas"


def test_merchants_in_category():
    from tracker.merchants import merchants_in_category

    master = pd.DataFrame(
        {
            "Merchant": ["EXXON", "EXXON", "SHELL", "AMAZON", ""],
            "Category": ["Gas", "Gas", "Gas", "Shopping", "Gas"],
            "Outgoing": [40.0, 35.0, 30.0, 12.0, 5.0],
            "Incoming": [None, None, None, None, None],
        }
    )
    rules = add_merchant_rule(add_merchant_rule([], "Exxon", "EXXON", "Gas"), "Mobil", "MOBIL", "Gas")
    got = merchants_in_category(master, rules, "Gas")
    assert list(got["Merchant"]) == ["EXXON", "SHELL", "MOBIL"]
    assert list(got["Transactions"]) == [2, 1, 0] and got.loc[0, "Outgoing"] == 75.0
    assert list(got["Set by rule"]) == [True, False, True]


def test_filter_needs_merchant_groups():
    from tracker.merchant_inbox import filter_groups

    groups = pd.DataFrame({"Pattern": ["LYFT", "Check"], "Example": ["LYFT   *RIDE SUN 7AM", "Check #174"],
                           "Suggested": ["LYFT", "CHECK"]})
    assert list(filter_groups(groups, "lyft *ride")["Pattern"]) == ["LYFT"]
    assert list(filter_groups(groups, "#174")["Pattern"]) == ["Check"]
    assert len(filter_groups(groups, "")) == 2


def test_merchant_patterns_are_listed_once():
    from tracker.merchants import clean_merchant

    assert clean_merchant({"name": "x", "pattern": "National Grid | national  grid | NGRID"})["pattern"] == "National Grid | NGRID"


def test_old_merchant_list_moves_into_rules_with_a_backup(tmp_path):
    import json

    from tracker.migrate import migrate_and_check, migrate_merchants

    raw_p, master_p, rules_p = setup(tmp_path)
    rules_p.write_text(json.dumps({
        "version": 2,
        "rules": [{"id": "v", "name": "Phone", "pattern": "Verizon", "category": "Phone", "merchant": ""},
                  {"id": "a", "name": "AMAZON", "pattern": "AMAZON MKTPL | Amazon.com", "category": "Shopping",
                   "merchant": "AMAZON"}],
        "merchants": [{"name": "Verizon", "pattern": "VZWRLSS | Verizon", "category": "Bills"},
                      {"name": "Amazon", "pattern": "Amazon.com | AMAZON MKTPL"},
                      {"name": "Venmo", "pattern": "VENMO"}],
        "not_merchants": ["check"],
    }))
    original = rules_p.read_text()
    result = migrate_and_check(rules_p, load_raw(raw_p, master_p))
    assert result["backup"].read_text() == original
    assert result["moved"] == 3 and result["rules"] == 2  # AMAZON already had the same rule
    assert result["changed"].empty  # every transaction keeps its Merchant and Category
    data = json.loads(rules_p.read_text())
    assert "merchants" not in data and data["not_merchants"] == ["check"]
    assert [(r["merchant"], r["category"]) for r in data["rules"]] == [
        ("", "Phone"), ("AMAZON", "Shopping"), ("VERIZON", "Bills"), ("VENMO", "")]
    assert migrate_merchants(rules_p) is None  # only once


def test_transfers_between_your_accounts_do_not_need_a_merchant():
    master = pd.DataFrame({"Description": ["CAMBRIDGE SAVINGS BANK", "CAMBRIDGE SAVINGS BANK", "LYFT *RIDE"],
                           "Merchant": "", "Outgoing": [100.0, None, 20.0], "Incoming": [None, 100.0, None],
                           "Transfer": ["To Bank B", "From Bank A", ""]})
    assert list(needs_merchant(master, [])["Pattern"]) == ["LYFT"]


def test_rule_limits_read_in_a_few_words():
    from tracker.rules_tab import limits

    assert limits(clean_rule({"pattern": "Verizon", "min_amount": 14.99, "max_amount": 24.99, "company": "Bank Account",
                              "category": "x"})) == "$14.99–$24.99 · only Bank Account"
    assert limits(clean_rule({"pattern": "HULU", "min_amount": 19.99, "max_amount": 19.99, "start": "2025-12-11",
                              "category": "x"})) == "$19.99 · from 12/11/2025"
    assert limits(clean_rule({"pattern": "HULU", "category": "x"})) == ""
