"""Categories you can pick to override the one on the card statement.

PRESET_CATEGORIES are the standard ones. Your statements add their own (Chase
writes Shopping, Travel and so on), and you can add more. Any of them can be
removed from the pick lists in the app (Spending Rules tab, Your categories);
removed ones are listed in your rules file under "hidden_categories", so they
stay off GitHub.
"""

from __future__ import annotations

PRESET_CATEGORIES = [
    "Gas",
    "Paycheck",
    "Subscription",
    "Utilities",
]


def standard_categories(hidden: list[str] | None = None) -> list[str]:
    """The standard categories you haven't removed."""
    hidden_lower = {h.lower() for h in hidden or []}
    return [c for c in PRESET_CATEGORIES if c.lower() not in hidden_lower]


def merge_categories(*lists) -> list[str]:
    """One sorted list from several, dropping blanks and repeats that differ only in case or spaces.

    The first spelling seen wins, so pass the standard list first.
    """
    seen: dict[str, str] = {}
    for items in lists:
        for item in ([] if items is None else items):
            name = " ".join(str(item or "").split())
            if name and name.casefold() not in seen:
                seen[name.casefold()] = name
    return sorted(seen.values(), key=str.lower)


def visible_categories(hidden: list[str] | None, *lists) -> list[str]:
    """merge_categories(standard, *lists) without the categories you removed."""
    gone = {h.casefold() for h in hidden or []}
    return [c for c in merge_categories(PRESET_CATEGORIES, *lists) if c.casefold() not in gone]


def category_users(name: str, rules: list[dict], merchants: list[dict]) -> list[str]:
    """What uses a category, like ["rule Hulu", "merchant CHEWY"]. Empty when it can be removed."""
    key = name.strip().lower()
    users = [f"rule {r.get('name') or r.get('pattern')}" for r in rules if str(r.get("category") or "").lower() == key]
    users += [f"merchant {m.get('name')}" for m in merchants if str(m.get("category") or "").strip().lower() == key]
    return users
