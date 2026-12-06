"""Merchant names: which business a transaction is with.

The bank's Description is messy ("WDRL-POS VZWRLSS*APOCC V 899", "Amazon.com*A12B"),
so you teach the app once: "descriptions containing VZWRLSS or VERIZON are
Verizon". Those mappings fill the master sheet's Merchant column.

(The master sheet already has a Company column, which is the card or bank
account a row came from, so these are called merchants.)

Stored in data/rules.json next to your rules, so they stay off GitHub:

* "merchants": [{"name": "Verizon", "pattern": "verizon | vzwrlss"}, ...]
  Patterns are case-insensitive "contains" checks, separated by |.
* "not_merchants": ["check", "transfer from"] — description patterns that
  are not a business (checks, transfers), so they aren't listed as needing one.

A spending rule's own "Set Merchant to" wins over these mappings.
"""

from __future__ import annotations

import re

import pandas as pd

from .text import merchant_pattern
from .rules import PATTERN_SEPARATOR, join_patterns, match_rules

# Words banks put in front of the real name.
_BANK_PREFIXES = [
    r"WDRL-POS", r"WDRL-ACH", r"WDRL", r"DEPOSIT\s*-\s*ACH", r"DEPOSIT", r"POS PURCHASE", r"POS",
    r"ACH DEBIT", r"ACH CREDIT", r"ACH", r"DEBIT CARD PURCHASE", r"PURCHASE", r"RECURRING",
    r"SQ", r"TST", r"PAYPAL", r"PP", r"CHECKCARD", r"DBT", r"ONLINE",
]
_PREFIX_RE = re.compile(r"^(?:(?:" + "|".join(_BANK_PREFIXES) + r")\b[\s*#:-]*)+", re.IGNORECASE)

# Well-known short forms, so the first suggestion is already right.
_ALIASES = {
    "VZWRLSS": "Verizon",
    "VZW": "Verizon",
    "AMZN": "Amazon",
    "AMAZON MKTPL": "Amazon",
    "AMAZON.COM": "Amazon",
    "AMAZON PRIME": "Amazon",
    "WM SUPERCENTER": "Walmart",
    "WAL-MART": "Walmart",
}

# Descriptions that usually aren't a business.
_NOT_MERCHANT_WORDS = {"CHECK", "TRANSFER", "TRANSFER FROM", "TRANSFER TO", "ATM", "ATM WITHDRAWAL",
                       "DEPOSIT", "INTEREST", "FEE", "SERVICE FEE", "ONLINE TRANSFER", "MOBILE DEPOSIT",
                       "PAYMENT THANK YOU", "AUTOPAY"}


def clean_merchant(item: dict) -> dict:
    name = str(item.get("name") or "").strip()
    pattern = join_patterns(str(item.get("pattern") or "").split(PATTERN_SEPARATOR))
    return {"name": name, "pattern": pattern}


def merchant_names(rows: pd.DataFrame, merchants: list[dict] | None) -> pd.Series:
    """The merchant name for each raw row (columns description, source, transaction_date), or ""."""
    items = [clean_merchant(m) for m in merchants or []]
    as_rules = [
        {"id": f"m{i}", "pattern": m["pattern"], "category": m["name"], "match": "contains"}
        for i, m in enumerate(items)
        if m["name"] and m["pattern"]
    ]
    by_id = {r["id"]: r["category"] for r in as_rules}
    return match_rules(rows, as_rules).map(lambda rid: by_id.get(rid, ""))


def strip_bank_prefix(description: str) -> str:
    """Drop words banks put in front of the name: "WDRL-POS VZWRLSS*APOCC" -> "VZWRLSS*APOCC"."""
    return _PREFIX_RE.sub("", str(description or "")).strip(" -*#:") or str(description or "")


def merchant_key(description: str) -> str:
    """The part of a description that names the business, used to group rows and as the pattern."""
    return merchant_pattern(strip_bank_prefix(description)).rstrip(" -*#,:")


def suggest_name(key: str) -> str:
    """A first guess at a merchant name, like "VZWRLSS" -> "Verizon" or "TEKsystems, Inc." -> "Teksystems"."""
    text = strip_bank_prefix(key)
    upper = text.upper()
    for short, name in _ALIASES.items():
        if upper.startswith(short):
            return name
    words = [w.strip(",.-*") for w in text.split() if any(ch.isalnum() for ch in w)]
    words = [w for w in words if w.upper() not in {"INC", "LLC", "CO", "CORP", "PAYMENT", "PMT", "BILL", "ACH"}][:2]
    name = " ".join(words).title()
    return re.sub(r"\.(Com|Net|Org)\b", "", name) or key


def looks_like_not_a_merchant(key: str) -> bool:
    return key.upper().strip() in _NOT_MERCHANT_WORDS or key.upper().startswith(("CHECK", "TRANSFER", "ATM"))


def needs_merchant(master: pd.DataFrame, not_merchants: list[str]) -> pd.DataFrame:
    """Rows without a merchant, grouped by the start of their description, biggest groups first.

    `master` is a build_master() sheet. Returns columns Pattern, Example, Count, Total, Suggested.
    """
    missing = master[master["Merchant"].fillna("").astype(str) == ""]
    if missing.empty:
        return pd.DataFrame(columns=["Pattern", "Example", "Count", "Total", "Suggested", "Not a merchant?"])
    blocked = [p.lower() for p in not_merchants if p.strip()]
    description = missing["Description"].fillna("").astype(str)
    if blocked:
        keep = ~description.str.lower().apply(lambda d: any(b in d for b in blocked))
        missing, description = missing[keep], description[keep]
    keys = description.map(merchant_key)
    keys = keys.where(keys != "", description.str.split().str[0].fillna(""))
    amount = missing["Outgoing"].fillna(missing["Incoming"]).fillna(0)
    groups = (
        pd.DataFrame({"Pattern": keys, "Example": description, "Total": amount})
        .groupby("Pattern", as_index=False)
        .agg(Example=("Example", "first"), Count=("Example", "size"), Total=("Total", "sum"))
    )
    groups = groups[groups["Pattern"] != ""]
    groups["Suggested"] = groups["Pattern"].map(suggest_name)
    groups["Not a merchant?"] = groups["Pattern"].map(looks_like_not_a_merchant)
    return groups.sort_values(["Count", "Total"], ascending=False).reset_index(drop=True)


def add_mapping(merchants: list[dict], name: str, pattern: str) -> list[dict]:
    """Add a pattern to a merchant, creating the merchant if it's new (names match ignoring case)."""
    merchants = [clean_merchant(m) for m in merchants]
    for m in merchants:
        if m["name"].lower() == name.strip().lower():
            existing = [p.strip() for p in m["pattern"].split(PATTERN_SEPARATOR) if p.strip()]
            if pattern.strip().lower() not in {p.lower() for p in existing}:
                m["pattern"] = join_patterns(existing + [pattern])
            return merchants
    return merchants + [clean_merchant({"name": name, "pattern": pattern})]
