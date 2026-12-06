"""The Spending Rules tab of the app."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from .categories import PRESET_CATEGORIES
from .detect import describe, update_rules_from_data
from .master import build_master, rebuild_master
from .rules import (
    MATCH_TYPES,
    STATUSES,
    clean_rule,
    current_price,
    load_categories,
    load_rejected,
    load_rules,
    new_id,
    save_rules,
)

ANY_COMPANY = "Any"


def _as_date(value):
    return None if not value else date.fromisoformat(value)


TABLE_COLUMNS = ["id", "Confirmed", "Name", "Match", "Pattern", "Company", "Min amount", "Max amount",
                 "Category", "Status", "Start", "End", "Current price", "Every", "Matches", "Auto-track", "Notes"]


def _rules_table(rules: list[dict], counts: dict[str, int]) -> pd.DataFrame:
    rows = [
        {
            "id": r["id"],
            "Name": r["name"],
            "Match": r["match"],
            "Pattern": r["pattern"],
            "Company": r["company"] or ANY_COMPANY,
            "Min amount": r["min_amount"],
            "Max amount": r["max_amount"],
            "Category": r["category"],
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
        if not pattern and not name:
            continue  # an empty new row
        rid = "" if _blank(row.get("id")) else str(row["id"])
        previous = by_id.get(rid, {})
        company = "" if _blank(row.get("Company")) else str(row["Company"])
        rule = clean_rule(
            {
                **previous,
                "id": rid or new_id(),
                "name": name or pattern,
                "match": row.get("Match"),
                "pattern": pattern,
                "company": "" if company == ANY_COMPANY else company,
                "min_amount": None if _blank(row.get("Min amount")) else row["Min amount"],
                "max_amount": None if _blank(row.get("Max amount")) else row["Max amount"],
                "category": row.get("Category"),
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
) -> None:
    """Save, re-apply the rules to the master file and redraw. The step before can be undone once."""
    if undoable:
        st.session_state["rules_undo"] = {
            "what": message,
            "rules": load_rules(rules_path),
            "rejected": load_rejected(rules_path),
            "categories": load_categories(rules_path),
        }
    else:
        st.session_state.pop("rules_undo", None)
    save_rules(rules, rules_path, rejected, categories)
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
                         undo["categories"], undoable=False)


HOW_IT_WORKS = """
**How subscriptions are found**

- The app looks at money going out. The start of each Description, up to the first word with a
  number in it, is the merchant: "HULU 877-8244858 CA" is HULU.
- Charges from the same merchant and company count as a subscription when there are 3 or more
  about a month apart (Monthly), or 2 or more about a year apart (Yearly).
- Each charge can be up to 25% more or less than the one before, so a price increase stays the
  same subscription and is added to its price history.
- It's marked Retired when the next charge is more than 45 days late (400 for yearly).
- Found ones get Category Subscription straight away and wait above for you to Confirm or Reject.
  Made a mistake? Click Undo next to the green message, untick Confirmed in the table, or
  Restore it from Rejected suggestions.

**How to use the rules table**

1. Need a new Category? Add it under *Your categories* first. It's saved with your rules on
   your computer, not on GitHub.
2. Add a rule in the empty last row. Pattern is the text to look for in the Description.
   Put several, separated by commas, to match any of them: `verizon, vzwrlss`.
3. Min amount and Max amount limit the rule to amounts between them. Set both to 19.99 to match
   exactly $19.99.
4. Rules with an amount are checked first, so "verizon, 19.99 to 19.99 means Mom's Wifi" wins over
   "verizon means Phone". After that, the higher rule in the table wins.
5. Company, Start and End are optional limits. A past End retires a subscription but keeps its
   old charges labelled.
6. Click **Save rules**. To delete a rule, tick the box at the left of its row and press Delete
   first. A Category you pick by hand on the master sheet always beats a rule.
"""


def _show_categories(rules: list[dict], rules_path: Path, custom: list[str]) -> None:
    with st.expander(f"Your categories ({len(custom)})"):
        st.caption(
            "Categories you add here show up in the Category lists on this tab and on the master sheet. "
            "They are saved in your rules file, so they never go to GitHub."
        )
        with st.form("add_category", clear_on_submit=True, border=False):
            cols = st.columns([4, 1])
            new = cols[0].text_input("New category", placeholder="Mom's Wifi", label_visibility="collapsed")
            if cols[1].form_submit_button("Add category") and new.strip():
                name = new.strip()
                if name.lower() in {c.lower() for c in custom + PRESET_CATEGORIES}:
                    st.info(f"{name} is already a category.")
                else:
                    _save_and_reload(rules, rules_path, f"Added the category {name}.", categories=custom + [name])
        in_use = {r["category"] for r in rules}
        for name in custom:
            cols = st.columns([4, 1])
            cols[0].write(name)
            if name in in_use:
                cols[1].caption("Used by a rule")
            elif cols[1].button("Remove", key=f"remove_cat_{name}"):
                _save_and_reload(rules, rules_path, f"Removed the category {name}.",
                                 categories=[c for c in custom if c != name])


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
        "A rule gives every transaction that matches it a Category, for example Description contains "
        "HULU means Subscription. See *How it works* below for the details."
    )
    _show_message_and_undo(rules_path)

    rejected = load_rejected(rules_path)
    custom = load_categories(rules_path)
    _show_review(rules, rules_path, rejected)
    _show_rejected(raw, rules, rules_path, rejected)

    with st.container(border=True):
        st.markdown("##### How it works")
        st.markdown(HOW_IT_WORKS)

    _show_categories(rules, rules_path, custom)

    master = build_master(raw, rules, with_rule=True) if not raw.empty else None
    counts = master["Rule"][master["Rule"] != ""].value_counts().to_dict() if master is not None else {}

    companies = sorted(set(raw["source"].dropna()) - {""}) if not raw.empty else []
    categories = set(PRESET_CATEGORIES) | set(custom) | {r["category"] for r in rules}
    if master is not None:
        categories |= set(master["Category"].dropna())
    categories = sorted(categories - {""}, key=str.lower)

    table = _rules_table(rules, counts)
    version = st.session_state.get("rules_editor_version", 0)
    edited = st.data_editor(
        table,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        column_order=[c for c in table.columns if c != "id"],
        disabled=["Current price", "Matches", "Every"],
        column_config={
            "Name": st.column_config.TextColumn(help="A label for the rule, like Hulu"),
            "Match": st.column_config.SelectboxColumn(options=MATCH_TYPES, default="contains", required=True),
            "Pattern": st.column_config.TextColumn(
                help="Text to look for in the Description. Separate several with commas to match any of them.",
                required=True,
            ),
            "Company": st.column_config.SelectboxColumn(
                options=[ANY_COMPANY] + companies, default=ANY_COMPANY, help="Only match this company"
            ),
            "Min amount": st.column_config.NumberColumn(
                format="%.2f", min_value=0, help="Only match amounts of at least this much (leave blank for no limit)"
            ),
            "Max amount": st.column_config.NumberColumn(
                format="%.2f", min_value=0, help="Only match amounts up to this much. Same as Min for an exact amount."
            ),
            "Category": st.column_config.SelectboxColumn(options=categories, required=True),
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
        key=f"rules_editor_{version}",
    )
    left, right = st.columns([1, 5])
    if left.button("Save rules", type="primary"):
        new_rules = _rules_from_table(edited, rules)
        kept = {r["id"] for r in new_rules}
        # A found subscription you delete is remembered, so it isn't suggested again.
        dropped = [r["detected_key"] for r in rules if r["id"] not in kept and r["detected_key"]]
        _save_and_reload(new_rules, rules_path, "Rules saved and applied.", rejected + dropped)
    if right.button("Undo unsaved changes"):
        _bump("rules_editor_version")
        st.rerun()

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
        if st.button("Save price history"):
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
            prices = [e["amount"] for e in updated["price_history"]]
            if len(set(prices)) > 1 and updated["status"] == "Active":
                updated["status"] = "Price changed"
            _bump("history_editor_version")
            _save_and_reload(
                [updated if r["id"] == rid else r for r in rules], rules_path, "Price history saved."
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
