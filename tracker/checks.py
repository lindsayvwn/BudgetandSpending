"""Safety checks: rules or merchant patterns that catch the same rows, and look-alike merchant names.

When two rules match the same transaction only one is used:
rules with an amount limit are tried first, then rules on the Description,
then rules on Classification alone; within each group the rule higher in the
table wins. For merchant names a rule's "Set Merchant to" wins over the
Merchants tab, and within the Merchants tab the entry listed first wins.
These checks list every such overlap so nothing is decided silently.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

import pandas as pd

from .merchants import add_mapping, clean_merchant
from .rules import _rule_mask, checking_order, clean_rule, is_usable

OVERLAP_COLUMNS = ["Used", "Also matches", "Rows", "Example", "Same result"]
SIMILAR = 0.8  # how alike two names must be (0 to 1) to look like a misspelling


def _masks(rows: pd.DataFrame, items: list[dict]) -> list[pd.Series]:
    return [_rule_mask(r, rows) for r in items]


def _label(rule: dict) -> str:
    return rule["name"] or rule["pattern"]


def rule_overlaps(rows: pd.DataFrame, rules: list[dict], only: str | None = None) -> pd.DataFrame:
    """Pairs of rules that both match some rows. "Used" is the rule that wins.

    With `only` (a rule id), just the pairs involving that rule.
    """
    if rows.empty:
        return pd.DataFrame(columns=OVERLAP_COLUMNS)
    ordered = [r for r in checking_order([clean_rule(r) for r in rules]) if is_usable(r)]
    masks = _masks(rows, ordered)
    out = []
    for i, first in enumerate(ordered):
        if not masks[i].any():
            continue
        for j in range(i + 1, len(ordered)):
            second = ordered[j]
            if only and only not in (first["id"], second["id"]):
                continue
            both = masks[i] & masks[j]
            if both.any():
                same = (first["category"], first["merchant"]) == (second["category"], second["merchant"]) or (
                    first["category"] == second["category"] and not second["merchant"]
                )
                out.append(
                    {
                        "Used": _label(first),
                        "Also matches": _label(second),
                        "Rows": int(both.sum()),
                        "Example": str(rows.loc[both, "description"].iloc[0]),
                        "Same result": same,
                    }
                )
    return pd.DataFrame(out, columns=OVERLAP_COLUMNS)


def merchant_overlaps(rows: pd.DataFrame, merchants: list[dict]) -> pd.DataFrame:
    """Pairs of Merchants-tab entries with different names that match the same rows."""
    items = [clean_merchant(m) for m in merchants if m.get("name") and m.get("pattern")]
    if rows.empty or not items:
        return pd.DataFrame(columns=OVERLAP_COLUMNS[:4])
    as_rules = [clean_rule({"pattern": m["pattern"], "category": "x"}) for m in items]
    masks = _masks(rows, as_rules)
    out = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if items[i]["name"] == items[j]["name"]:
                continue
            both = masks[i] & masks[j]
            if both.any():
                out.append(
                    {
                        "Used": items[i]["name"],
                        "Also matches": items[j]["name"],
                        "Rows": int(both.sum()),
                        "Example": str(rows.loc[both, "description"].iloc[0]),
                    }
                )
    return pd.DataFrame(out, columns=OVERLAP_COLUMNS[:4])


def _letters(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def similar_names(names: list[str], counts: dict[str, int] | None = None) -> list[tuple[str, str]]:
    """Merchant names that look like misspellings of another, as (odd one, probably meant).

    "Exon" next to "EXXON" gives ("EXON", "EXXON"). The name on more rows is taken
    as the right one; on a tie, the longer one.
    """
    counts = {k.upper(): v for k, v in (counts or {}).items()}
    unique = sorted({n.strip().upper() for n in names if n and n.strip()})
    pairs = []
    for i, a in enumerate(unique):
        for b in unique[i + 1:]:
            la, lb = _letters(a), _letters(b)
            if len(la) < 3 or len(lb) < 3:
                continue
            if la == lb or SequenceMatcher(None, la, lb).ratio() >= SIMILAR:
                keep = max((a, b), key=lambda n: (counts.get(n, 0), len(n), n == b))
                pairs.append((b if keep == a else a, keep))
    return pairs


def merge_names(merchants: list[dict], rules: list[dict], old: str, new: str) -> tuple[list[dict], list[dict]]:
    """Fold merchant `old` into `new`: its patterns move over and rules that set it now set `new`."""
    old, new = old.upper(), new.upper()
    merchants = [clean_merchant(m) for m in merchants]
    kept = [m for m in merchants if m["name"] != old]
    target = next((m for m in kept if m["name"] == new), None)
    for m in merchants:
        if m["name"] == old:
            # Keep the right name's default Category; take the misspelled one's only if it had none.
            category = "" if target and target["category"] else m["category"]
            for pattern in m["pattern"].split("|"):
                if pattern.strip():
                    kept = add_mapping(kept, new, pattern.strip(), category)
    rules = [{**r, "merchant": new} if clean_rule(r)["merchant"] == old else r for r in rules]
    return kept, rules
