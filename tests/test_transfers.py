import io

import pandas as pd

from tracker.companies import BANK_LAYOUT, DETECT, SIGNED_BANK_LAYOUT, read_statement
from tracker.insights import paycheck_rows, spending_rows
from tracker.master import add_to_master, build_master, load_raw
from tracker.sheets import EXPENDITURE, INCOME, TRANSFERS, rows_for_tab

SAVINGS = (
    "Date,Description,Type,Amount,Current balance,Status\n"
    "12/3/2026,CAMBRIDGE SAVINGS BANK,WITHDRAWAL,-10000,28430.62,Posted\n"
    "11/30/2026,Interest earned,INTEREST_EARNED,90.56,38430.62,Posted\n"
    "11/25/2026,TAKEDA PHARMACEU,DIRECT_DEPOSIT,3814.63,38340.06,Posted\n"
)
BANK = (
    "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    "4156,12/3/2026,,Deposit Lnielsen Transfer,,10000,Posted,17265.71,TRANSFER\n"
    "4156,12/2/2026,,Transfer from Venmo,,1450,Posted,7265.71,TRANSFER\n"
    "4156,12/1/2026,,Astound Broadband,20,,Posted,5815.71,BILLS_UTILITIES\n"
)


def _load(tmp_path):
    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    add_to_master(read_statement(io.StringIO(BANK), "Bank Account", BANK_LAYOUT)[0], raw_p, master_p)
    rows, layout = read_statement(io.StringIO(SAVINGS), "Savings", DETECT)
    assert layout == SIGNED_BANK_LAYOUT
    add_to_master(rows, raw_p, master_p)
    return build_master(load_raw(raw_p, master_p)), master_p


def test_new_file_maps_onto_master(tmp_path):
    master, master_p = _load(tmp_path)
    saved = pd.read_csv(master_p, keep_default_na=False)
    row = saved[saved["Description"] == "TAKEDA PHARMACEU"].iloc[0]
    assert row["Company"] == "Savings" and row["Date"] == "2026-11-25"
    assert float(row["Incoming"]) == 3814.63 and row["Outgoing"] == ""
    assert float(row["Balance"]) == 38340.06 and row["Classification"] == "DIRECT_DEPOSIT"
    wd = saved[saved["Description"] == "CAMBRIDGE SAVINGS BANK"].iloc[0]
    assert float(wd["Outgoing"]) == 10000 and wd["Classification"] == "WITHDRAWAL"


def test_withdrawal_pairs_with_deposit_in_other_bank(tmp_path):
    master, _ = _load(tmp_path)
    by_desc = master.set_index("Description")["Transfer"]
    assert by_desc["CAMBRIDGE SAVINGS BANK"] == "To Bank Account, 12/3/2026"
    assert by_desc["Deposit Lnielsen Transfer"] == "From Savings, 12/3/2026"
    # Nothing else is paired, and both rows stay on the sheet.
    assert (by_desc != "").sum() == 2
    assert set(rows_for_tab(master, TRANSFERS)["Description"]) == {"CAMBRIDGE SAVINGS BANK", "Deposit Lnielsen Transfer"}
    assert "Deposit Lnielsen Transfer" not in set(rows_for_tab(master, EXPENDITURE)["Description"])
    # Transfers count as neither spending nor a paycheck; the direct deposit is a paycheck.
    assert "CAMBRIDGE SAVINGS BANK" not in set(spending_rows(master)["Description"])
    assert set(paycheck_rows(master)["Description"]) == {"TAKEDA PHARMACEU"}
    assert set(rows_for_tab(master, INCOME)["Description"]) == {"TAKEDA PHARMACEU"}


def test_no_pair_within_one_company_or_far_apart(tmp_path):
    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    same = BANK + "4156,12/3/2026,,Transfer out,10000,,Posted,0,TRANSFER\n"
    add_to_master(read_statement(io.StringIO(same), "Bank Account", BANK_LAYOUT)[0], raw_p, master_p)
    far = SAVINGS.replace("12/3/2026", "12/20/2026")
    add_to_master(read_statement(io.StringIO(far), "Savings", DETECT)[0], raw_p, master_p)
    master = build_master(load_raw(raw_p, master_p))
    assert (master["Transfer"] != "").sum() == 0
