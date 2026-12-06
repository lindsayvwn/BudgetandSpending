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
    assert saved["version"] == 1 and saved["rules"][0]["id"].startswith("r_")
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
