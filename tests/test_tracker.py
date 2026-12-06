import io
from pathlib import Path

from tracker.importers import read_amazon_csv
from tracker.master import add_to_master, load_raw
from tracker.spending import match_credits_to_sales, spending_by_year

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data" / "amazon_sample.csv"

HEADER = "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"


def csv(body: str):
    return read_amazon_csv(io.StringIO(HEADER + body))


def test_payment_cancels_matching_sale():
    df = csv(
        "10/18/2026,10/18/2026,Payment Thank You-Mobile,,Payment,44.94,\n"
        "10/12/2026,10/13/2026,AMAZON MKTPL*5P1G23Z41,Shopping,Sale,-44.94,\n"
        "10/10/2026,10/11/2026,Amazon.com*X,Shopping,Sale,-10.00,\n"
    )
    yearly = spending_by_year(df)
    assert yearly.to_dict("records") == [{"year": 2026, "spent": 10.00}]


def test_unmatched_payment_is_ignored():
    df = csv(
        "10/28/2026,10/28/2026,Payment Thank You-Mobile,,Payment,113.62,\n"
        "10/26/2026,10/27/2026,Amazon.com*X,Shopping,Sale,-39.90,\n"
    )
    assert spending_by_year(df)["spent"].tolist() == [39.90]
    assert "ignored payment" in match_credits_to_sales(df)["status"].tolist()


def test_credit_only_cancels_one_sale():
    df = csv(
        "10/18/2026,10/18/2026,Amazon return,,Return,20.00,\n"
        "10/12/2026,10/13/2026,Amazon.com*A,Shopping,Sale,-20.00,\n"
        "10/11/2026,10/12/2026,Amazon.com*B,Shopping,Sale,-20.00,\n"
    )
    assert spending_by_year(df)["spent"].tolist() == [20.00]


def test_credit_does_not_cancel_a_later_sale():
    df = csv(
        "10/18/2026,10/18/2026,Amazon.com*A,Shopping,Sale,-20.00,\n"
        "10/12/2026,10/12/2026,Payment Thank You-Mobile,,Payment,20.00,\n"
    )
    assert spending_by_year(df)["spent"].tolist() == [20.00]


def test_unmatched_return_lowers_spending():
    df = csv(
        "01/05/2026,01/06/2026,Amazon return,,Return,15.00,\n"
        "01/03/2026,01/04/2026,Amazon.com*A,Shopping,Sale,-50.00,\n"
    )
    assert spending_by_year(df)["spent"].tolist() == [35.00]


def test_spending_split_by_year():
    yearly = spending_by_year(read_amazon_csv(SAMPLE))
    assert yearly["year"].tolist() == [2025, 2026]
    assert yearly["spent"].tolist() == [177.60, 202.36]


def test_master_skips_duplicates_but_keeps_identical_purchases(tmp_path):
    raw = tmp_path / "raw.csv"
    master = tmp_path / "master.csv"
    rows = csv(
        "10/25/2026,10/26/2026,Amazon.com*A,Shopping,Sale,-4.19,\n"
        "10/25/2026,10/26/2026,Amazon.com*A,Shopping,Sale,-4.19,\n"
    )
    assert add_to_master(rows, raw, master) == (2, 0)
    assert add_to_master(rows, raw, master) == (0, 2)
    assert len(load_raw(raw, master)) == 2
    assert spending_by_year(load_raw(raw, master))["spent"].tolist() == [8.38]


def test_spending_split_by_month():
    from tracker.spending import spending_by_month

    monthly = spending_by_month(read_amazon_csv(SAMPLE))
    assert monthly["date_character"].tolist() == [
        "2025 November", "2025 December", "2026 September", "2026 October", "2026 November",
    ]
    # October: 10.61 + 39.90 + 8.47 + 50.45 + 4.19; the 44.94 sale is cancelled.
    assert monthly["spent"].tolist() == [22.10, 155.50, 73.11, 113.62, 15.63]
