"""Find money moved between your own accounts.

When you move $10,000 from one bank to another, the first bank shows a
withdrawal and the second a deposit. Both rows stay on the master sheet, but
they are linked as a transfer pair so the move isn't counted as spending or
as income.

Two rows are a pair when:

* they come from different companies, and both are bank rows (card purchases
  and returns are never paired),
* one is money out and the other money in, for exactly the same amount,
* their dates are no more than MAX_DAYS apart, and
* at least one of them reads like a transfer: its Classification or
  Description has TRANSFER, WITHDRAWAL or DEPOSIT in it, or its Description
  names a bank.

Paychecks, direct deposits, interest and credit card payments are never paired.
Each row is paired at most once, closest dates first.
"""

from __future__ import annotations

import pandas as pd

MAX_DAYS = 4
TRANSFER_WORDS = r"TRANSFER|XFER|WITHDRAW|DEPOSIT|\bBANK\b"
NEVER_PAIRED = r"^(?:PAYCHECK|DIRECT_DEPOSIT|INTEREST|CREDIT_CA)"


def transfer_partners(rows: pd.DataFrame) -> pd.Series:
    """For raw rows (master_rows output), the id of each row's transfer partner, or ""."""
    partner = pd.Series("", index=rows.index, dtype=object)
    if rows.empty:
        return partner
    classification = rows["classification"].fillna("").astype(str).str.strip().str.upper()
    description = rows["description"].fillna("").astype(str).str.upper()
    is_bank = rows["type"].fillna("").astype(str).str.strip() == ""
    usable = is_bank & ~classification.str.contains(NEVER_PAIRED, regex=True)
    looks_like = classification.str.contains(TRANSFER_WORDS, regex=True) | description.str.contains(
        TRANSFER_WORDS, regex=True
    )
    df = pd.DataFrame(
        {
            "id": rows["id"],
            "source": rows["source"].astype(str),
            "date": pd.to_datetime(rows["transaction_date"]),
            "cents": (pd.to_numeric(rows["amount"]) * 100).round().astype("int64"),
            "looks_like": looks_like,
        }
    )[usable]
    outs, ins = df[df["cents"] < 0], df[df["cents"] > 0]
    if outs.empty or ins.empty:
        return partner
    pairs = outs.reset_index().merge(
        ins.assign(cents=-ins["cents"]).reset_index(), on="cents", suffixes=("_out", "_in")
    )
    pairs["gap"] = (pairs["date_out"] - pairs["date_in"]).dt.days.abs()
    pairs = pairs[
        (pairs["source_out"] != pairs["source_in"])
        & (pairs["gap"] <= MAX_DAYS)
        & (pairs["looks_like_out"] | pairs["looks_like_in"])
    ].sort_values(["gap", "date_out"], kind="stable")
    used: set = set()
    for _, p in pairs.iterrows():
        a, b = p["index_out"], p["index_in"]
        if a in used or b in used:
            continue
        used.update((a, b))
        partner[a], partner[b] = p["id_in"], p["id_out"]
    return partner


def transfer_labels(rows: pd.DataFrame) -> pd.Series:
    """Text for the master sheet's Transfer column, like "To Cambridge Savings, 12/3/2026"."""
    partner = transfer_partners(rows)
    by_id = rows.set_index("id")
    labels = pd.Series("", index=rows.index, dtype=object)
    for idx, other in partner[partner != ""].items():
        o = by_id.loc[other]
        o = o.iloc[0] if isinstance(o, pd.DataFrame) else o
        direction = "To" if float(rows.at[idx, "amount"]) < 0 else "From"
        when = pd.Timestamp(o["transaction_date"])
        labels[idx] = f"{direction} {o['source']}, {when.month}/{when.day}/{when.year}"
    return labels
