from datetime import date

import pandas as pd

from tracker.sheets import CARD_PAYMENTS, EXPENDITURE, INCOME, MASTER, merge_edits, rows_for_tab, sheet_of


def sheet():
    return pd.DataFrame(
        {
            "Date": [date(2026, 1, 5), date(2026, 1, 10), date(2026, 2, 1), date(2026, 2, 3), date(2026, 3, 1)],
            "Company": ["Bank Account", "Bank Account", "Bank Account", "Amazon", "Bank Account"],
            "Description": ["Payroll ACME", "Chase card", "Verizon", "Amazon.com*A", "Venmo cashout"],
            "Outgoing": [None, 500.0, 19.99, 12.5, None],
            "Incoming": [2000.0, None, None, None, 40.0],
            "Category": ["", "", "Mom's Wifi", "Shopping", "Paycheck"],
            "Notes": ["", "", "", "Shoes", ""],
            "Merchant": [""] * 5,
            "Classification": ["PAYCHECK", "CREDIT_CARD_PAYMENT", "BILLS_UTILITIES", "", "TRANSFER"],
        },
        index=["a", "b", "c", "d", "e"],
    )


def test_tabs():
    m = sheet()
    assert sheet_of(m).to_dict() == {"a": INCOME, "b": CARD_PAYMENTS, "c": EXPENDITURE, "d": EXPENDITURE, "e": INCOME}
    assert len(rows_for_tab(m, MASTER)) == 5
    m.loc["b", "Classification"] = "credit_cad_paym"
    assert list(rows_for_tab(m, CARD_PAYMENTS).index) == ["b"]


def test_merge_edits_from_several_tabs():
    m = sheet()
    expenditure = rows_for_tab(m, EXPENDITURE).copy()
    expenditure.loc["d", "Notes"] = "Gift"
    master_tab = m.copy()
    master_tab.loc["a", "Category"] = "Salary"
    merged = merge_edits(m, [expenditure, master_tab])
    assert merged.loc["d", "Notes"] == "Gift" and merged.loc["a", "Category"] == "Salary"
    assert merged.loc["c", "Category"] == "Mom's Wifi"
