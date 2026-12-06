import io

import pandas as pd

from tracker.companies import AMAZON_LAYOUT, BANK_LAYOUT, DETECT, add_company, load_companies, read_statement
from tracker.importers import read_amazon_csv
from tracker.master import add_to_master

BANK = (
    "Account Number,Post Date,Check,Description,Debit,Credit,Status,Balance,Classification\n"
    "1111,12/1/2026,,Verizon,99.82,,Posted,1,BILLS\n"
    "1111,12/2/2026,,Payroll,,2000,Posted,1,PAYCHECK\n"
)
CARD = "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n11/18/2026,11/19/2026,SHELL OIL,Gas,Sale,-40.00,\n"


def test_add_company_saves_and_ignores_duplicates(tmp_path):
    path = tmp_path / "companies.json"
    assert [c["name"] for c in load_companies(path)] == ["Amazon", "Bank Account"]
    add_company(path, "Credit Union Checking", BANK_LAYOUT)
    add_company(path, "credit union checking", AMAZON_LAYOUT)
    add_company(path, "amazon", AMAZON_LAYOUT)
    companies = load_companies(path)
    assert [c["name"] for c in companies] == ["Amazon", "Bank Account", "Credit Union Checking"]
    assert companies[-1]["layout"] == BANK_LAYOUT


def test_new_companies_keep_their_name_and_layout_rules(tmp_path):
    raw_p, master_p = tmp_path / "raw.csv", tmp_path / "master.csv"
    add_to_master(read_statement(io.StringIO(BANK), "Credit Union Checking", BANK_LAYOUT)[0], raw_p, master_p)
    add_to_master(read_statement(io.StringIO(CARD), "Chase Freedom", AMAZON_LAYOUT)[0], raw_p, master_p)
    m = pd.read_csv(master_p, keep_default_na=False)
    assert sorted(m["Company"]) == ["Chase Freedom", "Credit Union Checking", "Credit Union Checking"]
    # Built-in companies get the same ids as before, so old uploads aren't duplicated.
    assert list(read_statement(io.StringIO(CARD), "Amazon", AMAZON_LAYOUT)[0]["id"]) == list(
        read_amazon_csv(io.StringIO(CARD))["id"]
    )


def test_detect_layout_from_header():
    _, layout = read_statement(io.StringIO(BANK), "Credit Union Checking", DETECT)
    assert layout == BANK_LAYOUT
    _, layout = read_statement(io.StringIO(CARD), "Chase Freedom", DETECT)
    assert layout == AMAZON_LAYOUT
    import pytest

    with pytest.raises(ValueError):
        read_statement(io.StringIO("Date,Thing\n2024-01-01,x\n"), "X", DETECT)
