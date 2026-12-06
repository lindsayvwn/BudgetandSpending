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
    assert m.loc["WDRL-POS VZWRLSS*APOCC V 899 HEATHROW", "Merchant"] == "VERIZON"
    assert m.loc["Verizon", "Merchant"] == "VERIZON"
    assert m.loc["Amazon.com*CD34", "Merchant"] == "AMAZON"
    assert m.loc["VENMO - PAYMENT 1023", "Merchant"] == "VENMO"  # from the spending rule
    assert m.loc["Check #166", "Merchant"] == ""
    master = build_master(load_raw(raw_p, master_p), load_rules(rules_p), merchants=load_merchants(rules_p))
    assert needs_merchant(master, load_not_merchants(rules_p)).empty


def test_bank_prefixes_are_dropped_from_patterns():
    from tracker.merchants import merchant_key

    assert merchant_key("Deposit - ACH TEKsystems, Inc. - ACH") == "TEKsystems, Inc."
    assert merchant_key("WDRL-ACH COMCAST-XFINITY 8155") == "COMCAST-XFINITY"
    assert merchant_key("Check #166") == "Check"


def test_merchant_table_lists_both_sources_a_to_z_and_edits_reach_rules():
    from tracker.merchants import apply_merchant_edits, filter_merchant_table, merchant_table
    from tracker.rules import clean_rule

    merchants = [{"name": "Verizon", "pattern": "VZWRLSS"}, {"name": "Amazon", "pattern": "AMZN"}]
    rules = [
        clean_rule({"id": "w", "name": "Mom's wifi", "pattern": "Verizon", "min_amount": 19.99,
                    "max_amount": 19.99, "category": "Utilities", "merchant": "Mom's Wifi"}),
        clean_rule({"id": "p", "pattern": "DEPOSIT - ACH ACME", "category": "Paycheck", "merchant": "acme"}),
        clean_rule({"id": "h", "pattern": "HULU", "category": "Subscription"}),
    ]
    table = merchant_table(merchants, rules)
    assert [r["name"] for r in table] == ["ACME", "AMAZON", "MOM'S WIFI", "VERIZON"]
    assert table[0]["set_by"] == "Rule: DEPOSIT - ACH ACME"
    assert [r["name"] for r in filter_merchant_table(table, "wifi")] == ["MOM'S WIFI"]

    # Rename a rule's merchant, delete Amazon, add Venmo, try to change a rule's text.
    edited = [
        {"key": "n:acme", "name": "ACME Corp", "pattern": "DEPOSIT - ACH ACME"},
        {"key": "n:mom's wifi", "name": "Mom's Wifi", "pattern": "something else"},
        {"key": "n:verizon", "name": "Verizon", "pattern": "VZWRLSS|VERIZON"},
        {"key": "", "name": "Venmo", "pattern": "VENMO - PAYMENT"},
    ]
    new_m, new_r, ignored = apply_merchant_edits(merchants, rules, table, edited)
    assert new_m == [{"name": "VERIZON", "pattern": "VZWRLSS | VERIZON", "category": ""},
                     {"name": "VENMO", "pattern": "VENMO - PAYMENT", "category": ""}]
    by_id = {r["id"]: r for r in new_r}
    assert by_id["p"]["merchant"] == "ACME CORP" and by_id["w"]["pattern"] == "Verizon"
    assert ignored == ["Mom's wifi"]

    # Deleting a rule row clears the merchant but keeps the rule; hidden rows are untouched.
    shown = filter_merchant_table(table, "acme")
    new_m, new_r, _ = apply_merchant_edits(merchants, rules, shown, [])
    assert new_m == [{"name": "VERIZON", "pattern": "VZWRLSS", "category": ""}, {"name": "AMAZON", "pattern": "AMZN", "category": ""}]
    assert {r["id"]: r["merchant"] for r in new_r} == {"w": "MOM'S WIFI", "p": "", "h": ""}


def test_a_merchant_set_in_two_places_is_one_row():
    from tracker.merchants import apply_merchant_edits, consolidate, merchant_table
    from tracker.rules import clean_rule

    merchants = [{"name": "National Grid", "pattern": "National Grid"}]
    rules = [clean_rule({"id": "g", "name": "National Grid", "pattern": "National Grid", "category": "Utilities",
                         "merchant": "NATIONAL GRID"})]
    table = merchant_table(merchants, rules)
    assert len(table) == 1
    assert table[0]["set_by"] == "Merchants tab + rule National Grid" and table[0]["tabs"] == [0]
    # Renaming the one row renames both places; deleting clears both.
    new_m, new_r, _ = apply_merchant_edits(
        merchants, rules, table, [{"key": table[0]["key"], "name": "NGRID", "pattern": "National Grid"}])
    assert new_m[0]["name"] == "NGRID" and new_r[0]["merchant"] == "NGRID"
    new_m, new_r, _ = apply_merchant_edits(merchants, rules, table, [])
    assert new_m == [] and new_r[0]["merchant"] == "" and new_r[0]["category"] == "Utilities"
    # Two Merchants-tab entries with one name become one.
    assert consolidate([{"name": "Lyft", "pattern": "LYFT *AIRPORT"}, {"name": "LYFT", "pattern": "LYFT", "category": "Travel"}]) == [
        {"name": "LYFT", "pattern": "LYFT *AIRPORT | LYFT", "category": "Travel"}]


def test_new_names_use_existing_spelling_and_clashes_are_listed():
    import pandas as pd

    from tracker.merchants import apply_merchant_edits, canonical_name, merchant_clashes
    from tracker.rules import clean_rule

    assert canonical_name("amazon ", ["AMAZON"]) == "AMAZON"
    new_m, _, _ = apply_merchant_edits([{"name": "Amazon", "pattern": "AMZN"}], [], [],
                                       [{"key": "", "name": "AMAZON", "pattern": "Amazon.com"}])
    assert new_m == [{"name": "AMAZON", "pattern": "AMZN | Amazon.com", "category": ""}]

    rows = pd.DataFrame({"description": ["VERIZON 19.99", "VERIZON 80"], "source": "Bank Account",
                         "transaction_date": "2026-01-05", "amount": ["-19.99", "-80"], "classification": ""})
    rules = [clean_rule({"id": "w", "name": "Mom's wifi", "pattern": "Verizon", "min_amount": 19.99,
                         "max_amount": 19.99, "category": "Utilities", "merchant": "Mom's Wifi"})]
    clashes = merchant_clashes(rows, rules, [{"name": "Verizon", "pattern": "VERIZON"}])
    assert clashes.to_dict("records") == [
        {"Rule": "Mom's wifi", "Rule sets": "MOM'S WIFI", "Merchants tab says": "VERIZON", "Rows": 1}
    ]


def test_one_pattern_covers_every_ride_from_the_same_merchant():
    from tracker.merchants import merchant_key, merchant_names

    assert merchant_key("LYFT *AIRPORT 11-10") == merchant_key("LYFT *RIDE SUN 7AM") == "LYFT"
    assert merchant_key("PPY*Thriveworks") == "Thriveworks"
    assert merchant_key("AMAZON MKTPL*TW6702ER3") == "AMAZON MKTPL"
    rows = pd.DataFrame({"description": ["LYFT *AIRPORT 11-10", "LYFT *RIDE SUN 7AM"], "source": "Chase",
                         "transaction_date": "2026-01-01"})
    assert list(merchant_names(rows, [{"name": "Lyft", "pattern": merchant_key("LYFT *AIRPORT 11-10")}])) == ["LYFT"] * 2


def test_extra_spaces_in_descriptions_do_not_stop_a_match():
    from tracker.merchants import merchant_names

    rows = pd.DataFrame({"description": ["LYFT   *AIRPORT 11-10"], "source": "Chase", "transaction_date": "2026-01-01"})
    assert list(merchant_names(rows, [{"name": "Lyft", "pattern": "LYFT *AIRPORT"}])) == ["LYFT"]


def test_merchant_default_category_fills_in_but_rules_and_hand_edits_win(tmp_path):
    from tracker.master import save_edits

    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    body += "1,1/5/2026,,EXXONMOBIL 4471,40,,Posted,1,\n1,1/9/2026,,EXXONMOBIL 9921,35,,Posted,1,\n"
    body += "1,1/7/2026,,LYFT *RIDE,20,,Posted,1,\n"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    save_rules([{"pattern": "LYFT", "category": "Travel"}], rules_p)
    save_merchants(rules_p, add_mapping(add_mapping([], "Exxon", "EXXONMOBIL", "Gas"), "Lyft", "LYFT", "Rides"))
    rebuild_master(raw_p, master_p, rules_p)
    master = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert master.loc["EXXONMOBIL 4471", "Category"] == "Gas"
    assert master.loc["LYFT *RIDE", "Category"] == "Travel"  # the rule wins
    # A hand-picked Category stays.
    m = build_master(load_raw(raw_p, master_p), load_rules(rules_p), merchants=load_merchants(rules_p))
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
    merchants = [{"name": "Exxon", "pattern": "EXXON", "category": "Gas"},
                 {"name": "Mobil", "pattern": "MOBIL", "category": "Gas"}]
    got = merchants_in_category(master, merchants, "Gas")
    assert list(got["Merchant"]) == ["EXXON", "SHELL", "MOBIL"]
    assert list(got["Transactions"]) == [2, 1, 0] and got.loc[0, "Outgoing"] == 75.0
    assert list(got["Default Category"]) == [True, False, True]


def test_filter_needs_merchant_groups():
    from tracker.merchants_tab import filter_groups

    groups = pd.DataFrame({"Pattern": ["LYFT", "Check"], "Example": ["LYFT   *RIDE SUN 7AM", "Check #174"],
                           "Suggested": ["LYFT", "CHECK"]})
    assert list(filter_groups(groups, "lyft *ride")["Pattern"]) == ["LYFT"]
    assert list(filter_groups(groups, "#174")["Pattern"]) == ["Check"]
    assert len(filter_groups(groups, "")) == 2


def test_merchant_patterns_are_listed_once():
    from tracker.merchants import clean_merchant

    assert clean_merchant({"name": "x", "pattern": "National Grid | national  grid | NGRID"})["pattern"] == "National Grid | NGRID"
