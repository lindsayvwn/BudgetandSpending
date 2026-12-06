import io

import pandas as pd

from tracker.importers import read_bank_csv
from tracker.master import add_to_master, build_master, load_raw, rebuild_master
from tracker.merchants import add_mapping, needs_merchant, suggest_name
from tracker.rules import load_merchants, load_not_merchants, load_rules, save_merchants, save_rules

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
    assert suggest_name("WDRL-POS VZWRLSS") == "Verizon"
    assert suggest_name("AMAZON MKTPL") == "Amazon"
    assert suggest_name("Amazon.com") == "Amazon"
    assert suggest_name("VENMO - PAYMENT") == "Venmo"
    assert suggest_name("DEPOSIT - ACH TEKsystems, Inc.") == "Teksystems"
    assert suggest_name("Commerce Insurance") == "Commerce Insurance"


def test_needs_merchant_groups_and_flags_checks(tmp_path):
    raw_p, master_p, _ = setup(tmp_path)
    groups = needs_merchant(build_master(load_raw(raw_p, master_p)), []).set_index("Pattern")
    assert groups.loc["Check", "Count"] == 2 and bool(groups.loc["Check", "Not a merchant?"])
    assert groups.loc["VZWRLSS*APOCC V", "Suggested"] == "Verizon"
    assert not bool(groups.loc["Verizon", "Not a merchant?"])


def test_mappings_fill_merchant_column_and_survive_rule_saves(tmp_path):
    raw_p, master_p, rules_p = setup(tmp_path)
    merchants = add_mapping([], "Verizon", "VZWRLSS")
    merchants = add_mapping(merchants, "verizon", "Verizon")
    merchants = add_mapping(merchants, "Amazon", "AMAZON")
    assert merchants[0]["pattern"] == "VZWRLSS | Verizon" and len(merchants) == 2
    save_merchants(rules_p, merchants, ["check"])
    # Saving spending rules keeps the merchant lists.
    save_rules([{"pattern": "venmo", "category": "Transfers", "merchant": "Venmo"}], rules_p)
    assert load_merchants(rules_p) == merchants and load_not_merchants(rules_p) == ["check"]
    rebuild_master(raw_p, master_p)
    m = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert m.loc["WDRL-POS VZWRLSS*APOCC V 899 HEATHROW", "Merchant"] == "Verizon"
    assert m.loc["Verizon", "Merchant"] == "Verizon"
    assert m.loc["Amazon.com*CD34", "Merchant"] == "Amazon"
    assert m.loc["VENMO - PAYMENT 1023", "Merchant"] == "Venmo"  # from the spending rule
    assert m.loc["Check #166", "Merchant"] == ""
    master = build_master(load_raw(raw_p, master_p), load_rules(rules_p), merchants=load_merchants(rules_p))
    assert needs_merchant(master, load_not_merchants(rules_p)).empty


def test_bank_prefixes_are_dropped_from_patterns():
    from tracker.merchants import merchant_key

    assert merchant_key("Deposit - ACH TEKsystems, Inc. - ACH") == "TEKsystems, Inc."
    assert merchant_key("WDRL-ACH COMCAST-XFINITY 8155") == "COMCAST-XFINITY"
    assert merchant_key("Check #166") == "Check"
