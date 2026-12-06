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
        {"Used": "Mom's wifi", "Also matches": "Phone", "Rows": 1, "Example": "VERIZON 19.99", "Same result": False,
         "Exception": True, "Used id": "b", "Other id": "a"}  # an amount exception: on purpose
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
         "Same result": False, "Exception": False, "Used id": "v", "Other id": "w"}
    ]


def test_duplicate_rows_are_found_and_merged_keeping_price_history():
    from tracker.checks import duplicate_groups, merge_effect, merge_rules

    rules = [
        clean_rule({"id": "old", "pattern": "WDRL-ACH COMCAST", "category": "Utilities", "company": "Bank Account",
                    "start": "2024-07-22", "end": "2025-05-20", "source": "detected", "detected_key": "Bank Account|WDRL-ACH COMCAST",
                    "price_history": [{"date": "2024-07-22", "amount": 80}]}),
        clean_rule({"id": "new", "pattern": "Comcast", "category": "Utilities", "merchant": "COMCAST", "company": "Bank Account",
                    "start": "2025-12-11", "source": "detected", "detected_key": "Bank Account|COMCAST",
                    "price_history": [{"date": "2025-12-11", "amount": 95}]}),
        clean_rule({"id": "m", "pattern": "COMCAST | COMCAST-XFINITY", "merchant": "COMCAST", "category": "Utilities"}),
        # A narrower row that sets something more is an exception, not a duplicate.
        clean_rule({"id": "prime", "pattern": "AMAZON PRIME", "category": "Subscription"}),
        clean_rule({"id": "amzn", "pattern": "AMAZON", "merchant": "AMAZON"}),
        # Different amounts are different things.
        clean_rule({"id": "apt", "pattern": "Commerce Insurance", "category": "Insurance", "min_amount": 14, "max_amount": 25}),
        clean_rule({"id": "car", "pattern": "Commerce Insurance", "category": "Insurance", "min_amount": 86, "max_amount": 152}),
    ]
    assert duplicate_groups(rules) == [["old", "new", "m"]]
    merged, dropped = merge_rules(rules, ["old", "new", "m"])
    one = merged[0]
    assert len(merged) == 5 and one["id"] == "new"
    assert (one["pattern"], one["merchant"], one["category"], one["company"]) == ("Comcast", "COMCAST", "Utilities", "")
    assert one["start"] is None and [e["amount"] for e in one["price_history"]] == [80, 95]
    assert dropped == ["Bank Account|WDRL-ACH COMCAST"]
    rows = pd.DataFrame({"description": ["WDRL-ACH COMCAST 1", "COMCAST-XFINITY 2"], "source": "Bank Account",
                         "transaction_date": ["2024-08-01", "2025-07-01"], "amount": ["-80", "-90"], "classification": ""})
    # Before: row 2 got Utilities from the merchant row; after: from the merged one. Nothing changes.
    assert merge_effect(rows, rules, ["old", "new", "m"]) == 0
