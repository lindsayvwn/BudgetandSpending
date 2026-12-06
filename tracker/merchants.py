"""Merchant names: which business a transaction is with.

The bank's Description is messy ("WDRL-POS VZWRLSS*APOCC V 899", "Amazon.com*A12B"),
so you teach the app once: "descriptions containing VZWRLSS or VERIZON are
VERIZON". That is a spending rule with Set Merchant to VERIZON, and it fills
the master sheet's Merchant column (and, if the rule sets one, the Category).

(The master sheet already has a Company column, which is the card or bank
account a row came from, so these are called merchants.)

Stored in data/rules.json with your rules, so they stay off GitHub. The file
also keeps "not_merchants": description texts that are not a business
(checks, transfers), so they aren't listed as needing one.

Merchant names are kept in capitals ("Exxon" is saved as EXXON), so the same
business is always spelled one way.
"""

from __future__ import annotations

import re

import pandas as pd

from .text import merchant_pattern
from .rules import PATTERN_SEPARATOR, clean_rule, has_amount_limit, join_patterns, patterns

# Words banks put in front of the real name.
_BANK_PREFIXES = [
    r"WDRL-POS", r"WDRL-ACH", r"WDRL", r"DEPOSIT\s*-\s*ACH", r"DEPOSIT", r"POS PURCHASE", r"POS",
    r"ACH DEBIT", r"ACH CREDIT", r"ACH", r"DEBIT CARD PURCHASE", r"PURCHASE", r"RECURRING",
    r"SQ", r"TST", r"PAYPAL", r"PPY", r"PP", r"DD", r"SP", r"IC", r"CHECKCARD", r"DBT", r"ONLINE",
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
    """name, pattern and an optional default category ("" for none)."""
    name = str(item.get("name") or "").strip().upper()  # kept in capitals, like EXXON
    seen: set[str] = set()
    parts = []
    for part in str(item.get("pattern") or "").split(PATTERN_SEPARATOR):
        if part.strip() and " ".join(part.split()).casefold() not in seen:
            seen.add(" ".join(part.split()).casefold())
            parts.append(part)
    pattern = join_patterns(parts)  # each text once, so "National Grid | National Grid" can't happen
    category = item.get("category")
    category = "" if category is None or (isinstance(category, float) and pd.isna(category)) else str(category).strip()
    return {"name": name, "pattern": pattern, "category": category}


def strip_bank_prefix(description: str) -> str:
    """Drop words banks put in front of the name: "WDRL-POS VZWRLSS*APOCC" -> "VZWRLSS*APOCC"."""
    return _PREFIX_RE.sub("", str(description or "")).strip(" -*#:") or str(description or "")


def merchant_key(description: str) -> str:
    """The part of a description that names the business, used to group rows and as the pattern.

    Card processors write "MERCHANT*DETAIL" ("LYFT *AIRPORT 11-10", "LYFT *RIDE SUN 7AM"),
    so only the part before the * is kept: both become LYFT and one pattern covers every ride.
    """
    text = strip_bank_prefix(description)
    before = text.split("*", 1)[0].strip(" -#,:")
    if "*" in text and sum(ch.isalpha() for ch in before) >= 2:
        text = before
    return merchant_pattern(text).rstrip(" -*#,:")


def suggest_name(key: str) -> str:
    """A first guess at a merchant name, like "VZWRLSS" -> "VERIZON" or "TEKsystems, Inc." -> "TEKSYSTEMS"."""
    text = strip_bank_prefix(key)
    upper = text.upper()
    for short, name in _ALIASES.items():
        if upper.startswith(short):
            return name.upper()
    words = [w.strip(",.-*") for w in text.split() if any(ch.isalnum() for ch in w)]
    words = [w for w in words if w.upper() not in {"INC", "LLC", "CO", "CORP", "PAYMENT", "PMT", "BILL", "ACH"}][:2]
    name = " ".join(words).upper()
    return re.sub(r"\.(COM|NET|ORG)\b", "", name) or key.upper()


def looks_like_not_a_merchant(key: str) -> bool:
    return key.upper().strip() in _NOT_MERCHANT_WORDS or key.upper().startswith(("CHECK", "TRANSFER", "ATM"))


def needs_merchant(master: pd.DataFrame, not_merchants: list[str]) -> pd.DataFrame:
    """Rows without a merchant, grouped by the start of their description, biggest groups first.

    `master` is a build_master() sheet. Returns columns Pattern, Example, Count, Total, Suggested.
    Moves between your own accounts (the Transfer column is filled) aren't a business, so they're left out.
    """
    missing = master[master["Merchant"].fillna("").astype(str) == ""]
    if "Transfer" in missing.columns:
        missing = missing[missing["Transfer"].fillna("").astype(str) == ""]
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


def add_mapping(merchants: list[dict], name: str, pattern: str, category: str = "") -> list[dict]:
    """Add a pattern to a merchant, creating the merchant if it's new (names match ignoring case).

    A category, if given, becomes the merchant's default Category.
    """
    merchants = [clean_merchant(m) for m in merchants]
    category = str(category or "").strip()
    for m in merchants:
        if m["name"].lower() == name.strip().lower():
            existing = [p.strip() for p in m["pattern"].split(PATTERN_SEPARATOR) if p.strip()]
            if pattern.strip().lower() not in {p.lower() for p in existing}:
                m["pattern"] = join_patterns(existing + [pattern])
            if category:
                m["category"] = category
            return merchants
    return merchants + [clean_merchant({"name": name, "pattern": pattern, "category": category})]


# --- Merchants live in rules --------------------------------------------------


def _plain(rule: dict) -> bool:
    """A rule that is only "Description contains X": no company, Classification, amount or dates."""
    return (rule["match"] == "contains" and bool(rule["pattern"]) and not rule["company"] and not rule["classification"]
            and not has_amount_limit(rule) and not rule["start"] and not rule["end"])


def plain_merchant_names(rules: list[dict]) -> set[str]:
    """Merchants with a plain row (Description contains, no company, amount or dates), which a new text joins."""
    return {r["merchant"] for r in (clean_rule(r) for r in rules) if r["merchant"] and _plain(r)}


def merchant_names_in(rules: list[dict]) -> list[str]:
    """Every merchant name the rules set, A to Z, once each."""
    return sorted({clean_rule(r)["merchant"] for r in rules} - {""})


def add_merchant_rule(rules: list[dict], name: str, pattern: str, category: str = "") -> list[dict]:
    """Say that descriptions containing `pattern` are merchant `name` (and, if given, Category `category`).

    The text is added to a plain rule that already sets that merchant (and that Category, when one
    is given), so one merchant doesn't end up as many rules. Otherwise a new rule is added at the
    end of the list.
    """
    rules = [clean_rule(r) for r in rules]
    name, pattern, category = name.strip().upper(), pattern.strip(), str(category or "").strip()
    if not name or not pattern:
        return rules
    for r in rules:
        if r["merchant"] == name and _plain(r) and (not category or r["category"].casefold() == category.casefold()):
            if " ".join(pattern.split()).lower() not in patterns(r):
                r["pattern"] = join_patterns(r["pattern"].split(PATTERN_SEPARATOR) + [pattern])
            return rules
    return rules + [clean_rule({"name": name, "pattern": pattern, "merchant": name, "category": category})]


def consolidate(merchants: list[dict]) -> list[dict]:
    """Fold old merchant-list entries with the same name into one (patterns combined, first default Category kept)."""
    out: list[dict] = []
    for m in (clean_merchant(m) for m in merchants):
        same = next((o for o in out if o["name"] == m["name"]), None)
        if same is None:
            out.append(m)
            continue
        for pattern in m["pattern"].split(PATTERN_SEPARATOR):
            if pattern.strip():
                merged = add_mapping([same], same["name"], pattern.strip())
                same["pattern"] = merged[0]["pattern"]
        same["category"] = same["category"] or m["category"]
    return out


def merchants_in_category(master: pd.DataFrame, rules: list[dict], category: str) -> pd.DataFrame:
    """Merchants with transactions in `category` on the master sheet, most rows first.

    The master sheet's Category is final (hand edits, then rules, then the statement), so this
    is where each merchant's spending lands. Merchants whose rule sets `category` but have no
    such rows are listed too; "Set by rule" is ticked for those whose rule sets it.
    """
    columns = ["Merchant", "Transactions", "Outgoing", "Incoming", "Set by rule"]
    by_rule = {r["merchant"] for r in (clean_rule(r) for r in rules)
               if r["merchant"] and r["category"].casefold() == category.casefold()}
    rows = master[(master["Category"].fillna("") == category) & (master["Merchant"].fillna("") != "")]
    table = (
        rows.groupby("Merchant")
        .agg(Transactions=("Merchant", "size"), Outgoing=("Outgoing", "sum"), Incoming=("Incoming", "sum"))
        .reset_index()
    )
    extra = sorted(by_rule - set(table["Merchant"]))
    if extra:
        table = pd.concat([table, pd.DataFrame({"Merchant": extra, "Transactions": 0, "Outgoing": 0.0, "Incoming": 0.0})])
    table["Set by rule"] = table["Merchant"].isin(by_rule)
    return table.sort_values(["Transactions", "Merchant"], ascending=[False, True])[columns].reset_index(drop=True)
