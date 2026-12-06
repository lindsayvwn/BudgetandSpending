"""The Spending Rules tab of the app."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from .categories import PRESET_CATEGORIES, category_users, visible_categories
from .detect import describe, update_rules_from_data
from .master import build_master, master_rows, rebuild_master
from .checks import rule_overlaps
from .merchants import canonical_name, known_names, merchant_clashes
from .rules import (
    MATCH_TYPES,
    STATUSES,
    clean_rule,
    current_price,
    join_patterns,
    load_categories,
    load_hidden_categories,
    load_merchants,
    match_rules,
    load_rejected,
    load_rules,
    new_id,
    save_hidden_categories,
    save_rules,
)

ANY_COMPANY = "Any"


def _as_date(value):
    return None if not value else date.fromisoformat(value)


BASIC_COLUMNS = ["Name", "Match", "Pattern", "Classification", "Min amount", "Max amount", "Company", "Category", "Merchant",
                 "Matches", "Notes"]
DETAIL_COLUMNS = ["Confirmed", "Status", "Start", "End", "Current price", "Every", "Auto-track"]
TABLE_COLUMNS = ["id", "Confirmed", "Name", "Match", "Pattern", "Classification", "Company", "Min amount", "Max amount",
                 "Category", "Merchant", "Status", "Start", "End", "Current price", "Every", "Matches", "Auto-track", "Notes"]


def _rules_table(rules: list[dict], counts: dict[str, int]) -> pd.DataFrame:
    rows = [
        {
            "id": r["id"],
            "Name": r["name"],
            "Match": r["match"],
            "Pattern": r["pattern"],
            "Company": r["company"] or ANY_COMPANY,
            "Classification": r["classification"],
            "Min amount": r["min_amount"],
            "Max amount": r["max_amount"],
            "Category": r["category"],
            "Merchant": r["merchant"],
            "Status": r["status"],
            "Start": _as_date(r["start"]),
            "End": _as_date(r["end"]),
            "Current price": current_price(r),
            "Matches": counts.get(r["id"], 0),
            "Notes": r["notes"],
            "Every": r["frequency"],
            "Confirmed": r["confirmed"],
            "Auto-track": r["track"],
        }
        for r in rules
    ]
    table = pd.DataFrame(rows, columns=TABLE_COLUMNS)
    table["Start"] = table["Start"].astype(object)
    table["End"] = table["End"].astype(object)
    for col in ("Min amount", "Max amount"):
        table[col] = pd.to_numeric(table[col], errors="coerce")
    return table


def filter_rules(rules: list[dict], text: str = "", categories=(), statuses=()) -> list[dict]:
    """Rules whose name, pattern, merchant, classification or notes contain text, in the picked categories/statuses."""
    text = text.strip().lower()
    out = []
    for r in rules:
        haystack = " ".join(str(r.get(k) or "") for k in ("name", "pattern", "merchant", "classification", "notes"))
        if text and text not in haystack.lower():
            continue
        if categories and r["category"] not in categories:
            continue
        if statuses and r["status"] not in statuses:
            continue
        out.append(r)
    return out


def merge_filtered(rules: list[dict], shown: list[dict], edited: list[dict]) -> list[dict]:
    """Put edits made on a filtered table back into the full list.

    Rules that were hidden stay as they are, a shown rule missing from edited was
    deleted, and rules with new ids were added.
    """
    shown_ids = {r["id"] for r in shown}
    by_id = {r["id"]: r for r in edited}
    out = []
    for r in rules:
        if r["id"] not in shown_ids:
            out.append(r)
        elif r["id"] in by_id:
            out.append(by_id[r["id"]])
    known = {r["id"] for r in rules}
    return out + [r for r in edited if r["id"] not in known]


def _blank(value) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _rules_from_table(edited: pd.DataFrame, old: list[dict]) -> list[dict]:
    """Turn the edited table back into rules, keeping each rule's price history."""
    by_id = {r["id"]: r for r in old}
    out = []
    for _, row in edited.iterrows():
        pattern = "" if _blank(row.get("Pattern")) else str(row["Pattern"]).strip()
        name = "" if _blank(row.get("Name")) else str(row["Name"]).strip()
        classification = "" if _blank(row.get("Classification")) else str(row["Classification"]).strip()
        if not pattern and not name and not classification:
            continue  # an empty new row
        rid = "" if _blank(row.get("id")) else str(row["id"])
        previous = by_id.get(rid, {})
        company = "" if _blank(row.get("Company")) else str(row["Company"])
        rule = clean_rule(
            {
                **previous,
                "id": rid or new_id(),
                "name": name,
                "match": row.get("Match"),
                "pattern": pattern,
                "company": "" if company == ANY_COMPANY else company,
                "classification": classification,
                "min_amount": None if _blank(row.get("Min amount")) else row["Min amount"],
                "max_amount": None if _blank(row.get("Max amount")) else row["Max amount"],
                "category": row.get("Category"),
                "merchant": "" if _blank(row.get("Merchant")) else row["Merchant"],
                "status": row.get("Status"),
                "start": None if _blank(row.get("Start")) else row["Start"],
                "end": None if _blank(row.get("End")) else row["End"],
                "notes": row.get("Notes"),
                "confirmed": True if _blank(row.get("Confirmed")) else bool(row["Confirmed"]),
                "track": False if _blank(row.get("Auto-track")) else bool(row["Auto-track"]),
            }
        )
        # Giving a rule an end date that has passed retires it.
        if rule["end"] and rule["end"] <= date.today().isoformat() and rule["status"] != "Retired":
            if previous.get("end") != rule["end"]:
                rule["status"] = "Retired"
        out.append(rule)
    return out


def _bump(name: str) -> None:
    st.session_state[name] = st.session_state.get(name, 0) + 1


def _save_and_reload(
    rules: list[dict],
    rules_path: Path,
    message: str,
    rejected: list[str] | None = None,
    categories: list[str] | None = None,
    undoable: bool = True,
    hidden: list[str] | None = None,
) -> None:
    """Save, re-apply the rules to the master file and redraw. The step before can be undone once.

    `hidden` replaces the list of removed standard categories.
    """
    if undoable:
        st.session_state["rules_undo"] = {
            "what": message,
            "rules": load_rules(rules_path),
            "rejected": load_rejected(rules_path),
            "categories": load_categories(rules_path),
            "hidden": load_hidden_categories(rules_path),
        }
    else:
        st.session_state.pop("rules_undo", None)
    # Use the Merchants tab's spelling, so "amazon" in a rule and "Amazon" there are one merchant.
    names = known_names(load_merchants(rules_path), [])
    rules = [{**r, "merchant": canonical_name(r.get("merchant"), names)} if r.get("merchant") else r for r in rules]
    save_rules(rules, rules_path, rejected, categories)
    if hidden is not None:
        save_hidden_categories(rules_path, hidden)
    rebuild_master(rules_path=rules_path)
    _bump("rules_editor_version")
    st.session_state["rules_message"] = message
    st.rerun()


def _show_message_and_undo(rules_path: Path) -> None:
    """The last change, with an Undo button that stays until the next change."""
    message = st.session_state.get("rules_message")
    if not message:
        return
    undo = st.session_state.get("rules_undo")
    cols = st.columns([5, 1])
    cols[0].success(message)
    if undo and cols[1].button("Undo", help="Put things back the way they were before this change"):
        _save_and_reload(undo["rules"], rules_path, f"Undid: {undo['what']}", undo["rejected"],
                         undo["categories"], undoable=False, hidden=undo.get("hidden"))


HOW_IT_WORKS = """
**How subscriptions are found**

- The app looks at money going out. The start of each Description, up to the first word with a
  number in it, is the merchant: "HULU 877-8244858 CA" is HULU.
- Charges from the same merchant and company count as a subscription when there are 3 or more
  about a month, 2 months or 3 months apart, or 2 or more about a year apart.
- A bill that comes about once a month but changes in amount (like gas or electric going up in
  winter) is suggested as **Utilities**, as long as the biggest bill is no more than 5 times the
  smallest. Credit card payments are never suggested.
- If one description has charges of very different sizes (like $116 monthly and $19.54 every
  2 months), they're split by amount and each can become its own subscription.
- Each charge can be up to 25% more or less than the one before, so a price increase stays the
  same subscription and is added to its price history.
- It's marked Retired when the next charge is more than 45 days late (400 for yearly).
- Found ones get Category Subscription straight away and wait above for you to Confirm or Reject.
  Made a mistake? Click Undo next to the green message, untick Confirmed in the table, or
  Restore it from Rejected suggestions.

**How to add a rule**

1. Need a new Category? Add it under *Your categories* first. It's saved with your rules on
   your computer, not on GitHub.
2. Fill in *Add a rule*: what the Description looks like, and what to set. For example, when the
   Description contains `DEPOSIT - ACH ACME`, set Category to **Paycheck** and Merchant to
   **ACME Corp**. Paycheck rows go to the Income tab.
3. Check the preview of matching transactions, then click **Add rule**.

**How to read and change the rules table**

- *When Description…* and *…this text* say which transactions a rule covers. Put several texts,
  separated by `|`, to match any of them: `verizon | vzwrlss`. Picking several descriptions in
  *Add a rule* fills this in for you.
- *…and Classification has* checks the bank's Classification, like `UTILITIES`. It works on its
  own too: Classification UTILITIES → Utilities. Rows from files without a Classification aren't
  affected, so keep Description rules (or let the app find the bills) for those.
- *Amount from* and *Amount to* limit it to amounts between them. Set both to 19.99 for exactly $19.99.
  Rules with an amount are checked first, so "verizon, exactly 19.99 → Mom's Wifi" wins over
  "verizon → Phone". Rules on Classification alone are checked last. Otherwise the higher rule in the
  table wins.
- *Set Category to* and *Set Merchant to* are what the rule does.
- Tick *Show subscription details* for Status, Start, End, prices and Auto-track.
- Edit any cell; it saves by itself as soon as you leave the cell. To delete a rule, tick the box
  at the left of its row and press Delete. A Category you pick by hand on the master sheet always beats a rule.
"""


def _show_categories(raw: pd.DataFrame, rules: list[dict], rules_path: Path, custom: list[str]) -> None:
    """Every category in the pick lists, in one place, each removable unless a rule or merchant uses it."""
    hidden = load_hidden_categories(rules_path)
    merchants = load_merchants(rules_path)
    statement = raw["category"].fillna("").astype(str) if not raw.empty else pd.Series(dtype=str)
    picked = raw["category_override"].fillna("").astype(str) if not raw.empty else pd.Series(dtype=str)
    statement_counts = statement[statement != ""].str.strip().str.casefold().value_counts().to_dict()
    standard = {c.casefold() for c in PRESET_CATEGORIES}
    yours = {c.casefold() for c in custom}
    names = visible_categories(hidden, custom, [r["category"] for r in rules], [m["category"] for m in merchants],
                               statement, picked)
    with st.expander(f"Your categories ({len(names)})"):
        st.caption(
            "Every category in the Category lists on this tab, the Merchants tab and the master sheet: the "
            "standard ones, the ones from your statements (like Shopping from a Chase file) and the ones you added. "
            "Remove takes it out of those lists. A category can't be removed while a rule or a merchant's Default "
            "Category uses it. Saved in your rules file, never on GitHub."
        )
        with st.form("add_category", clear_on_submit=True, border=False):
            cols = st.columns([4, 1])
            new = cols[0].text_input("New category", placeholder="Mom's Wifi", label_visibility="collapsed")
            if cols[1].form_submit_button("Add category") and new.strip():
                name = " ".join(new.split())
                hidden_match = next((h for h in hidden if h.casefold() == name.casefold()), None)
                if hidden_match:
                    _save_and_reload(rules, rules_path, f"Brought back the category {hidden_match}.",
                                     hidden=[h for h in hidden if h != hidden_match])
                elif name.casefold() in {c.casefold() for c in names}:
                    st.info(f"{name} is already a category.")
                else:
                    _save_and_reload(rules, rules_path, f"Added the category {name}.", categories=custom + [name])

        for name in names:
            key = name.casefold()
            kind = "Standard" if key in standard else "Yours" if key in yours else (
                "From statements" if key in statement_counts else "Picked on transactions")
            cols = st.columns([3, 1, 2])
            cols[0].write(name)
            cols[1].caption(kind)
            users = category_users(name, rules, merchants)
            if users:
                shown = ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")
                cols[2].caption(f"Used by {shown}")
                continue
            if cols[2].button("Remove", key=f"remove_cat_{name}",
                              help=f"{statement_counts[key]} transaction(s) keep it from the statement until you "
                              "change them" if key in statement_counts else None):
                _save_and_reload(
                    rules, rules_path, f"Removed the category {name}.",
                    categories=[c for c in custom if c.casefold() != key],
                    hidden=hidden + [name] if key not in yours or key in standard or key in statement_counts else hidden,
                )
        if hidden:
            st.caption("Removed: " + ", ".join(sorted(hidden, key=str.lower))
                       + ". Type one in the box above and click Add category to bring it back.")


def _show_rejected(raw: pd.DataFrame, rules: list[dict], rules_path: Path, rejected: list[str]) -> None:
    with st.expander(f"Rejected suggestions ({len(rejected)})"):
        if not rejected:
            st.caption("Nothing rejected yet.")
            return
        st.caption("These aren't suggested again. Restore one to bring it back as a suggestion to check.")
        for key in rejected:
            company, _, merchant = key.partition("|")
            cols = st.columns([4, 1])
            cols[0].write(f"{merchant} ({company})")
            if cols[1].button("Restore", key=f"restore_{key}"):
                remaining = [k for k in rejected if k != key]
                restored, added = update_rules_from_data(raw, rules, remaining)
                note = "" if added else " It doesn't look like a subscription in your data any more, so it isn't listed."
                _save_and_reload(restored, rules_path, f"Restored {merchant}.{note}", remaining)


def show_rules_tab(raw: pd.DataFrame, rules: list[dict], rules_path: Path) -> None:
    st.subheader("Spending rules")
    st.caption(
        "A rule says: when a transaction looks like this, set its Category (and Merchant) to that. "
        "For example, Description contains DEPOSIT - ACH ACME means Category Paycheck, Merchant ACME Corp. "
        "Open *How it works* below for the details."
    )
    _show_message_and_undo(rules_path)

    rejected = load_rejected(rules_path)
    custom = load_categories(rules_path)
    _show_review(rules, rules_path, rejected)
    _show_rejected(raw, rules, rules_path, rejected)

    with st.expander("How it works", expanded=False):
        st.markdown(HOW_IT_WORKS)

    _show_categories(raw, rules, rules_path, custom)

    master = build_master(raw, rules, with_rule=True, merchants=load_merchants(rules_path)) if not raw.empty else None
    counts = master["Rule"][master["Rule"] != ""].value_counts().to_dict() if master is not None else {}

    companies = sorted(set(raw["source"].dropna()) - {""}) if not raw.empty else []
    categories = visible_categories(
        load_hidden_categories(rules_path),
        custom,
        [r["category"] for r in rules],
        master["Category"].dropna() if master is not None else [],
    )

    _show_rule_builder(master, rules, rules_path, categories, companies, raw)

    st.markdown("##### Your rules")
    details = st.toggle("Show subscription details", help="Status, Start, End, prices, how often and Auto-track")
    f1, f2, f3 = st.columns([2, 2, 2])
    search = f1.text_input("Filter rules", placeholder="Search name, text, merchant, notes", key="rules_filter_text")
    pick_cats = f2.multiselect(
        "Category", sorted({r["category"] for r in rules if r["category"]}), key="rules_filter_cats",
        placeholder="All categories",
    )
    pick_status = f3.multiselect(
        "Status", [s for s in STATUSES if any(r["status"] == s for r in rules)], key="rules_filter_status",
        placeholder="All statuses",
    )
    shown = filter_rules(rules, search, pick_cats, pick_status)
    filtering = len(shown) != len(rules)
    if filtering:
        st.caption(f"Showing {len(shown)} of {len(rules)} rules. Clear the filters to see them all.")
    table = _rules_table(shown, counts)
    version = st.session_state.get("rules_editor_version", 0)
    edited = st.data_editor(
        table,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        # Subscription details go right after the rule's name, so they're in view when switched on.
        column_order=BASIC_COLUMNS[:1] + (DETAIL_COLUMNS if details else []) + BASIC_COLUMNS[1:],
        disabled=["Current price", "Matches", "Every"],
        column_config={
            "Name": st.column_config.TextColumn("Rule name", help="A label for the rule, like Hulu"),
            "Match": st.column_config.SelectboxColumn(
                "When Description…", options=MATCH_TYPES, default="contains", required=True
            ),
            "Pattern": st.column_config.TextColumn(
                "…this text",
                help="Text to look for in the Description. Separate several with | to match any of them.",
                required=True,
            ),
            "Classification": st.column_config.TextColumn(
                "…and Classification has",
                help="Optional. Only match rows whose bank Classification contains this, like UTILITIES. "
                "Can be used without any Description text.",
            ),
            "Company": st.column_config.SelectboxColumn(
                "Only from", options=[ANY_COMPANY] + companies, default=ANY_COMPANY, help="Only match this company"
            ),
            "Min amount": st.column_config.NumberColumn(
                "Amount from", format="%.2f", min_value=0,
                help="Only match amounts of at least this much (leave blank for no limit)",
            ),
            "Max amount": st.column_config.NumberColumn(
                "Amount to", format="%.2f", min_value=0,
                help="Only match amounts up to this much. Same as Amount from for an exact amount.",
            ),
            "Category": st.column_config.SelectboxColumn("Set Category to", options=categories, required=True),
            "Merchant": st.column_config.TextColumn(
                "Set Merchant to",
                help="Optional. Fills the Merchant column, like ACME Corp. Also listed on the Merchants tab, "
                "where you can rename it.",
            ),
            "Status": st.column_config.SelectboxColumn(options=STATUSES, default="Active", required=True),
            "Start": st.column_config.DateColumn(format="M/D/YYYY", help="Only match on or after this date"),
            "End": st.column_config.DateColumn(
                format="M/D/YYYY", help="Only match on or before this date. A past End retires the rule."
            ),
            "Current price": st.column_config.NumberColumn(
                format="accounting", help="Latest price from the price history below"
            ),
            "Matches": st.column_config.NumberColumn(help="Transactions on the master sheet this rule sets"),
            "Notes": st.column_config.TextColumn(width="medium"),
            "Every": st.column_config.TextColumn(help="How often a found subscription charges"),
            "Confirmed": st.column_config.CheckboxColumn(
                help="Unticked means the app found this subscription and it is waiting for you to check it",
                default=True,
            ),
            "Auto-track": st.column_config.CheckboxColumn(
                help="Let the app update this rule's prices, dates and status from new statements",
                default=False,
            ),
        },
        # The key changes with the toggle and filters: the table keeps its old columns/rows otherwise.
        key=f"rules_editor_{version}_{'details' if details else 'basic'}_{hash((search, tuple(pick_cats), tuple(pick_status)))}",
    )
    st.caption("Changes save automatically as soon as you finish editing a cell. Use Undo above to take one back.")
    if master is not None:
        clashes = merchant_clashes(master_rows(raw), rules, load_merchants(rules_path))
        if len(clashes):
            st.warning(
                f"{len(clashes)} rule(s) set a different merchant than the Merchants tab would for the same rows "
                "(the rule wins): "
                + "; ".join(f"{c['Rule']} sets {c['Rule sets']}, Merchants tab says {c['Merchants tab says']}"
                            for _, c in clashes.iterrows())
            )
        overlaps = rule_overlaps(master_rows(raw), rules)
        if len(overlaps):
            differ = int((~overlaps["Same result"].astype(bool)).sum())
            if differ:
                st.warning(
                    f"{differ} pair(s) of rules catch the same transactions but set different things. "
                    "Only one rule is used per transaction. See *Rules that overlap* below."
                )
            with st.expander(f"Rules that overlap ({len(overlaps)})", expanded=False):
                st.caption(
                    "When two rules match the same transaction, only one is used: rules with an amount limit "
                    "first, then rules on the Description, then rules on Classification alone. Within each group, "
                    "the rule higher in the table wins. An overlap with the same result is harmless; otherwise "
                    "make one rule more specific (an amount, a company or longer text) or delete it."
                )
                st.dataframe(
                    overlaps,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Used": st.column_config.TextColumn("Rule used"),
                        "Also matches": st.column_config.TextColumn("Rule ignored for these rows"),
                        "Example": st.column_config.TextColumn("Example description", width="large"),
                        "Same result": st.column_config.CheckboxColumn(help="Both set the same Category and Merchant"),
                    },
                )
    new_rules = merge_filtered(rules, shown, _rules_from_table(edited, shown))
    if new_rules != rules:
        kept = {r["id"] for r in new_rules}
        # A found subscription you delete is remembered, so it isn't suggested again.
        dropped = [r["detected_key"] for r in rules if r["id"] not in kept and r["detected_key"]]
        _save_and_reload(new_rules, rules_path, "Rules saved and applied.", rejected + dropped)

    if not rules:
        return

    # --- One rule up close ------------------------------------------------
    st.divider()
    st.subheader("Price history and matches")
    names = {r["id"]: f"{r['name'] or r['pattern']} ({r['status']})" for r in rules}
    rid = st.selectbox("Rule", list(names), format_func=names.get)
    rule = next(r for r in rules if r["id"] == rid)

    col_history, col_matches = st.columns([2, 3])
    with col_history:
        st.caption(
            "Each row is a price and the date it started. Add a row when the price changes, "
            "for example 17.99 from 12/1/2025."
        )
        history = pd.DataFrame(rule["price_history"], columns=["date", "amount"])
        history["date"] = history["date"].map(_as_date).astype(object)
        history = history.rename(columns={"date": "From", "amount": "Price"})
        hist_version = st.session_state.get("history_editor_version", 0)
        new_history = st.data_editor(
            history,
            hide_index=True,
            num_rows="dynamic",
            column_config={
                "From": st.column_config.DateColumn(format="M/D/YYYY", required=True),
                "Price": st.column_config.NumberColumn(format="accounting", required=True, min_value=0),
            },
            key=f"history_editor_{rid}_{hist_version}",
        )
        updated = clean_rule(
            {
                **rule,
                "price_history": [
                    {"date": row["From"], "amount": row["Price"]}
                    for _, row in new_history.iterrows()
                    if not _blank(row["From"]) and not _blank(row["Price"])
                ],
            }
        )
        if updated["price_history"] != rule["price_history"]:
            prices = [e["amount"] for e in updated["price_history"]]
            if len(set(prices)) > 1 and updated["status"] == "Active":
                updated["status"] = "Price changed"
            _bump("history_editor_version")
            _save_and_reload(
                [updated if r["id"] == rid else r for r in rules], rules_path, f"Price history for {rule['name']} saved."
            )

    with col_matches:
        if master is None:
            st.caption("No transactions yet.")
        else:
            shown = master[master["Rule"] == rid]
            st.caption(
                f"{len(shown)} transaction(s) on the master sheet get their Category from this rule "
                "(not counting ones you changed by hand)."
            )
            st.dataframe(
                shown[["Date", "Company", "Description", "Outgoing", "Incoming"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "Date": st.column_config.DateColumn(format="M/D/YYYY"),
                    "Outgoing": st.column_config.NumberColumn(format="accounting"),
                    "Incoming": st.column_config.NumberColumn(format="accounting"),
                },
            )


AMOUNT_CHOICES = ["any amount", "exactly", "between"]
CATEGORY_HINTS = {"paycheck": "Paycheck rows go to the Income tab."}


def _pick_description() -> None:
    picked = st.session_state.get("new_rule_pick") or []
    st.session_state["new_rule_text"] = join_patterns(picked)


def _show_rule_builder(
    master: pd.DataFrame | None,
    rules: list[dict],
    rules_path: Path,
    categories: list[str],
    companies: list[str],
    raw: pd.DataFrame | None = None,
) -> None:
    """A step-by-step form for one new rule, with a preview of what it matches."""
    with st.container(border=True):
        st.markdown("##### Add a rule")
        if master is not None:
            descriptions = sorted(master["Description"].dropna().astype(str).unique(), key=str.lower)
            st.multiselect(
                "Start from descriptions in your transactions (optional, pick as many as you like)",
                descriptions,
                placeholder="Type to search, like DEPOSIT - ACH",
                key="new_rule_pick",
                on_change=_pick_description,
                help="Copies the descriptions into the box below, separated by |. The rule matches any of them. "
                "You can shorten them there to the part that stays the same.",
            )
        row = st.columns([2, 4, 2])
        match = row[0].selectbox("When the Description", MATCH_TYPES, key="new_rule_match")
        text = row[1].text_input(
            "this text",
            key="new_rule_text",
            placeholder="DEPOSIT - ACH ACME",
            help="Shorten it to the part that stays the same each time. Separate several with |.",
        )
        company = row[2].selectbox("from", [ANY_COMPANY] + companies, key="new_rule_company")
        known = sorted(set(master["Classification"].dropna().astype(str)) - {""}) if master is not None else []
        picked_classes = st.multiselect(
            "and the bank's Classification is (optional)",
            known,
            key="new_rule_classes",
            placeholder="Like UTILITIES. Leave empty to ignore Classification.",
            help="Use this on its own, without Description text, for a rule like Classification UTILITIES → Utilities. "
            "Banks that don't send a Classification aren't affected, so keep Description rules too.",
        )

        row = st.columns([2, 2, 2])
        amount_kind = row[0].selectbox("and the amount is", AMOUNT_CHOICES, key="new_rule_amount_kind")
        low = high = None
        if amount_kind == "exactly":
            low = high = row[1].number_input("Amount", min_value=0.0, step=1.0, format="%.2f", key="new_rule_exact")
        elif amount_kind == "between":
            low = row[1].number_input("From", min_value=0.0, step=1.0, format="%.2f", key="new_rule_low")
            high = row[2].number_input("To", min_value=0.0, step=1.0, format="%.2f", key="new_rule_high")

        row = st.columns([2, 2, 2])
        category = row[0].selectbox(
            "then set Category to", categories, index=None, placeholder="Pick one, like Paycheck", key="new_rule_category"
        )
        merchant = row[1].text_input("and Merchant to (optional)", placeholder="ACME Corp", key="new_rule_merchant")
        name = row[2].text_input("Rule name (optional)", placeholder=merchant or text or "ACME paycheck", key="new_rule_name")
        if category and category.lower() in CATEGORY_HINTS:
            st.caption(CATEGORY_HINTS[category.lower()])

        rule = clean_rule(
            {
                "name": name or merchant or text or (f"Classification {join_patterns(picked_classes)}" if picked_classes else ""),
                "match": match,
                "pattern": text,
                "company": "" if company == ANY_COMPANY else company,
                "classification": join_patterns(picked_classes),
                "min_amount": low,
                "max_amount": high,
                "category": category or "",
                "merchant": merchant,
            }
        )
        if (text.strip() or picked_classes) and master is not None:
            rows = master.rename(
                columns={"Description": "description", "Company": "source", "Date": "transaction_date",
                         "Classification": "classification"}
            )
            rows["amount"] = rows["Outgoing"].fillna(rows["Incoming"])
            hits = master[match_rules(rows, [{**rule, "category": rule["category"] or "x"}]) != ""]
            st.caption(f"This rule matches **{len(hits)}** transaction(s) on the master sheet.")
            if raw is not None and len(hits):
                probe = {**rule, "category": rule["category"] or "x"}
                for _, o in rule_overlaps(master_rows(raw), [probe] + rules, only=rule["id"]).iterrows():
                    other = o["Also matches"] if o["Used"] == _label(probe) else o["Used"]
                    st.warning(
                        f"The rule **{other}** already matches {o['Rows']} of these, like *{o['Example']}*. "
                        f"Only one rule is used per transaction: **{o['Used']}** would win. "
                        "Make the text more specific, or change or delete the other rule."
                    )
            if len(hits):
                st.dataframe(
                    hits[["Date", "Company", "Description", "Outgoing", "Incoming", "Category", "Merchant"]].head(50),
                    hide_index=True,
                    width="stretch",
                    height=min(38 + 35 * len(hits), 250),
                    column_config={
                        "Date": st.column_config.DateColumn(format="M/D/YYYY"),
                        "Outgoing": st.column_config.NumberColumn(format="accounting"),
                        "Incoming": st.column_config.NumberColumn(format="accounting"),
                    },
                )
        ready = bool(text.strip() or picked_classes) and bool(category)
        if st.button("Add rule", type="primary", disabled=not ready,
                     help=None if ready else "Fill in the text (or a Classification) and a Category"):
            for key in ("new_rule_pick", "new_rule_text", "new_rule_merchant", "new_rule_name", "new_rule_category",
                        "new_rule_classes"):
                st.session_state.pop(key, None)
            # New rules go first, so they win over older ones that match the same rows.
            _save_and_reload([rule] + rules, rules_path, f"Added the rule {rule['name']}.")


def _label(rule: dict) -> str:
    return rule["name"] or rule["pattern"]


def _show_review(rules: list[dict], rules_path: Path, rejected: list[str]) -> None:
    """Found subscriptions waiting for a yes or no."""
    waiting = [r for r in rules if not r["confirmed"]]
    if not waiting:
        return
    with st.container(border=True):
        st.markdown(f"**Found {len(waiting)} possible subscription(s) to check**")
        st.caption(
            "These charges repeat with the same description and a similar amount, so their Category "
            "is already set to Subscription. Confirm the ones that are right. Reject removes the rule "
            "and moves it to Rejected suggestions, where you can restore it. To change one, edit it in the table below."
        )
        for rule in waiting:
            cols = st.columns([5, 1, 1])
            cols[0].markdown(f"**{rule['name']}** · {rule['company'] or 'Any'} · {rule['status']}  \n{describe(rule)}")
            if cols[1].button("Confirm", key=f"confirm_{rule['id']}", type="primary"):
                updated = [{**r, "confirmed": True} if r["id"] == rule["id"] else r for r in rules]
                _save_and_reload(updated, rules_path, f"Confirmed {rule['name']}.")
            if cols[2].button("Reject", key=f"reject_{rule['id']}"):
                remaining = [r for r in rules if r["id"] != rule["id"]]
                _save_and_reload(remaining, rules_path, f"Rejected {rule['name']}.",
                                 rejected + [rule["detected_key"]] if rule["detected_key"] else rejected)
        if len(waiting) > 1 and st.button("Confirm all"):
            _save_and_reload([{**r, "confirmed": True} for r in rules], rules_path, "Confirmed all found subscriptions.")
