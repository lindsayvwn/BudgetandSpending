"""One-time move of the old merchant list into spending rules.

Until December 2026 merchants had their own list in rules.json ("merchants":
[{"name", "pattern", "category"}]) next to the rules, and a rule could also set a
merchant. Two places deciding the same thing made mistakes easy, so now every
merchant entry becomes an ordinary rule: "Description contains <pattern> → Merchant
<name>, Category <default category>".

Before anything changes, rules.json is copied to rules.backup-<date-time>.json in
the same folder (data/, which never goes to GitHub).
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from .rules import _read_file, _write, clean_rule, load_merchants, load_rules, patterns, has_amount_limit


def _same_patterns(a: str, b: str) -> bool:
    return set(patterns({"pattern": a})) == set(patterns({"pattern": b}))


def merchants_as_rules(rules: list[dict], merchants: list[dict]) -> list[dict]:
    """`rules` with each merchant entry added at the end as a rule.

    An entry is skipped when a plain rule (contains, any company, no amount or dates)
    with the same text already sets that merchant; its default Category is copied
    there if the rule has none.
    """
    from .merchants import consolidate

    rules = [clean_rule(r) for r in rules]
    for m in consolidate(merchants):
        if not m["name"] or not m["pattern"]:
            continue
        same = next(
            (
                r for r in rules
                if r["merchant"] == m["name"] and _same_patterns(r["pattern"], m["pattern"]) and r["match"] == "contains"
                and not r["company"] and not r["classification"] and not has_amount_limit(r)
                and not r["start"] and not r["end"]
            ),
            None,
        )
        if same is not None:
            if not same["category"] and m["category"]:
                same["category"] = m["category"]
            continue
        rules.append(clean_rule({"name": m["name"], "match": "contains", "pattern": m["pattern"],
                                 "merchant": m["name"], "category": m["category"]}))
    return rules


def migrate_merchants(path: Path) -> dict | None:
    """Move the old merchant list into rules, once. Returns what happened, or None when there was nothing to do.

    The result has "backup" (the copy's path), "moved" (how many entries) and "rules" (rules added).
    """
    path = Path(path)
    data = _read_file(path)
    if "merchants" not in data:
        return None
    merchants = load_merchants(path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"rules.backup-{stamp}.json")
    shutil.copy2(path, backup)
    before = load_rules(path)
    after = merchants_as_rules(before, merchants)
    data = _read_file(path)
    data.pop("merchants", None)
    data["version"] = 2
    data["rules"] = after
    _write(path, data)
    return {"backup": backup, "moved": len(merchants), "rules": len(after) - len(before)}


def legacy_columns(rows: pd.DataFrame, rules: list[dict], merchants: list[dict]) -> pd.DataFrame:
    """Merchant and automatic Category the way they were worked out before the move, for checking.

    Merchant: the first category rule's merchant, else the merchant list. Category: the first
    rule's Category, else the merchant's default Category, else the statement's.
    """
    from .merchants import clean_merchant
    from .rules import match_rules

    rules = [clean_rule(r) for r in rules]
    old_rules = [r for r in rules if r["category"]]
    first = match_rules(rows, old_rules)
    by_id = {r["id"]: r for r in old_rules}
    items = [clean_merchant(m) for m in merchants]
    as_rules = [
        clean_rule({"id": f"m{i}", "pattern": m["pattern"], "category": m["name"]})
        for i, m in enumerate(items) if m["name"] and m["pattern"]
    ]
    mapped_id = match_rules(rows, as_rules)
    mapped = {f"m{i}": m for i, m in enumerate(items)}
    rule_merchant = first.map(lambda rid: by_id[rid]["merchant"] if rid else "")
    rule_category = first.map(lambda rid: by_id[rid]["category"] if rid else "")
    map_name = mapped_id.map(lambda mid: mapped[mid]["name"] if mid else "")
    map_category = mapped_id.map(lambda mid: mapped[mid]["category"] if mid else "")
    statement = rows["category"].fillna("").astype(str)
    return pd.DataFrame(
        {
            "Merchant": rule_merchant.where(rule_merchant != "", map_name),
            "Category": rule_category.where(rule_category != "", map_category.where(map_category != "", statement)),
        },
        index=rows.index,
    )


def migrate_and_check(path: Path, raw: pd.DataFrame) -> dict | None:
    """migrate_merchants, plus "changed": transactions whose Merchant or automatic Category moved.

    "changed" is a table of Description, Was and Now (normally empty).
    """
    from .master import build_master, master_rows

    path = Path(path)
    if "merchants" not in _read_file(path):
        return None
    rows = master_rows(raw) if len(raw) else raw
    before = legacy_columns(rows, load_rules(path), load_merchants(path)) if len(rows) else None
    result = migrate_merchants(path)
    changed = pd.DataFrame(columns=["Description", "Was", "Now"])
    if before is not None:
        after = build_master(raw, load_rules(path))
        override = rows["category_override"].fillna("").astype(str).str.strip()
        before.index = rows["id"].values
        before["Category"] = before["Category"].where(override.values == "", override.values)
        after = after.loc[before.index]
        diff = (before["Merchant"] != after["Merchant"]) | (before["Category"] != after["Category"])
        if diff.any():
            changed = pd.DataFrame({
                "Description": after.loc[diff, "Description"],
                "Was": before.loc[diff, "Merchant"] + " / " + before.loc[diff, "Category"],
                "Now": after.loc[diff, "Merchant"] + " / " + after.loc[diff, "Category"],
            })
    result["changed"] = changed
    return result
