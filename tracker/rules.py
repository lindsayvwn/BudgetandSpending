"""Spending rules: your own "description matches X, so Category is Y" rules.

Rules are saved in data/rules.json, next to your transactions. The data/
folder is in .gitignore, so your rules stay on your computer.

Each rule has:

* name: a label, like "Hulu".
* match / pattern: how the Description is checked ("contains",
  "starts with" or "exact"), ignoring upper and lower case. Separate several
  patterns with | to match any of them, like "verizon | vzwrlss". (Files
  from before version 2 separated them with commas; they are converted on load.)
* classification: optional; only match rows whose bank Classification
  contains this text (several separated by |), like "UTILITIES". A rule can
  use this alone, with no Description text.
* min_amount / max_amount: optional limits on the amount (Outgoing or
  Incoming, as a positive number). Set both to 19.99 to match exactly 19.99.
* company: only match rows from this Company, or "" for any company.
* category: the Category a matching transaction gets.
* merchant: the business, for the Merchant column, like "ACME CORP" for
  "DEPOSIT - ACH ACME PAYROLL". A rule sets a Category, a Merchant or both.
  (Before December 2026 merchants had their own list; migrate.py moves those
  entries into rules.)
* status: "Active", "Price changed" or "Retired". A label for you; the
  dates below decide which transactions the rule applies to.
* start / end: optional ISO dates. The rule only applies to transactions on
  or between them, so a retired subscription still labels its old charges.
* price_history: a list of {"date", "amount"}, oldest first, so a price
  increase like $14.99 then $17.99 from December 2025 is kept.
* notes: anything you want to remember.
* source: "manual" for rules you add, "detected" for subscriptions the app
  found (see detect.py). confirmed is False until you confirm a found one.
  track lets the app keep a found rule's prices and status up to date.
  detected_key and frequency describe what was found.

The file also keeps a "rejected" list of found subscriptions you said no to,
so they are not suggested again.

Rules with an amount limit are checked before rules without one, so
"Verizon and 19.99 means Mom's Wifi" wins over "Verizon means Phone".
Otherwise the first rule in the list that matches a transaction wins.
Category and Merchant are picked separately: the first matching rule that
sets a Category gives the Category, the first that sets a Merchant gives the
Merchant. A Category you pick by hand on the master sheet always beats a rule.

The file also keeps "categories", the extra Category choices you added.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date
from pathlib import Path

import pandas as pd

RULES_FILE_NAME = "rules.json"
MATCH_TYPES = ["contains", "starts with", "exact"]
STATUSES = ["Active", "Price changed", "Retired"]

_FIELDS = {
    "id": "",
    "name": "",
    "match": "contains",
    "pattern": "",
    "company": "",
    "classification": "",
    "category": "",
    "merchant": "",
    "status": "Active",
    "min_amount": None,
    "max_amount": None,
    "start": None,
    "end": None,
    "price_history": [],
    "notes": "",
    "source": "manual",
    "confirmed": True,
    "track": False,
    "detected_key": "",
    "frequency": "",
}


def _iso(value) -> str | None:
    """A date-like value as "YYYY-MM-DD", or None when blank."""
    if value is None or value == "":
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return pd.Timestamp(value).date().isoformat()


def new_id() -> str:
    return "r_" + uuid.uuid4().hex[:8]


def clean_rule(rule: dict) -> dict:
    """Fill in missing fields and tidy values, so every rule has the same shape."""
    out = {key: rule.get(key, default) for key, default in _FIELDS.items()}
    for key in ("id", "name", "pattern", "company", "classification", "category", "merchant", "notes", "detected_key", "frequency"):
        value = out[key]
        out[key] = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()
    out["merchant"] = out["merchant"].upper()  # merchant names are kept in capitals, like EXXON
    if not out["id"]:
        out["id"] = new_id()
    if not out["name"]:
        out["name"] = out["merchant"] or out["pattern"] or (
            f"Classification {out['classification']}" if out["classification"] else "")
    if out["match"] not in MATCH_TYPES:
        out["match"] = "contains"
    if out["status"] not in STATUSES:
        out["status"] = "Active"
    if out["source"] not in ("manual", "detected"):
        out["source"] = "manual"
    out["confirmed"] = bool(out["confirmed"]) if out["confirmed"] is not None else True
    out["track"] = bool(out["track"]) if out["track"] is not None else False
    out["start"], out["end"] = _iso(out["start"]), _iso(out["end"])
    for key in ("min_amount", "max_amount"):
        value = out[key]
        try:
            out[key] = None if value is None or value == "" or pd.isna(value) else round(abs(float(value)), 2)
        except (TypeError, ValueError):
            out[key] = None
    history = []
    for entry in out["price_history"] or []:
        when, amount = _iso(entry.get("date")), entry.get("amount")
        if when is None or amount is None or pd.isna(amount):
            continue
        history.append({"date": when, "amount": round(float(amount), 2)})
    out["price_history"] = sorted(history, key=lambda e: e["date"])
    return out


def default_rules_path(raw_path: Path) -> Path:
    """Rules sit in the same folder as the transactions file."""
    return Path(raw_path).parent / RULES_FILE_NAME


def _read_file(path: Path) -> dict:
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    return data if isinstance(data, dict) else {"rules": data}


PATTERN_SEPARATOR = "|"


def _upgrade(rule: dict, version: int) -> dict:
    """Version 1 files separated several patterns with commas; now it's |."""
    if version < 2 and isinstance(rule.get("pattern"), str) and "," in rule["pattern"]:
        parts = [p.strip() for p in rule["pattern"].split(",") if p.strip()]
        rule = {**rule, "pattern": f" {PATTERN_SEPARATOR} ".join(parts)}
    return rule


def load_rules(path: Path) -> list[dict]:
    data = _read_file(path)
    version = int(data.get("version", 1) or 1)
    return [clean_rule(_upgrade(r, version)) for r in data.get("rules", [])]


def load_rejected(path: Path) -> list[str]:
    """Keys of found subscriptions you rejected."""
    return [str(k) for k in _read_file(path).get("rejected", [])]


def load_merchants(path: Path) -> list[dict]:
    """The old separate merchant list, only still read to move it into rules (see migrate.py)."""
    return [
        {"name": str(m.get("name") or ""), "pattern": str(m.get("pattern") or ""), "category": str(m.get("category") or "")}
        for m in _read_file(path).get("merchants", [])
        if isinstance(m, dict)
    ]


def load_not_merchants(path: Path) -> list[str]:
    """Description texts that are not a business (checks, transfers)."""
    return [str(p) for p in _read_file(path).get("not_merchants", [])]


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def save_not_merchants(path: Path, not_merchants: list[str]) -> None:
    """Write the not-a-merchant list, keeping everything else in the file."""
    path = Path(path)
    data = _read_file(path)
    data.setdefault("version", 2)
    data["not_merchants"] = sorted({p.strip() for p in not_merchants if p and p.strip()}, key=str.lower)
    _write(path, data)


def load_ignored(path: Path) -> dict:
    """Warnings you dismissed as "keep separate".

    "names": pairs of merchant names that only look alike, like ["EXON", "EXXON"].
    "rows": groups of rule ids that aren't duplicates, each a sorted list.
    "overlaps": pairs of rule ids whose overlap is intended.
    """
    data = _read_file(path).get("ignored") or {}
    return {
        "names": [sorted(str(n).upper() for n in pair) for pair in data.get("names", []) if len(pair) == 2],
        "rows": [sorted(str(i) for i in group) for group in data.get("rows", []) if group],
        "overlaps": [sorted(str(i) for i in pair) for pair in data.get("overlaps", []) if len(pair) == 2],
    }


def save_ignored(path: Path, ignored: dict) -> None:
    path = Path(path)
    data = _read_file(path)
    data.setdefault("version", 2)
    data["ignored"] = {
        "names": sorted({tuple(sorted(str(n).upper() for n in p)) for p in ignored.get("names", [])}),
        "rows": sorted({tuple(sorted(str(i) for i in g)) for g in ignored.get("rows", []) if g}),
        "overlaps": sorted({tuple(sorted(str(i) for i in p)) for p in ignored.get("overlaps", []) if len(p) == 2}),
    }
    data["ignored"] = {k: [list(x) for x in v] for k, v in data["ignored"].items()}
    _write(path, data)


def load_hidden_categories(path: Path) -> list[str]:
    """Standard categories you removed."""
    return [str(c) for c in _read_file(path).get("hidden_categories", [])]


def save_hidden_categories(path: Path, hidden: list[str]) -> None:
    path = Path(path)
    data = _read_file(path)
    data.setdefault("version", 2)
    data["hidden_categories"] = sorted({h.strip() for h in hidden if h and h.strip()}, key=str.lower)
    _write(path, data)


def load_categories(path: Path) -> list[str]:
    """Category choices you added yourself, leaving out repeats and the standard ones.

    A category you added before it became standard (like Utilities) would otherwise be listed twice.
    """
    from .categories import PRESET_CATEGORIES

    seen = {c.casefold() for c in PRESET_CATEGORIES}
    out = []
    for c in _read_file(path).get("categories", []):
        name = " ".join(str(c).split())
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out


def save_rules(
    rules: list[dict],
    path: Path,
    rejected: list[str] | None = None,
    categories: list[str] | None = None,
) -> None:
    """Write the rules file. Written to a temp file first so a crash can't leave half a file.

    `rejected` and `categories` replace those lists; leave them out to keep the current ones.
    """
    path = Path(path)
    if rejected is None:
        rejected = load_rejected(path)
    if categories is None:
        categories = load_categories(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _read_file(path)
    payload = {
        **{k: v for k, v in existing.items() if k in ("merchants", "not_merchants", "hidden_categories", "ignored")},
        "version": 2,
        "rules": [clean_rule(r) for r in rules],
        "rejected": sorted(set(rejected)),
        "categories": sorted({c.strip() for c in categories if c and c.strip()}, key=str.lower),
    }
    _write(path, payload)


def current_price(rule: dict) -> float | None:
    history = rule.get("price_history") or []
    return history[-1]["amount"] if history else None


def add_price(rule: dict, when, amount: float) -> dict:
    """Record a new price from `when` on. Marks the rule "Price changed" when it differs."""
    rule = clean_rule(rule)
    when = _iso(when) or date.today().isoformat()
    amount = round(float(amount), 2)
    history = [e for e in rule["price_history"] if e["date"] != when]
    previous = [e for e in history if e["date"] < when]
    history.append({"date": when, "amount": amount})
    rule["price_history"] = sorted(history, key=lambda e: e["date"])
    if previous and previous[-1]["amount"] != amount and rule["status"] == "Active":
        rule["status"] = "Price changed"
    return rule


def classifications(rule: dict) -> list[str]:
    return [c.strip().upper() for c in rule.get("classification", "").split(PATTERN_SEPARATOR) if c.strip()]


def is_usable(rule: dict, needs: str | None = None) -> bool:
    """A rule can match when it has Description text or a Classification, and sets something.

    With `needs` ("category" or "merchant"), it must set that field.
    """
    if not (patterns(rule) or classifications(rule)):
        return False
    if needs:
        return bool(rule.get(needs))
    return bool(rule.get("category") or rule.get("merchant"))


def checking_order(rules: list[dict]) -> list[dict]:
    """Rules in the order they are tried, each group in list order:
    rules with an amount limit, then rules on the Description, then rules on Classification alone."""
    def group(rule: dict) -> int:
        if has_amount_limit(rule):
            return 0
        return 1 if patterns(rule) else 2

    return sorted(rules, key=group)


def patterns(rule: dict) -> list[str]:
    """A rule's patterns: its pattern split on |."""
    # Runs of spaces count as one: banks pad descriptions, like "LYFT   *RIDE".
    return [" ".join(p.split()).lower() for p in rule.get("pattern", "").split(PATTERN_SEPARATOR) if p.strip()]


def join_patterns(texts: list[str]) -> str:
    return f" {PATTERN_SEPARATOR} ".join(t.strip() for t in texts if t and t.strip())


def has_amount_limit(rule: dict) -> bool:
    return rule.get("min_amount") is not None or rule.get("max_amount") is not None


def _rule_mask(rule: dict, rows: pd.DataFrame) -> pd.Series:
    description = rows["description"].fillna("").astype(str).str.split().str.join(" ").str.lower()
    mask = pd.Series(not patterns(rule), index=rows.index)
    for pattern in patterns(rule):
        if rule["match"] == "exact":
            mask |= description == pattern
        elif rule["match"] == "starts with":
            mask |= description.str.startswith(pattern)
        else:
            mask |= description.str.contains(pattern, regex=False)
    if classifications(rule):
        if "classification" in rows.columns:
            classification = rows["classification"].fillna("").astype(str).str.upper()
            mask &= pd.concat([classification.str.contains(c, regex=False) for c in classifications(rule)], axis=1).any(axis=1)
        else:
            mask &= False
    if has_amount_limit(rule):
        amount = pd.to_numeric(rows["amount"], errors="coerce").abs().round(2)
        if rule["min_amount"] is not None:
            mask &= amount >= rule["min_amount"] - 0.005
        if rule["max_amount"] is not None:
            mask &= amount <= rule["max_amount"] + 0.005
    if rule["company"]:
        mask &= rows["source"].fillna("").astype(str).str.lower() == rule["company"].lower()
    dates = pd.to_datetime(rows["transaction_date"])
    if rule["start"]:
        mask &= dates >= pd.Timestamp(rule["start"])
    if rule["end"]:
        mask &= dates <= pd.Timestamp(rule["end"])
    return mask


def match_rules(rows: pd.DataFrame, rules: list[dict] | None, needs: str = "category") -> pd.Series:
    """The id of the first rule that matches each row and sets `needs`, or "" when none does.

    Category and Merchant are decided separately: a row's Category comes from the first
    matching rule with a Category, its Merchant from the first matching rule with a Merchant.
    `rows` needs the raw columns description, source and transaction_date.
    """
    matched = pd.Series("", index=rows.index, dtype=object)
    if rows.empty:
        return matched
    for rule in checking_order([clean_rule(r) for r in rules or []]):
        if not is_usable(rule, needs):
            continue
        open_rows = matched == ""
        if not open_rows.any():
            break
        matched[open_rows & _rule_mask(rule, rows)] = rule["id"]
    return matched


def rule_field(rows: pd.DataFrame, rules: list[dict] | None, field: str) -> pd.Series:
    """A field ("category", "merchant") of the rule matching each row, or "" when none does."""
    rules = [clean_rule(r) for r in rules or []]
    by_id = {r["id"]: r[field] for r in rules}
    return match_rules(rows, rules, needs=field).map(lambda rid: by_id.get(rid, ""))


def rule_categories(rows: pd.DataFrame, rules: list[dict] | None) -> pd.Series:
    """The Category each row gets from the rules, or "" when no rule matches."""
    return rule_field(rows, rules, "category")
