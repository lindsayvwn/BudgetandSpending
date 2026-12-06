import pandas as pd

from tracker.checks import merchant_overlaps, merge_names, rule_overlaps, similar_names
from tracker.rules import clean_rule

ROWS = pd.DataFrame(
    {
        "description": ["EXXONMOBIL 4471", "VERIZON 19.99", "VERIZON WIRELESS", "SHELL OIL 5521"],
        "source": "Bank Account",
        "transaction_date": "2026-01-05",
        "amount": ["-40", "-19.99", "-80", "-35"],
        "classification": ["", "", "", ""],
    }
)


def test_similar_names_catch_misspellings_but_not_different_merchants():
    assert similar_names(["Exon", "EXXON"]) == [("EXON", "EXXON")]
    # The name on more rows is the one kept.
    assert similar_names(["EXXON", "EXON"], {"EXON": 9, "EXXON": 1}) == [("EXXON", "EXON")]
    assert similar_names(["Amazon", "Amazon Video", "Chase", "Chase Credit", "Shell", "Exxon"]) == []


def test_merge_moves_patterns_and_rules():
    merchants = [{"name": "EXXON", "pattern": "EXXONMOBIL"}, {"name": "Exon", "pattern": "EXON GAS"}]
    rules = [clean_rule({"id": "g", "pattern": "EXON", "category": "Gas", "merchant": "exon"})]
    new_m, new_r = merge_names(merchants, rules, "EXON", "EXXON")
    assert new_m == [{"name": "EXXON", "pattern": "EXXONMOBIL | EXON GAS", "category": ""}]
    assert new_r[0]["merchant"] == "EXXON"


def test_rule_overlaps_show_which_rule_wins():
    rules = [
        clean_rule({"id": "a", "name": "Phone", "pattern": "VERIZON", "category": "Phone"}),
        clean_rule({"id": "b", "name": "Mom's wifi", "pattern": "VERIZON", "min_amount": 19.99, "max_amount": 19.99,
                    "category": "Mom's Wifi"}),
        clean_rule({"id": "c", "name": "Gas", "pattern": "SHELL", "category": "Gas"}),
    ]
    got = rule_overlaps(ROWS, rules)
    assert got.to_dict("records") == [
        {"Used": "Mom's wifi", "Also matches": "Phone", "Rows": 1, "Example": "VERIZON 19.99", "Same result": False}
    ]
    assert len(rule_overlaps(ROWS, rules, only="c")) == 0


def test_merchant_overlaps():
    merchants = [{"name": "VERIZON", "pattern": "VERIZON"}, {"name": "VERIZON WIFI", "pattern": "VERIZON WIRELESS"}]
    got = merchant_overlaps(ROWS, merchants)
    assert got.to_dict("records") == [
        {"Used": "VERIZON", "Also matches": "VERIZON WIFI", "Rows": 1, "Example": "VERIZON WIRELESS"}
    ]
