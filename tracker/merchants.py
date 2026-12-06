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

A spending rule's own "Set Merchant to" wins over these mappings. Merchant
names are kept in capitals ("Exxon" is saved as EXXON), so the same business
is always spelled one way.
"""

from __future__ import annotations

import re

import pandas as pd

from .text import merchant_pattern
from .rules import PATTERN_SEPARATOR, clean_rule, join_patterns, match_rules, rule_field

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
    pattern = join_patterns(str(item.get("pattern") or "").split(PATTERN_SEPARATOR))
    category = item.get("category")
    category = "" if category is None or (isinstance(category, float) and pd.isna(category)) else str(category).strip()
    return {"name": name, "pattern": pattern, "category": category}


def _merchant_field(rows: pd.DataFrame, merchants: list[dict] | None, field: str) -> pd.Series:
    items = [clean_merchant(m) for m in merchants or []]
    as_rules = [
        {"id": f"m{i}", "pattern": m["pattern"], "category": m["name"], "match": "contains"}
        for i, m in enumerate(items)
        if m["name"] and m["pattern"]
    ]
    by_id = {f"m{i}": m[field] for i, m in enumerate(items)}
    return match_rules(rows, as_rules).map(lambda rid: by_id.get(rid, ""))


def merchant_names(rows: pd.DataFrame, merchants: list[dict] | None) -> pd.Series:
    """The merchant name for each raw row (columns description, source, transaction_date), or ""."""
    return _merchant_field(rows, merchants, "name")


def merchant_categories(rows: pd.DataFrame, merchants: list[dict] | None) -> pd.Series:
    """The default Category of the merchant each row belongs to, or ""."""
    return _merchant_field(rows, merchants, "category")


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


# --- Keeping the Merchants tab and the rules' "Set Merchant to" in step -------

MERCHANTS_TAB = "Merchants tab"


def known_names(merchants: list[dict], rules: list[dict]) -> list[str]:
    """Every merchant name in use, from the Merchants tab and from rules, first spelling wins."""
    seen: dict[str, str] = {}
    for name in [m["name"] for m in merchants] + [r.get("merchant") or "" for r in rules]:
        name = str(name).strip()
        if name and name.casefold() not in seen:
            seen[name.casefold()] = name
    return list(seen.values())


def canonical_name(name: str, names: list[str]) -> str:
    """Use the existing spelling of a merchant name, so "amazon" and "Amazon" don't become two merchants."""
    name = str(name or "").strip().upper()
    for existing in names:
        if existing.casefold() == name.casefold():
            return existing
    return name


def merchant_table(merchants: list[dict], rules: list[dict]) -> list[dict]:
    """One row per merchant mapping plus one per rule that sets a merchant, A to Z by name.

    key is "m:<index>" for a Merchants-tab mapping and "r:<rule id>" for a rule.
    """
    rows = [
        {"key": f"m:{i}", "name": m["name"], "pattern": m["pattern"], "category": m["category"],
         "set_by": MERCHANTS_TAB}
        for i, m in enumerate(clean_merchant(m) for m in merchants)
    ]
    for r in (clean_rule(r) for r in rules):
        if r["merchant"]:
            pattern = r["pattern"] or (f"Classification {r['classification']}" if r["classification"] else "")
            rows.append({"key": f"r:{r['id']}", "name": r["merchant"], "pattern": pattern,
                         "category": r["category"], "set_by": f"Rule: {r['name'] or r['pattern']}"})
    return sorted(rows, key=lambda x: (x["name"].casefold(), x["set_by"] != MERCHANTS_TAB, x["pattern"].casefold()))


def filter_merchant_table(rows: list[dict], text: str) -> list[dict]:
    text = text.strip().casefold()
    return [r for r in rows if not text or text in f"{r['name']} {r['pattern']} {r['set_by']}".casefold()]


def apply_merchant_edits(
    merchants: list[dict], rules: list[dict], shown: list[dict], edited: list[dict]
) -> tuple[list[dict], list[dict], list[str]]:
    """Apply edits from the Your merchants table to both the mappings and the rules.

    `shown` is the rows that were in the (maybe filtered) table and `edited` what came
    back (key, name, pattern and optionally category). A rule row sets that rule's "Set Merchant to"; deleting it clears the
    merchant (the rule stays). A rule's text can only change on the Spending Rules
    tab, so those edits are left out and their rule names returned.
    Returns (merchants, rules, rules whose text edit was ignored).
    """
    merchants = [clean_merchant(m) for m in merchants]
    rules = [clean_rule(r) for r in rules]
    names = known_names(merchants, rules)
    shown_keys = {r["key"] for r in shown}
    original = {r["key"]: r for r in shown}
    by_key = {r["key"]: r for r in edited if r.get("key")}
    ignored = []

    new_merchants = []
    for i, m in enumerate(merchants):
        key = f"m:{i}"
        if key not in shown_keys:
            new_merchants.append(m)
        elif key in by_key:
            row = by_key[key]
            name, pattern = str(row.get("name") or "").strip(), str(row.get("pattern") or "").strip()
            if name and pattern:
                new_merchants.append(clean_merchant(
                    {"name": canonical_name(name, names), "pattern": pattern, "category": row.get("category")}
                ))

    new_rules = []
    for r in rules:
        key = f"r:{r['id']}"
        if key in shown_keys:
            row = by_key.get(key)
            name = canonical_name(row.get("name"), names) if row else ""
            if row and str(row.get("pattern") or "").strip() != original[key]["pattern"]:
                ignored.append(r["name"] or r["pattern"])
            r = {**r, "merchant": name}
            category = str((row or {}).get("category") or "").strip()
            if row and category:  # a rule always needs a Category, so a blank one is left as it was
                r["category"] = category
        new_rules.append(r)

    for row in edited:
        if row.get("key"):
            continue
        name, pattern = str(row.get("name") or "").strip(), str(row.get("pattern") or "").strip()
        if name and pattern:
            new_merchants = add_mapping(new_merchants, canonical_name(name, names), pattern, row.get("category") or "")
    return new_merchants, new_rules, ignored


def merchant_clashes(rows: pd.DataFrame, rules: list[dict], merchants: list[dict]) -> pd.DataFrame:
    """Rows where a rule's "Set Merchant to" and a Merchants-tab mapping name different merchants.

    The rule wins on the master sheet; this lists them so you can make the two agree.
    """
    columns = ["Rule", "Rule sets", "Merchants tab says", "Rows"]
    if rows.empty:
        return pd.DataFrame(columns=columns)
    rules = [clean_rule(r) for r in rules]
    from_rule = rule_field(rows, rules, "merchant")
    mapped = merchant_names(rows, merchants)
    clash = (from_rule != "") & (mapped != "") & (from_rule.str.casefold() != mapped.str.casefold())
    if not clash.any():
        return pd.DataFrame(columns=columns)
    names = {r["id"]: r["name"] or r["pattern"] for r in rules}
    table = pd.DataFrame(
        {
            "Rule": match_rules(rows, rules)[clash].map(names),
            "Rule sets": from_rule[clash],
            "Merchants tab says": mapped[clash],
        }
    )
    return table.groupby(columns[:3]).size().reset_index(name="Rows").sort_values("Rows", ascending=False)


def merchants_in_category(master: pd.DataFrame, merchants: list[dict], category: str) -> pd.DataFrame:
    """Merchants with transactions in `category` on the master sheet, most rows first.

    The master sheet's Category is final (hand edits, then rules, then merchant
    defaults, then the statement), so this is where each merchant's spending lands.
    Merchants whose Default Category is `category` but have no such rows are listed too.
    """
    columns = ["Merchant", "Transactions", "Outgoing", "Incoming", "Default Category"]
    defaults = {clean_merchant(m)["name"]: clean_merchant(m)["category"] for m in merchants}
    rows = master[(master["Category"].fillna("") == category) & (master["Merchant"].fillna("") != "")]
    table = (
        rows.groupby("Merchant")
        .agg(Transactions=("Merchant", "size"), Outgoing=("Outgoing", "sum"), Incoming=("Incoming", "sum"))
        .reset_index()
    )
    extra = [n for n, c in defaults.items() if c == category and n not in set(table["Merchant"])]
    if extra:
        table = pd.concat([table, pd.DataFrame({"Merchant": extra, "Transactions": 0, "Outgoing": 0.0, "Incoming": 0.0})])
    table["Default Category"] = table["Merchant"].map(lambda n: defaults.get(n, "") == category)
    return table.sort_values(["Transactions", "Merchant"], ascending=[False, True])[columns].reset_index(drop=True)
