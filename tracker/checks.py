"""Safety checks: rules that catch the same rows, and look-alike merchant names.

Category and Merchant are each set by one rule per transaction: the first
matching rule that sets it. Rules with an amount limit are tried first, then
rules on the Description, then rules on Classification alone; within each
group the rule higher in the table wins. These checks list every overlap so
nothing is decided silently.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

import pandas as pd

from .rules import _rule_mask, checking_order, clean_rule, is_usable

OVERLAP_COLUMNS = ["Used", "Also matches", "Rows", "Example", "Same result"]
SIMILAR = 0.8  # how alike two names must be (0 to 1) to look like a misspelling


def _masks(rows: pd.DataFrame, items: list[dict]) -> list[pd.Series]:
    return [_rule_mask(r, rows) for r in items]


def _label(rule: dict) -> str:
    return rule["name"] or rule["pattern"]


def rule_overlaps(rows: pd.DataFrame, rules: list[dict], only: str | None = None) -> pd.DataFrame:
    """Pairs of rules that both match some rows and set the same field. "Used" is the rule that wins.

    A rule that only sets a Merchant and one that only sets a Category don't compete (both
    are used), so they aren't listed. "Same result" is True when the two agree on every
    field both set. With `only` (a rule id), just the pairs involving that rule.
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
            shared = [f for f in ("category", "merchant") if first[f] and second[f]]
            if not shared:
                continue
            both = masks[i] & masks[j]
            if both.any():
                out.append(
                    {
                        "Used": _label(first),
                        "Also matches": _label(second),
                        "Rows": int(both.sum()),
                        "Example": str(rows.loc[both, "description"].iloc[0]),
                        "Same result": all(first[f].casefold() == second[f].casefold() for f in shared),
                    }
                )
    return pd.DataFrame(out, columns=OVERLAP_COLUMNS)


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


def merge_names(rules: list[dict], old: str, new: str) -> list[dict]:
    """Rules that set merchant `old` now set `new`."""
    old, new = old.upper(), new.upper()
    return [{**r, "merchant": new} if clean_rule(r)["merchant"] == old else r for r in rules]
