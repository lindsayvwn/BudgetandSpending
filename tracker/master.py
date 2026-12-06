"""Storage for transactions.

Two files live in the data/ folder:

* raw_transactions.csv keeps every row from every statement exactly as
  imported, plus your edits (category override and notes). It is the source
  of truth: duplicates are checked here and returns are matched here.
* master_transactions.csv is the tidy sheet with the columns Date,
  Date Character, Company, Description, Outgoing, Incoming, Remuneration,
  Category, Merchant, Notes, Balance, Classification. It is rebuilt from the raw file after every upload or edit, so make
  category and note changes in the app rather than in the CSV itself.

A third file, rules.json, holds your spending rules (see rules.py). Category
on the master sheet is your hand-picked category if you chose one, otherwise
the first matching rule's category, otherwise the statement's own category.
Merchant is the first matching rule's merchant.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .importers import BANK_SOURCE, RAW_COLUMNS
from .rules import default_rules_path, load_rules, match_rules, rule_categories, rule_field
from .spending import match_credits_to_sales
from .transfers import transfer_labels

# Card rows that make it onto the master sheet (see spending.py for the rules).
_CARD_STATUSES_SHOWN = {"spend", "unmatched return"}

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_RAW_PATH = DATA_DIR / "raw_transactions.csv"
DEFAULT_MASTER_PATH = DATA_DIR / "master_transactions.csv"

EDIT_COLUMNS = ["category_override", "notes"]
STORE_COLUMNS = RAW_COLUMNS + EDIT_COLUMNS

MASTER_COLUMNS = [
    "Date",
    "Date Character",
    "Company",
    "Description",
    "Outgoing",
    "Incoming",
    "Remuneration",
    "Category",
    "Merchant",
    "Notes",
    # From the bank file, tacked on for now.
    "Balance",
    "Classification",
    # Filled when the row is one side of a move between your own accounts (see transfers.py).
    "Transfer",
]

# Company names used by earlier versions of the app.
_OLD_SOURCE_NAMES = {"Amazon card": "Amazon"}


def _read_store_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in STORE_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df["source"] = df["source"].replace(_OLD_SOURCE_NAMES)
    df["transaction_date"] = pd.to_datetime(df["transaction_date"]).dt.date
    df["post_date"] = pd.to_datetime(df["post_date"].replace("", None)).dt.date
    df["amount"] = pd.to_numeric(df["amount"])
    return df[STORE_COLUMNS]


def load_raw(raw_path: Path = DEFAULT_RAW_PATH, master_path: Path = DEFAULT_MASTER_PATH) -> pd.DataFrame:
    raw_path, master_path = Path(raw_path), Path(master_path)
    if raw_path.exists():
        return _read_store_csv(raw_path)
    # The first version of the app kept raw rows in master_transactions.csv.
    if master_path.exists():
        old = pd.read_csv(master_path, nrows=0)
        if "id" in old.columns:
            return _read_store_csv(master_path)
    return pd.DataFrame(columns=STORE_COLUMNS)


def master_rows(raw: pd.DataFrame) -> pd.DataFrame:
    """Raw rows that appear on the master sheet.

    Card rows follow the spending rules: payments, and purchases cancelled by a
    matching payment or return, are left out. Every bank row (any company read
    with the bank layout) is kept.
    """
    checked = match_credits_to_sales(raw)
    # Bank-layout rows have no Type (whatever the company is called); keep all of them.
    is_bank = (checked["source"] == BANK_SOURCE) | (checked["type"].fillna("").astype(str).str.strip() == "")
    keep = checked["status"].isin(_CARD_STATUSES_SHOWN) | is_bank
    return checked[keep]


def automatic_category(rows: pd.DataFrame, rules: list[dict] | None) -> pd.Series:
    """The Category a row gets without a hand-picked one: the first matching rule's, else the statement's."""
    from_rule = rule_categories(rows, rules)
    statement = rows["category"].fillna("").astype(str)
    return from_rule.where(from_rule != "", statement)


_MASTER_CACHE: dict[tuple, pd.DataFrame] = {}


def _cache_key(raw: pd.DataFrame, rules, with_rule: bool) -> tuple:
    import json

    raw_hash = int(pd.util.hash_pandas_object(raw, index=False).sum()) if len(raw) else 0
    extra = json.dumps(rules or [], sort_keys=True, default=str)
    return (raw_hash, tuple(raw.columns), len(raw), extra, with_rule)


def build_master(
    raw: pd.DataFrame,
    rules: list[dict] | None = None,
    with_rule: bool = False,
) -> pd.DataFrame:
    """Build the master sheet. The index is each row's id, for saving edits.

    With `with_rule`, last columns "Rule" and "Merchant rule" hold the id of the
    rule that set each row's Category and Merchant ("" when none did). They are
    for the app, not the file.

    The same inputs give the same sheet, so recent results are kept and reused:
    the app asks for it several times on every click.
    """
    key = _cache_key(raw, rules, with_rule)
    if key in _MASTER_CACHE:
        return _MASTER_CACHE[key].copy()
    master = _build_master(raw, rules, with_rule)
    if len(_MASTER_CACHE) >= 8:
        _MASTER_CACHE.pop(next(iter(_MASTER_CACHE)))
    _MASTER_CACHE[key] = master
    return master.copy()


def _build_master(
    raw: pd.DataFrame,
    rules: list[dict] | None,
    with_rule: bool,
) -> pd.DataFrame:
    rows = master_rows(raw)
    dates = pd.to_datetime(rows["transaction_date"])
    override = rows["category_override"].fillna("").astype(str).str.strip()
    amount = pd.to_numeric(rows["amount"])
    # Negative amounts are money out, positive are money in; both shown as positive numbers.
    outgoing = (-amount).where(amount < 0)
    incoming = amount.where(amount > 0)
    master = pd.DataFrame(
        {
            "Date": rows["transaction_date"],
            "Date Character": dates.dt.year.astype(str) + " " + dates.dt.month_name(),
            "Company": rows["source"],
            "Description": rows["description"].fillna(""),
            "Outgoing": outgoing.round(2),
            "Incoming": incoming.round(2),
            "Remuneration": "",
            "Category": override.where(override != "", automatic_category(rows, rules)),
            "Merchant": rule_field(rows, rules, "merchant") if len(rows) else "",
            "Notes": rows["notes"].fillna(""),
            "Balance": pd.to_numeric(rows["balance"].replace("", None), errors="coerce"),
            "Classification": rows["classification"].fillna(""),
            "Transfer": transfer_labels(rows) if len(rows) else "",
        }
    )
    columns = list(MASTER_COLUMNS)
    if with_rule:
        matched = match_rules(rows, rules)
        master["Rule"] = matched.where(override == "", "").values
        master["Merchant rule"] = match_rules(rows, rules, needs="merchant").values
        columns += ["Rule", "Merchant rule"]
    master.index = rows["id"].values
    master.index.name = "id"
    return master.sort_values("Date", ascending=False, kind="stable")[columns]


def _rules_path(raw_path: Path, rules_path: Path | None) -> Path:
    return rules_path if rules_path is not None else default_rules_path(raw_path)


def _rules_for(raw_path: Path, rules_path: Path | None) -> list[dict]:
    return load_rules(_rules_path(raw_path, rules_path))


def _save(raw: pd.DataFrame, raw_path: Path, master_path: Path, rules: list[dict], rules_path: Path | None = None) -> None:
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw.sort_values(["transaction_date", "source"], ascending=[False, True]).to_csv(raw_path, index=False)
    build_master(raw, rules).to_csv(master_path, index=False)


def rebuild_master(
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
    rules_path: Path | None = None,
) -> None:
    """Rewrite the master file with the current rules (after rules change)."""
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path)
    if raw.empty:
        return
    _save(raw, raw_path, master_path, _rules_for(raw_path, rules_path), rules_path)


def add_to_master(
    new_rows: pd.DataFrame,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
    rules_path: Path | None = None,
) -> tuple[int, int]:
    """Add a statement's rows, skipping any already stored.

    Returns (rows added, rows skipped as duplicates).
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path)
    fresh = new_rows[~new_rows["id"].isin(set(raw["id"]))].copy()
    for col in EDIT_COLUMNS:
        fresh[col] = ""
    combined = pd.concat([raw, fresh], ignore_index=True) if len(raw) else fresh[STORE_COLUMNS]
    _save(combined, raw_path, master_path, _rules_for(raw_path, rules_path), rules_path)
    return len(fresh), len(new_rows) - len(fresh)


def save_edits(
    edited_master: pd.DataFrame,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
    rules_path: Path | None = None,
) -> None:
    """Store Category and Notes changes made to the spending sheet.

    `edited_master` is a build_master() result (indexed by id) after edits.
    A Category equal to the one the row would get anyway (from a rule, or the
    statement) clears the override, so later rule changes still reach it.
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    rules = _rules_for(raw_path, rules_path)
    raw = load_raw(raw_path, master_path).set_index("id")
    ids = [i for i in edited_master.index if i in raw.index]
    edits = edited_master.loc[ids]
    category = edits["Category"].fillna("").astype(str).str.strip()
    automatic = automatic_category(raw.loc[ids].reset_index(), rules).values
    raw.loc[ids, "category_override"] = category.where(category.values != automatic, "").values
    raw.loc[ids, "notes"] = edits["Notes"].fillna("").astype(str).values
    _save(raw.reset_index()[STORE_COLUMNS], raw_path, master_path, rules, rules_path)


def rename_override(
    old: str,
    new: str,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
) -> list[str]:
    """Hand-picked Categories named `old` (any case) become `new`. Returns the ids changed.

    The master file is rebuilt afterwards by whoever saves the rules.
    """
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path)
    if raw.empty:
        return []
    hit = raw["category_override"].fillna("").astype(str).str.strip().str.casefold() == old.strip().casefold()
    if not hit.any():
        return []
    raw.loc[hit, "category_override"] = new
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw.sort_values(["transaction_date", "source"], ascending=[False, True]).to_csv(raw_path, index=False)
    return list(raw.loc[hit, "id"])


def set_override(
    ids: list[str],
    value: str,
    raw_path: Path = DEFAULT_RAW_PATH,
    master_path: Path = DEFAULT_MASTER_PATH,
) -> None:
    """Set the hand-picked Category of these rows (used to undo a rename)."""
    raw_path, master_path = Path(raw_path), Path(master_path)
    raw = load_raw(raw_path, master_path)
    if raw.empty or not ids:
        return
    raw.loc[raw["id"].isin(set(ids)), "category_override"] = value
    raw.sort_values(["transaction_date", "source"], ascending=[False, True]).to_csv(raw_path, index=False)
