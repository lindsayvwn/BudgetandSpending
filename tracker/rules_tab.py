"""The Spending Rules tab of the app."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from .categories import PRESET_CATEGORIES
from .master import build_master, rebuild_master
from .rules import (
    MATCH_TYPES,
    STATUSES,
    clean_rule,
    current_price,
    new_id,
    save_rules,
)

ANY_COMPANY = "Any"


def _as_date(value):
    return None if not value else date.fromisoformat(value)


def _rules_table(rules: list[dict], counts: dict[str, int]) -> pd.DataFrame:
    rows = [
        {
            "id": r["id"],
            "Name": r["name"],
            "Match": r["match"],
            "Pattern": r["pattern"],
            "Company": r["company"] or ANY_COMPANY,
            "Category": r["category"],
            "Status": r["status"],
            "Start": _as_date(r["start"]),
            "End": _as_date(r["end"]),
            "Current price": current_price(r),
            "Matches": counts.get(r["id"], 0),
            "Notes": r["notes"],
        }
        for r in rules
    ]
    columns = ["id", "Name", "Match", "Pattern", "Company", "Category", "Status",
               "Start", "End", "Current price", "Matches", "Notes"]
    table = pd.DataFrame(rows, columns=columns)
    table["Start"] = table["Start"].astype(object)
    table["End"] = table["End"].astype(object)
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
                "category": row.get("Category"),
                "status": row.get("Status"),
                "start": None if _blank(row.get("Start")) else row["Start"],
                "end": None if _blank(row.get("End")) else row["End"],
                "notes": row.get("Notes"),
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


def _save_and_reload(rules: list[dict], rules_path: Path, message: str) -> None:
    save_rules(rules, rules_path)
    rebuild_master(rules_path=rules_path)
    st.session_state["rules_message"] = message
    st.rerun()


def show_rules_tab(raw: pd.DataFrame, rules: list[dict], rules_path: Path) -> None:
    st.subheader("Spending rules")
    st.caption(
        "A rule gives every transaction whose Description matches it a Category, for example "
        "Description contains HULU means Subscription. Upper and lower case don't matter. "
        "Rules are checked top to bottom and the first match wins. A Category you pick by hand "
        "on the master sheet always beats a rule. Start and End limit a rule to transactions "
        "on or between those dates, so a retired subscription still labels its old charges."
    )
    if message := st.session_state.pop("rules_message", None):
        st.success(message)

    master = build_master(raw, rules, with_rule=True) if not raw.empty else None
    counts = master["Rule"][master["Rule"] != ""].value_counts().to_dict() if master is not None else {}

    companies = sorted(set(raw["source"].dropna()) - {""}) if not raw.empty else []
    categories = set(PRESET_CATEGORIES) | {r["category"] for r in rules}
    if master is not None:
        categories |= set(master["Category"].dropna())
    categories = sorted(categories - {""})

    table = _rules_table(rules, counts)
    version = st.session_state.get("rules_editor_version", 0)
    edited = st.data_editor(
        table,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        column_order=[c for c in table.columns if c != "id"],
        disabled=["Current price", "Matches"],
        column_config={
            "Name": st.column_config.TextColumn(help="A label for the rule, like Hulu"),
            "Match": st.column_config.SelectboxColumn(options=MATCH_TYPES, default="contains", required=True),
            "Pattern": st.column_config.TextColumn(help="Text to look for in the Description", required=True),
            "Company": st.column_config.SelectboxColumn(
                options=[ANY_COMPANY] + companies, default=ANY_COMPANY, help="Only match this company"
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
        },
        key=f"rules_editor_{version}",
    )
    st.caption("Add a rule in the empty last row. To delete one, tick the box at the left of its row and press Delete.")
    left, right = st.columns([1, 5])
    if left.button("Save rules", type="primary"):
        _bump("rules_editor_version")
        _save_and_reload(_rules_from_table(edited, rules), rules_path, "Rules saved and applied.")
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
