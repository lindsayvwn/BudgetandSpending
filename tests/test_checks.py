import pandas as pd

from tracker.checks import merge_names, rule_overlaps, similar_names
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


def test_merge_renames_the_merchant_on_rules():
    rules = [clean_rule({"id": "g", "pattern": "EXON", "category": "Gas", "merchant": "exon"}),
             clean_rule({"id": "h", "pattern": "HULU", "category": "Subscription"})]
    new = merge_names(rules, "EXON", "EXXON")
    assert [r["merchant"] for r in new] == ["EXXON", ""]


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


def test_merchant_rules_overlap_only_with_rules_that_set_a_merchant():
    rules = [
        clean_rule({"id": "v", "pattern": "VERIZON", "merchant": "VERIZON"}),
        clean_rule({"id": "w", "pattern": "VERIZON WIRELESS", "merchant": "VERIZON WIFI"}),
        # Sets only a Category, so it doesn't compete with the merchant rows.
        clean_rule({"id": "p", "name": "Phone", "pattern": "VERIZON", "category": "Phone"}),
    ]
    got = rule_overlaps(ROWS, rules)
    assert got.to_dict("records") == [
        {"Used": "VERIZON", "Also matches": "VERIZON WIFI", "Rows": 1, "Example": "VERIZON WIRELESS",
         "Same result": False}
    ]
