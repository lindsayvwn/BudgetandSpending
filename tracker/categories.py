"""Categories you can pick to override the one on the card statement.

PRESET_CATEGORIES are the standard ones. You can hide any of them in the app
(Spending Rules tab, Your categories); hidden ones are listed in your rules file
under "hidden_categories", so they stay off GitHub.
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


def category_users(name: str, rules: list[dict], merchants: list[dict]) -> list[str]:
    """What uses a category, like ["rule Hulu", "merchant CHEWY"]. Empty when it can be removed."""
    key = name.strip().lower()
    users = [f"rule {r.get('name') or r.get('pattern')}" for r in rules if str(r.get("category") or "").lower() == key]
    users += [f"merchant {m.get('name')}" for m in merchants if str(m.get("category") or "").strip().lower() == key]
    return users
