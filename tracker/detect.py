"""Find subscriptions: charges that repeat about once a month (or once a year)
with the same description and a similar amount.

How it works:

1. Every money-out row on the master sheet gets a merchant key from the start
   of its Description, up to the first word with a digit in it. So
   "HULU 877-8244858 CA" becomes "HULU" and "AMAZON MKTPL*TW6702ER3" becomes
   "AMAZON MKTPL". Rows are grouped by Company and key.
2. A group is a subscription when its charges are spaced 25 to 35 days apart
   (monthly) or 350 to 380 days apart (yearly), and each charge is within 25%
   of the one before, so a price increase like $14.99 to $17.99 stays in the
   same subscription. Monthly needs 3 charges, yearly needs 2.
3. Each time the amount changes, the date and new price go in the price
   history.
4. It counts as stopped when the newest charge is well overdue (45 days for
   monthly, 400 for yearly) compared with the newest transaction from that
   Company, so a statement you haven't uploaded yet doesn't stop everything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .master import DEFAULT_MASTER_PATH, DEFAULT_RAW_PATH, load_raw, master_rows, rebuild_master
from .rules import clean_rule, default_rules_path, load_rejected, load_rules, match_rules, new_id, save_rules

AMOUNT_TOLERANCE = 0.25
MAX_KEY_WORDS = 3
FREQUENCIES = {
    # name: (shortest gap, longest gap, charges needed, overdue after this many days)
    "Monthly": (25, 35, 3, 45),
    "Yearly": (350, 380, 2, 400),
}
_TOKEN = re.compile(r"[^\s*#]+")


@dataclass
class Found:
    key: str  # "Company|MERCHANT", used to remember rejections
    company: str
    pattern: str
    frequency: str
    first: str
    last: str
    charges: int
    price_history: list[dict] = field(default_factory=list)
    stopped: bool = False

    @property
    def name(self) -> str:
        return re.sub(r"\.(Com|Net|Org|Tv)\b", lambda m: m.group().lower(), self.pattern.title())

    @property
    def status(self) -> str:
        if self.stopped:
            return "Retired"
        return "Price changed" if len({p["amount"] for p in self.price_history}) > 1 else "Active"

    @property
    def end(self) -> str | None:
        return self.last if self.stopped else None


def merchant_pattern(description: str) -> str:
    """The start of a description, up to the first word with a digit (at most 3 words).

    Taken from the description as written, so it can be used as a "contains" rule.
    """
    description = str(description or "")
    words = []
    for match in _TOKEN.finditer(description):
        if any(ch.isdigit() for ch in match.group()) or len(words) == MAX_KEY_WORDS:
            break
        words.append(match)
    if not words:
        return ""
    return description[words[0].start() : words[-1].end()].strip()


def _similar(a: float, b: float) -> bool:
    return abs(a - b) <= AMOUNT_TOLERANCE * max(a, b)


def _price_history(charges: pd.DataFrame) -> list[dict]:
    history = []
    for when, amount in zip(charges["date"], charges["amount"]):
        if not history or history[-1]["amount"] != amount:
            history.append({"date": when.date().isoformat(), "amount": round(float(amount), 2)})
    return history


def _check_group(charges: pd.DataFrame, latest: pd.Timestamp) -> tuple[str, bool] | None:
    """(frequency, stopped) when the charges look like a subscription, else None."""
    charges = charges.sort_values("date")
    gaps = charges["date"].diff().dt.days.iloc[1:]
    amounts = charges["amount"].tolist()
    if len(charges) < 2:
        return None
    steady = sum(_similar(a, b) for a, b in zip(amounts, amounts[1:]))
    if steady < 0.8 * (len(amounts) - 1):
        return None
    for frequency, (low, high, needed, overdue) in FREQUENCIES.items():
        on_time = gaps.between(low, high)
        if len(charges) >= needed and on_time.sum() >= needed - 1 and on_time.mean() >= 0.6:
            stopped = (latest - charges["date"].iloc[-1]).days > overdue
            return frequency, stopped
    return None


def find_subscriptions(raw: pd.DataFrame) -> list[Found]:
    """Every subscription-like group of charges on the master sheet."""
    if raw.empty:
        return []
    rows = master_rows(raw)
    amount = pd.to_numeric(rows["amount"])
    df = pd.DataFrame(
        {
            "company": rows["source"].astype(str),
            "pattern": rows["description"].map(merchant_pattern),
            "date": pd.to_datetime(rows["transaction_date"]),
            "amount": (-amount).round(2),
        }
    )
    latest_by_company = df.groupby("company")["date"].max()
    df = df[(df["amount"] > 0) & (df["pattern"] != "")]
    df["merchant"] = df["pattern"].str.upper().str.split().str.join(" ")

    found = []
    for (company, merchant), charges in df.groupby(["company", "merchant"]):
        result = _check_group(charges, latest_by_company[company])
        if result is None:
            continue
        charges = charges.sort_values("date")
        frequency, stopped = result
        found.append(
            Found(
                key=f"{company}|{merchant}",
                company=company,
                pattern=charges["pattern"].iloc[-1],
                frequency=frequency,
                first=charges["date"].iloc[0].date().isoformat(),
                last=charges["date"].iloc[-1].date().isoformat(),
                charges=len(charges),
                price_history=_price_history(charges),
                stopped=stopped,
            )
        )
    return found


def rule_from_found(found: Found) -> dict:
    return clean_rule(
        {
            "id": new_id(),
            "name": found.name,
            "match": "contains",
            "pattern": found.pattern,
            "company": found.company,
            "category": "Subscription",
            "status": found.status,
            "start": found.first,
            "end": found.end,
            "price_history": found.price_history,
            "notes": "",
            "source": "detected",
            "confirmed": False,
            "track": True,
            "detected_key": found.key,
            "frequency": found.frequency,
        }
    )


def _update_tracked(rule: dict, found: Found) -> dict:
    """Bring a tracked rule up to date with what the statements now show."""
    rule = clean_rule(rule)
    last_known = rule["price_history"][-1]["date"] if rule["price_history"] else ""
    for entry in found.price_history:
        if entry["date"] > last_known and (
            not rule["price_history"] or rule["price_history"][-1]["amount"] != entry["amount"]
        ):
            rule["price_history"].append(dict(entry))
    if rule["start"] is None or found.first < rule["start"]:
        rule["start"] = found.first
    if found.stopped:
        rule["end"] = rule["end"] or found.last
        rule["status"] = "Retired"
    elif rule["end"] and rule["end"] < found.last:
        # Charges came back after the rule ended: it's running again.
        rule["end"] = None
        rule["status"] = "Active"
    if rule["status"] != "Retired" and len({p["amount"] for p in rule["price_history"]}) > 1:
        rule["status"] = "Price changed"
    rule["frequency"] = found.frequency
    return rule


def update_rules_from_data(
    raw: pd.DataFrame, rules: list[dict], rejected: list[str]
) -> tuple[list[dict], list[str]]:
    """Add newly found subscriptions as rules to review, and refresh tracked ones.

    Returns (all rules, names of the newly added ones). A group is skipped
    when you rejected it before, or when another rule already covers every
    one of its charges.
    """
    rules = [clean_rule(r) for r in rules]
    found = find_subscriptions(raw)
    if not found:
        return rules, []

    by_key = {r["detected_key"]: i for i, r in enumerate(rules) if r["detected_key"]}
    rows = master_rows(raw)
    covered = match_rules(rows, rules)
    row_key = rows["source"].astype(str) + "|" + rows["description"].map(merchant_pattern).str.upper().str.split().str.join(" ")

    added = []
    for item in found:
        if item.key in by_key:
            i = by_key[item.key]
            if rules[i]["track"]:
                rules[i] = _update_tracked(rules[i], item)
            continue
        if item.key in rejected:
            continue
        in_group = row_key == item.key
        if (covered[in_group] != "").all():
            continue
        rules.append(rule_from_found(item))
        added.append(item.name)
    return rules, added


def describe(rule: dict) -> str:
    """One line about a found subscription, for the review list."""
    prices = rule["price_history"]
    parts = [rule["frequency"] or "Repeating"]
    if prices:
        parts.append(" → ".join(f"${p['amount']:,.2f}" + (f" from {p['date']}" if i else "") for i, p in enumerate(prices)))
    if rule["start"]:
        parts.append(f"since {rule['start']}")
    if rule["end"]:
        parts.append(f"stopped after {rule['end']}")
    return ", ".join(parts)



def refresh_subscriptions(
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
    rules_path: Path | None = None,
) -> list[str]:
    """Look for subscriptions, save any rule changes and rebuild the master file.

    Returns the names of newly found subscriptions.
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    rules_path = Path(rules_path) if rules_path is not None else default_rules_path(raw_path)
    raw = load_raw(raw_path, master_path)
    rules = load_rules(rules_path)
    updated, added = update_rules_from_data(raw, rules, load_rejected(rules_path))
    if updated != rules:
        save_rules(updated, rules_path)
    rebuild_master(raw_path, master_path, rules_path)
    return added
