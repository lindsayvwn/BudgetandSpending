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

from .rules import _rule_mask, checking_order, clean_rule, has_amount_limit, is_usable

OVERLAP_COLUMNS = ["Used", "Also matches", "Rows", "Example", "Same result", "Exception", "Used id", "Other id"]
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
                        # A row with an amount limit winning over one without is how exceptions are made
                        # (Verizon at $19.99 is Mom's Wifi, other Verizon is Phone), so it's on purpose.
                        "Exception": has_amount_limit(first) and not has_amount_limit(second),
                        "Used id": first["id"],
                        "Other id": second["id"],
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


# --- Rows that say the same thing ------------------------------------------------


def _agree(a: str, b: str) -> bool:
    return not a or not b or a.casefold() == b.casefold()


def _covers(wide: dict, narrow: dict) -> bool:
    """Every text of `narrow` contains a text of `wide`, so `wide` matches all it matches (by Description)."""
    from .rules import patterns

    w, n = patterns(wide), patterns(narrow)
    return bool(w and n) and all(any(p in q for p in w) for q in n)


def _related(a: dict, b: dict) -> bool:
    if (a["min_amount"], a["max_amount"]) != (b["min_amount"], b["max_amount"]):
        return False  # different amounts are different things, like apartment vs car insurance
    if a["match"] != b["match"] or not (_agree(a["category"], b["category"]) and _agree(a["merchant"], b["merchant"])):
        return False
    if a["merchant"] and a["merchant"] == b["merchant"]:
        return True
    ab, ba = _covers(a, b), _covers(b, a)
    if ab and ba:  # the same text
        return True
    if not (ab or ba):
        return False
    wide, narrow = (a, b) if ab else (b, a)
    # A narrower row that sets something the wider one doesn't is a deliberate exception
    # (AMAZON PRIME → Subscription inside AMAZON), not a duplicate.
    return all(wide[f] for f in ("category", "merchant") if narrow[f])


def duplicate_groups(rules: list[dict]) -> list[list[str]]:
    """Groups of rule ids that could be one row: same merchant, or one's text covers the other's,
    with no Merchant or Category that disagrees and the same amount limits. Biggest first."""
    # Found subscriptions still waiting for Confirm or Reject are left out until you decide.
    rules = [r for r in (clean_rule(r) for r in rules) if is_usable(r) and r["confirmed"]]
    parent = {r["id"]: r["id"] for r in rules}

    def find(i: str) -> str:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(rules):
        for b in rules[i + 1:]:
            if _related(a, b):
                parent[find(a["id"])] = find(b["id"])
    groups: dict[str, list[str]] = {}
    for r in rules:
        groups.setdefault(find(r["id"]), []).append(r["id"])
    found = [g for g in groups.values() if len(g) > 1]
    # A group whose rows disagree with each other (through a third row) isn't safe to merge.
    by_id = {r["id"]: r for r in rules}
    ok = []
    for g in found:
        cats = {by_id[i]["category"].casefold() for i in g} - {""}
        names = {by_id[i]["merchant"] for i in g} - {""}
        if len(cats) <= 1 and len(names) <= 1:
            ok.append(g)
    return sorted(ok, key=len, reverse=True)


def merge_rules(rules: list[dict], ids: list[str], category: str | None = None) -> tuple[list[dict], list[str]]:
    """Fold the rules `ids` into one, at the place of the highest of them.

    Keeps every text (dropping ones a shorter text already covers), the Merchant and Category,
    and all price history. Conditions that differ between them (company, dates) are dropped so
    the merged row still covers everything each one did. The subscription details (status,
    tracking) come from the found subscription with the latest start. `category` picks the Category
    when the rows disagree. Returns (rules, detected
    keys of the rows folded away, to remember as rejected so they aren't suggested again).
    """
    from .rules import join_patterns, patterns

    rules = [clean_rule(r) for r in rules]
    group = [r for r in rules if r["id"] in set(ids)]
    if len(group) < 2:
        return rules, []
    keeper = max(group, key=lambda r: (bool(r["price_history"]) or r["source"] == "detected", r["start"] or "",
                                       bool(r["merchant"])))
    texts: list[str] = []
    for r in group:
        for part in r["pattern"].split("|"):
            part = part.strip()
            if part and " ".join(part.split()).lower() not in {" ".join(t.split()).lower() for t in texts}:
                texts.append(part)
    norm = {t: " ".join(t.split()).lower() for t in texts}
    texts = [t for t in texts if not any(o != norm[t] and o in norm[t] for o in norm.values())]

    def same(field: str):
        values = {r[field] for r in group}
        return values.pop() if len(values) == 1 else ""

    starts, ends = [r["start"] for r in group], [r["end"] for r in group]
    history: dict[str, float] = {}
    for r in sorted(group, key=lambda r: r["id"] == keeper["id"]):  # the keeper's price wins on the same date
        for e in r["price_history"]:
            history[e["date"]] = e["amount"]
    notes = []
    for r in group:
        if r["notes"] and r["notes"] not in notes:
            notes.append(r["notes"])
    merged = clean_rule({
        **keeper,
        "name": next((r["merchant"] for r in group if r["merchant"]), "") or keeper["name"],
        "pattern": join_patterns(texts),
        "merchant": next((r["merchant"] for r in group if r["merchant"]), ""),
        "category": category if category is not None else next((r["category"] for r in group if r["category"]), ""),
        "company": same("company"),
        "classification": same("classification"),
        "start": None if None in starts else min(starts),
        "end": None if None in ends else max(ends),
        "price_history": [{"date": d, "amount": a} for d, a in sorted(history.items())],
        "notes": "; ".join(notes),
        "confirmed": True,
    })
    first = min(i for i, r in enumerate(rules) if r["id"] in set(ids))
    out = [r for i, r in enumerate(rules) if r["id"] not in set(ids) or i == first]
    out = [merged if r["id"] in set(ids) else r for r in out]
    dropped = [r["detected_key"] for r in group if r["detected_key"] and r["detected_key"] != keeper["detected_key"]]
    return out, dropped


def merge_effect(rows: pd.DataFrame, rules: list[dict], ids: list[str]) -> int:
    """How many transactions would get a different Merchant or Category if `ids` were merged."""
    from .rules import rule_field

    rules = [clean_rule(r) for r in rules]
    group = [r for r in rules if r["id"] in set(ids)]
    merged, _ = merge_rules(rules, ids)
    new = next(r for r in merged if r["id"] in set(ids))
    mask = pd.Series(False, index=rows.index)
    for r in group + [new]:
        mask |= _rule_mask(r, rows)
    sub = rows[mask]
    if sub.empty:
        return 0
    changed = pd.Series(False, index=sub.index)
    for field in ("merchant", "category"):
        changed |= rule_field(sub, rules, field).str.casefold() != rule_field(sub, merged, field).str.casefold()
    return int(changed.sum())
