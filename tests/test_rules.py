import io
import json

import pandas as pd

from tracker.importers import read_amazon_csv, read_bank_csv
from tracker.master import add_to_master, build_master, load_raw, rebuild_master, save_edits
from tracker.rules import add_price, clean_rule, load_rules, match_rules, save_rules

HEADER = "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
HULU = (
    "11/15/2025,11/15/2025,HULU 877-8244858 CA,Entertainment,Sale,-14.99,\n"
    "12/15/2025,12/15/2025,HULU 877-8244858 CA,Entertainment,Sale,-17.99,\n"
    "01/15/2026,01/15/2026,HULU 877-8244858 CA,Entertainment,Sale,-17.99,\n"
    "03/15/2026,03/15/2026,HULU 877-8244858 CA,Entertainment,Sale,-17.99,\n"
    "01/20/2026,01/20/2026,SHELL OIL 5744,Gas,Sale,-40.00,\n"
    "01/22/2026,01/22/2026,Amazon.com*A,Shopping,Sale,-9.99,\n"
)


def setup(tmp_path, rules):
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    save_rules(rules, rules_p)
    add_to_master(read_amazon_csv(io.StringIO(HEADER + HULU)), raw_p, master_p)
    return raw_p, master_p, rules_p


def categories(master):
    return dict(zip(master["Description"] + " " + master["Date"].astype(str), master["Category"]))


HULU_RULE = {
    "name": "Hulu",
    "pattern": "hulu",
    "category": "Subscription",
    "end": "2026-02-28",
    "price_history": [{"date": "2024-01-01", "amount": 14.99}, {"date": "2025-12-01", "amount": 17.99}],
}


def test_rules_file_sits_next_to_data_and_round_trips(tmp_path):
    raw_p, master_p, rules_p = setup(tmp_path, [HULU_RULE])
    assert rules_p.parent == raw_p.parent
    saved = json.loads(rules_p.read_text())
    assert saved["version"] == 2 and saved["rules"][0]["id"].startswith("r_")
    assert load_rules(rules_p) == saved["rules"]
    assert load_rules(tmp_path / "missing.json") == []


def test_rule_sets_category_within_its_dates(tmp_path):
    raw_p, master_p, _ = setup(tmp_path, [HULU_RULE])
    master = pd.read_csv(master_p, keep_default_na=False)  # the file on disk uses the rules
    cats = categories(master)
    assert cats["HULU 877-8244858 CA 2025-11-15"] == "Subscription"
    assert cats["HULU 877-8244858 CA 2026-01-15"] == "Subscription"
    # After the rule's end date the statement category comes back.
    assert cats["HULU 877-8244858 CA 2026-03-15"] == "Entertainment"
    assert cats["SHELL OIL 5744 2026-01-20"] == "Gas"


def test_first_matching_rule_wins_and_company_filter(tmp_path):
    rules = [
        {"id": "r_bank", "pattern": "amazon", "company": "Bank Account", "category": "Transfers"},
        {"id": "r_a", "pattern": "amazon.com", "match": "starts with", "category": "Online"},
        {"id": "r_b", "pattern": "amazon", "category": "Never"},
    ]
    raw_p, master_p, _ = setup(tmp_path, rules)
    m = build_master(load_raw(raw_p, master_p), load_rules(tmp_path / "rules.json"), with_rule=True)
    row = m[m["Description"] == "Amazon.com*A"].iloc[0]
    assert row["Category"] == "Online" and row["Rule"] == "r_a"
    assert (m[m["Description"].str.startswith("HULU")]["Rule"] == "").all()


def test_exact_match_ignores_case_and_rules_without_pattern_are_skipped():
    rows = pd.DataFrame(
        {
            "description": ["Netflix", "Netflix.com", "x"],
            "source": ["Amazon"] * 3,
            "transaction_date": ["2026-01-01"] * 3,
        }
    )
    rules = [clean_rule({"id": "r_0", "pattern": "", "category": "X"}),
             clean_rule({"id": "r_1", "pattern": "NETFLIX", "match": "exact", "category": "Subscription"})]
    assert list(match_rules(rows, rules)) == ["r_1", "", ""]


def test_hand_picked_category_beats_rule_and_rule_changes_reach_other_rows(tmp_path):
    raw_p, master_p, rules_p = setup(tmp_path, [HULU_RULE])
    m = build_master(load_raw(raw_p, master_p), load_rules(rules_p))
    nov = m.index[(m["Description"].str.startswith("HULU")) & (m["Date"].astype(str) == "2025-11-15")][0]
    dec = m.index[(m["Description"].str.startswith("HULU")) & (m["Date"].astype(str) == "2025-12-15")][0]
    m.loc[nov, "Category"] = "Streaming"
    save_edits(m, raw_p, master_p)
    stored = load_raw(raw_p, master_p).set_index("id")
    assert stored.loc[nov, "category_override"] == "Streaming"
    # Leaving a rule's category alone does not lock it in as a hand-picked one.
    assert stored.loc[dec, "category_override"] == ""

    changed = load_rules(rules_p)
    changed[0]["category"] = "Streaming services"
    save_rules(changed, rules_p)
    rebuild_master(raw_p, master_p)
    cats = categories(pd.read_csv(master_p, keep_default_na=False))
    assert cats["HULU 877-8244858 CA 2025-11-15"] == "Streaming"
    assert cats["HULU 877-8244858 CA 2025-12-15"] == "Streaming services"


def test_without_rules_file_nothing_changes(tmp_path):
    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    add_to_master(read_amazon_csv(io.StringIO(HEADER + HULU)), raw_p, master_p)
    m = build_master(load_raw(raw_p, master_p), with_rule=True)
    assert (m["Rule"] == "").all()
    assert set(m["Category"]) == {"Entertainment", "Gas", "Shopping"}


def test_bank_rows_get_rules_too(tmp_path):
    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    save_rules([{"pattern": "astound", "category": "Internet"}], rules_p)
    bank = (
        "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
        "4156,12/1/2026,,Astound Broadband,20,,Posted,5815.71,BILLS_UTILITIES\n"
    )
    add_to_master(read_bank_csv(io.StringIO(bank)), raw_p, master_p)
    assert pd.read_csv(master_p)["Category"].tolist() == ["Internet"]


def test_add_price_records_increase():
    rule = clean_rule({"name": "Hulu", "pattern": "hulu", "category": "Subscription",
                       "price_history": [{"date": "2024-01-01", "amount": 14.99}]})
    rule = add_price(rule, "2025-12-01", 17.99)
    assert rule["status"] == "Price changed"
    assert [e["amount"] for e in rule["price_history"]] == [14.99, 17.99]


def test_amount_limits_several_patterns_and_specific_rules_first(tmp_path):
    from tracker.rules import load_categories

    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    save_rules(
        [
            {"id": "r_phone", "pattern": "verizon | vzwrlss", "category": "Phone"},
            {"id": "r_wifi", "pattern": "verizon", "min_amount": 19.99, "max_amount": 19.99, "category": "Mom's Wifi"},
        ],
        rules_p,
        categories=["Mom's Wifi", "Phone"],
    )
    bank = (
        "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
        "4156,9/24/2025,,WDRL-POS VZWRLSS*APOCC V 899 HEATHROW,317.23,,Posted,1,BILLS\n"
        "4156,1/24/2026,,Verizon,99.82,,Posted,1,BILLS\n"
        "4156,2/10/2026,,Verizon,19.99,,Posted,1,BILLS\n"
        "4156,3/10/2026,,VERIZON FIOS,25.00,,Posted,1,BILLS\n"
    )
    add_to_master(read_bank_csv(io.StringIO(bank)), raw_p, master_p)
    m = pd.read_csv(master_p, keep_default_na=False)
    got = dict(zip(m["Outgoing"].astype(float), m["Category"]))
    assert got == {317.23: "Phone", 99.82: "Phone", 19.99: "Mom's Wifi", 25.0: "Phone"}
    assert load_categories(rules_p) == ["Mom's Wifi", "Phone"]
    # Saving rules again keeps the categories and the amounts.
    save_rules(load_rules(rules_p), rules_p)
    assert load_categories(rules_p) == ["Mom's Wifi", "Phone"]
    assert load_rules(rules_p)[1]["min_amount"] == 19.99


def test_min_only_amount_limit():
    rows = pd.DataFrame(
        {
            "description": ["SHELL 1", "SHELL 2"],
            "source": ["Bank Account"] * 2,
            "transaction_date": ["2026-01-01"] * 2,
            "amount": [-10.0, -60.0],
        }
    )
    rules = [clean_rule({"id": "r_big", "pattern": "shell", "min_amount": 50, "category": "Road trip"})]
    assert list(match_rules(rows, rules)) == ["", "r_big"]


def test_rule_sets_merchant_and_paycheck_goes_to_income(tmp_path):
    from tracker.sheets import INCOME, rows_for_tab

    raw_p, master_p, rules_p = tmp_path / "raw.csv", tmp_path / "master.csv", tmp_path / "rules.json"
    save_rules([{"pattern": "DEPOSIT - ACH ACME", "category": "Paycheck", "merchant": "ACME Corp"}], rules_p)
    bank = (
        "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
        "4156,11/15/2026,,DEPOSIT - ACH ACME PAYROLL 1234,,2500,Posted,1,TRANSFER\n"
        "4156,11/16/2026,,Transfer from Venmo,,50,Posted,1,TRANSFER\n"
    )
    add_to_master(read_bank_csv(io.StringIO(bank)), raw_p, master_p)
    m = pd.read_csv(master_p, keep_default_na=False).set_index("Description")
    assert m.loc["DEPOSIT - ACH ACME PAYROLL 1234", "Merchant"] == "ACME CORP"
    assert m.loc["DEPOSIT - ACH ACME PAYROLL 1234", "Category"] == "Paycheck"
    assert m.loc["Transfer from Venmo", "Merchant"] == ""
    master = build_master(load_raw(raw_p, master_p), load_rules(rules_p))
    assert list(rows_for_tab(master, INCOME)["Description"]) == ["DEPOSIT - ACH ACME PAYROLL 1234"]


def test_old_comma_patterns_are_converted_and_commas_now_stay_in_the_text(tmp_path):
    path = tmp_path / "rules.json"
    path.write_text(json.dumps({"version": 1, "rules": [{"id": "r_1", "pattern": "verizon, vzwrlss", "category": "Phone"}]}))
    assert load_rules(path)[0]["pattern"] == "verizon | vzwrlss"
    save_rules(load_rules(path), path)
    assert load_rules(path)[0]["pattern"] == "verizon | vzwrlss"

    rows = pd.DataFrame(
        {
            "description": ["Deposit - ACH TEKsystems, Inc. - ACH", "Inc. something else"],
            "source": ["Bank Account"] * 2,
            "transaction_date": ["2026-01-01"] * 2,
        }
    )
    rule = clean_rule({"id": "r_t", "pattern": "Deposit - ACH TEKsystems, Inc. - ACH | Deposit - ACH TEKSYSTEMS",
                       "category": "Paycheck"})
    assert list(match_rules(rows, [rule])) == ["r_t", ""]


def test_classification_rule_alone_and_description_rules_win():
    rows = pd.DataFrame(
        {
            "description": ["EVERSOURCE", "NATIONAL GRID", "Netflix"],
            "source": ["Bank Account"] * 3,
            "transaction_date": ["2026-01-01"] * 3,
            "classification": ["BILLS_UTILITIES", "BILLS_UTILITIES", ""],
        }
    )
    rules = [
        clean_rule({"id": "r_util", "classification": "utilities", "category": "Utilities"}),
        clean_rule({"id": "r_grid", "pattern": "national grid", "category": "Gas bill"}),
    ]
    assert rules[0]["name"] == "Classification utilities"
    assert list(match_rules(rows, rules)) == ["r_util", "r_grid", ""]
    # Rows without a Classification column at all aren't matched by it.
    assert list(match_rules(rows.drop(columns="classification"), rules[:1])) == ["", "", ""]


def test_filter_and_merge_filtered_edits():
    from tracker.rules import clean_rule
    from tracker.rules_tab import filter_rules, merge_filtered

    a = clean_rule({"id": "a", "pattern": "Hulu", "category": "Subscription"})
    b = clean_rule({"id": "b", "pattern": "National Grid", "category": "Utilities"})
    c = clean_rule({"id": "c", "pattern": "Netflix", "category": "Subscription", "status": "Retired"})
    rules = [a, b, c]
    assert filter_rules(rules, "grid") == [b]
    assert filter_rules(rules, categories=["Subscription"]) == [a, c]
    assert filter_rules(rules, categories=["Subscription"], statuses=["Retired"]) == [c]
    shown = filter_rules(rules, categories=["Subscription"])
    # Edit a, delete c, add d: b was hidden and stays.
    a2 = {**a, "notes": "family plan"}
    d = clean_rule({"id": "d", "pattern": "Max", "category": "Subscription"})
    assert merge_filtered(rules, shown, [a2, d]) == [a2, b, d]


def test_categories_in_use_cannot_be_removed_and_standard_ones_can_be_hidden(tmp_path):
    from tracker.categories import category_users, standard_categories
    from tracker.rules import load_hidden_categories, save_hidden_categories

    rules = [{"name": "Hulu", "pattern": "HULU", "category": "Subscription"},
             {"name": "CHEWY", "pattern": "CHEWY", "merchant": "CHEWY", "category": "Nala"}]
    assert category_users("nala", rules) == ["rule CHEWY"]
    assert category_users("Subscription", rules) == ["rule Hulu"]
    assert category_users("Gas", rules) == []

    rules_p = tmp_path / "rules.json"
    save_rules(rules, rules_p)
    save_hidden_categories(rules_p, ["Gas"])
    save_rules(rules, rules_p)  # saving rules keeps the hidden list
    assert load_hidden_categories(rules_p) == ["Gas"]
    assert standard_categories(load_hidden_categories(rules_p)) == ["Paycheck", "Subscription", "Utilities"]


def test_categories_are_listed_once(tmp_path):
    import json

    from tracker.categories import merge_categories
    from tracker.rules import load_categories

    rules_p = tmp_path / "rules.json"
    rules_p.write_text(json.dumps({"version": 2, "rules": [], "categories": ["Utilities", "Nala", "nala ", "Rent"]}))
    assert load_categories(rules_p) == ["Nala", "Rent"]  # Utilities is standard now
    save_rules([], rules_p)  # the next save cleans the file
    assert json.loads(rules_p.read_text())["categories"] == ["Nala", "Rent"]
    assert merge_categories(["Utilities", "Gas"], ["utilities", "Rent", ""], ["GAS "]) == ["Gas", "Rent", "Utilities"]


def test_renaming_a_category_reaches_rules_lists_and_hand_picked_rows(tmp_path):
    import io

    from tracker.categories import rename_category
    from tracker.importers import read_bank_csv
    from tracker.master import add_to_master, load_raw, rename_override, set_override

    rules = [{"name": "Chewy", "pattern": "CHEWY", "merchant": "CHEWY", "category": "nala"},
             {"name": "Hulu", "pattern": "HULU", "category": "Subscription"}]
    new_rules, custom, hidden = rename_category("Nala", "Dog", rules, ["Nala", "Trips"], [])
    assert [r["category"] for r in new_rules] == ["Dog", "Subscription"]
    assert custom == ["Trips", "Dog"] and hidden == []
    # A standard category: the old name is hidden and the new one is yours.
    new_rules, custom, hidden = rename_category("Subscription", "Streaming", rules, [], [])
    assert new_rules[1]["category"] == "Streaming" and custom == ["Streaming"] and hidden == ["Subscription"]

    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    body = "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    body += "1,1/5/2026,,CHEWY 1,40,,Posted,1,\n1,1/6/2026,,CHEWY 2,35,,Posted,1,\n"
    add_to_master(read_bank_csv(io.StringIO(body)), raw_p, master_p)
    raw = load_raw(raw_p, master_p)
    raw.loc[raw["description"] == "CHEWY 1", "category_override"] = "Nala"
    raw.to_csv(raw_p, index=False)
    ids = rename_override("nala", "Dog", raw_p, master_p)
    raw = load_raw(raw_p, master_p).set_index("description")
    assert len(ids) == 1 and raw.loc["CHEWY 1", "category_override"] == "Dog" and raw.loc["CHEWY 2", "category_override"] == ""
    set_override(ids, "Nala", raw_p, master_p)  # Undo
    assert load_raw(raw_p, master_p).set_index("description").loc["CHEWY 1", "category_override"] == "Nala"


def test_dismissed_warnings_are_kept_with_the_rules(tmp_path):
    from tracker.rules import load_ignored, save_ignored

    rules_p = tmp_path / "rules.json"
    assert load_ignored(rules_p) == {"names": [], "rows": [], "overlaps": []}
    save_ignored(rules_p, {"names": [["exxon", "EXON"]], "rows": [["b", "a"]], "overlaps": [["z", "y"]]})
    save_rules([{"pattern": "HULU", "category": "Subscription"}], rules_p)  # saving rules keeps them
    assert load_ignored(rules_p) == {"names": [["EXON", "EXXON"]], "rows": [["a", "b"]], "overlaps": [["y", "z"]]}
