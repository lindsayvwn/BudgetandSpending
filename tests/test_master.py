import io

import pandas as pd

from tracker.importers import read_amazon_csv
from tracker.master import MASTER_COLUMNS, add_to_master, build_master, load_raw, save_edits

HEADER = "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
ROWS = (
    "10/18/2026,10/18/2026,Payment Thank You-Mobile,,Payment,44.94,\n"
    "10/12/2026,10/13/2026,AMAZON MKTPL*5P1G23Z41,Shopping,Sale,-44.94,\n"
    "01/03/2024,01/04/2024,Amazon.com*A,Shopping,Sale,-23.79,\n"
    "10/25/2026,10/26/2026,Amazon.com*B,Shopping,Sale,-4.19,\n"
)


def paths(tmp_path):
    return tmp_path / "raw.csv", tmp_path / "master.csv"


def test_master_file_has_new_columns(tmp_path):
    raw_p, master_p = paths(tmp_path)
    add_to_master(read_amazon_csv(io.StringIO(HEADER + ROWS)), raw_p, master_p)
    master = pd.read_csv(master_p, keep_default_na=False)
    assert list(master.columns) == MASTER_COLUMNS
    # Payment and the sale it cancels are left out.
    assert len(master) == 2
    row = master[master["Spent"] == -23.79].iloc[0]
    assert row["Date"] == "2024-01-03"
    assert row["Date Character"] == "2024 January"
    assert row["Company"] == "Amazon"
    assert row["Category"] == "Shopping"
    assert row["Remuneration"] == "" and row["Merchant"] == "" and row["Notes"] == ""


def test_category_override_and_notes_survive_new_uploads(tmp_path):
    raw_p, master_p = paths(tmp_path)
    add_to_master(read_amazon_csv(io.StringIO(HEADER + ROWS)), raw_p, master_p)
    m = build_master(load_raw(raw_p, master_p))
    target = m.index[m["Spent"] == -4.19][0]
    m.loc[target, "Category"] = "Subscription"
    m.loc[target, "Notes"] = "Shoes for Dad"
    save_edits(m, raw_p, master_p)

    more = HEADER + "11/01/2026,11/02/2026,Amazon.com*C,Shopping,Sale,-9.99,\n"
    add_to_master(read_amazon_csv(io.StringIO(more)), raw_p, master_p)
    m = build_master(load_raw(raw_p, master_p))
    assert m.loc[target, "Category"] == "Subscription"
    assert m.loc[target, "Notes"] == "Shoes for Dad"
    assert len(m) == 3

    # Setting it back to the statement's category clears the override.
    m.loc[target, "Category"] = "Shopping"
    save_edits(m, raw_p, master_p)
    assert load_raw(raw_p, master_p).set_index("id").loc[target, "category_override"] == ""


def test_old_master_file_is_migrated(tmp_path):
    raw_p, master_p = paths(tmp_path)
    old = read_amazon_csv(io.StringIO(HEADER + ROWS))
    old["source"] = "Amazon card"
    old.to_csv(master_p, index=False)
    raw = load_raw(raw_p, master_p)
    assert len(raw) == 4 and set(raw["source"]) == {"Amazon"}
    add_to_master(read_amazon_csv(io.StringIO(HEADER + ROWS)), raw_p, master_p)
    assert raw_p.exists()
    assert list(pd.read_csv(master_p).columns) == MASTER_COLUMNS
