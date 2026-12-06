"""The Merchants tab of the app."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from .master import build_master, rebuild_master
from .merchants import add_mapping, clean_merchant, merchant_names, needs_merchant
from .rules import load_merchants, load_not_merchants, load_rules, save_merchants

ACTIONS = ["", "Save merchant", "Not a merchant"]
MAX_GROUPS = 150


def _bump(name: str) -> None:
    st.session_state[name] = st.session_state.get(name, 0) + 1


def _save(rules_path: Path, message: str, merchants=None, not_merchants=None, undoable: bool = True) -> None:
    if undoable:
        st.session_state["merchants_undo"] = {
            "what": message,
            "merchants": load_merchants(rules_path),
            "not_merchants": load_not_merchants(rules_path),
        }
    else:
        st.session_state.pop("merchants_undo", None)
    save_merchants(rules_path, merchants, not_merchants)
    rebuild_master(rules_path=rules_path)
    st.session_state["merchants_message"] = message
    _bump("merchants_version")
    st.rerun()


def _as_rows(master: pd.DataFrame) -> pd.DataFrame:
    return master.rename(columns={"Description": "description", "Company": "source", "Date": "transaction_date"})


HOW = """
The bank's Description is messy, like `WDRL-POS VZWRLSS*APOCC V 899`. Tell the app once which
business it is and it fills the **Merchant** column on the master sheet for every matching row.
(This tab is called Merchants because the master sheet's Company column already means the card or
bank account a row came from.)

1. **Needs a merchant** lists descriptions without one, grouped by how they start, most common first.
   Check the suggested name, change it if needed, then pick **Save merchant** in the Action column.
   For checks, transfers and the like, pick **Not a merchant** so they stop showing up here.
   **Fill in all suggestions** picks an Action for every row at once; change or blank out any you
   disagree with. Nothing is saved until you click **Save choices**.
2. You can shorten *Description contains* first, for example `AMAZON` instead of `AMAZON MKTPL`,
   so one entry covers more rows. Upper and lower case don't matter.
3. Saving a name that already exists adds the pattern to it, so `AMAZON | Amazon.com` both become
   Amazon. You can also edit **Your merchants** directly; separate several patterns with `|`.
4. **Your merchants** and **Not a merchant** save as soon as you change them. Undo takes back the last change. A spending rule's
   *Set Merchant to* wins over this list.
"""


def show_merchants_tab(raw: pd.DataFrame, rules_path: Path) -> None:
    st.subheader("Merchants")
    st.caption("Which business each transaction is with. Saved with your rules on your computer, not on GitHub.")
    message = st.session_state.get("merchants_message")
    if message:
        cols = st.columns([5, 1])
        cols[0].success(message)
        undo = st.session_state.get("merchants_undo")
        if undo and cols[1].button("Undo", key="merchants_undo_button"):
            _save(rules_path, f"Undid: {undo['what']}", undo["merchants"], undo["not_merchants"], undoable=False)

    with st.expander("How it works", expanded=False):
        st.markdown(HOW)

    if raw.empty:
        st.info("Upload a statement first.")
        return

    merchants = [clean_merchant(m) for m in load_merchants(rules_path)]
    not_merchants = load_not_merchants(rules_path)
    master = build_master(raw, load_rules(rules_path), merchants=merchants)
    version = st.session_state.get("merchants_version", 0)

    # --- Needs a merchant -------------------------------------------------
    groups = needs_merchant(master, not_merchants)
    covered = (master["Merchant"].fillna("") != "").sum()
    st.markdown(f"##### Needs a merchant ({len(groups)} groups)")
    st.caption(f"{covered} of {len(master)} transactions have a merchant.")
    if groups.empty:
        st.success("Every transaction has a merchant or is marked as not a merchant.")
    else:
        table = groups.head(MAX_GROUPS).copy()
        table["Merchant"] = table["Suggested"].where(~table["Not a merchant?"], "")
        table["Hint"] = table["Not a merchant?"].map(lambda x: "Check or transfer?" if x else "")
        prefill = st.session_state.get("merchants_prefill", "")
        if prefill == "all":
            table["Action"] = table["Not a merchant?"].map(lambda x: "Not a merchant" if x else "Save merchant")
        else:
            table["Action"] = ""
        b1, b2, _ = st.columns([1, 1, 3])
        if b1.button("Fill in all suggestions", help="Sets every row's Action to its suggestion. Nothing is saved until you click Save."):
            st.session_state["merchants_prefill"] = "all"
            _bump("merchants_version")
            st.rerun()
        if b2.button("Clear choices"):
            st.session_state["merchants_prefill"] = ""
            _bump("merchants_version")
            st.rerun()
        edited = st.data_editor(
            table[["Action", "Merchant", "Pattern", "Example", "Count", "Total", "Hint"]],
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(table), 460),
            disabled=["Example", "Count", "Total", "Hint"],
            column_config={
                "Action": st.column_config.SelectboxColumn(
                    "Action", options=ACTIONS, help="Pick one per row, then click Save choices below", width="medium"
                ),
                "Merchant": st.column_config.TextColumn("Merchant name", help="Suggested; change it if it's wrong"),
                "Pattern": st.column_config.TextColumn(
                    "Description contains", help="Shorten it to cover more rows, like AMAZON"
                ),
                "Example": st.column_config.TextColumn("Example description", width="large"),
                "Count": st.column_config.NumberColumn("Rows"),
                "Total": st.column_config.NumberColumn("Total", format="accounting"),
            },
            key=f"needs_merchant_{version}",
        )
        if len(groups) > MAX_GROUPS:
            st.caption(f"Showing the {MAX_GROUPS} most common. The rest appear as you go.")
        acted = edited[edited["Action"].fillna("") != ""]
        clicked = st.button(
            f"Save {len(acted)} choice(s)" if len(acted) else "Save choices",
            type="primary",
            disabled=not len(acted),
            key=f"save_needs_{version}",
        )
        if len(acted) and not clicked:
            st.caption("Not saved yet. Click Save when you're done picking.")
        if len(acted) and clicked:
            new_merchants, new_not = list(merchants), list(not_merchants)
            saved, skipped, unnamed = [], [], []
            for _, row in acted.iterrows():
                pattern = str(row["Pattern"] or "").strip()
                if not pattern:
                    continue
                if row["Action"] == "Not a merchant":
                    new_not.append(pattern)
                    skipped.append(pattern)
                else:
                    name = str(row["Merchant"] or "").strip()
                    if not name:
                        unnamed.append(pattern)
                        continue
                    new_merchants = add_mapping(new_merchants, name, pattern)
                    saved.append(f"{pattern} → {name}")
            if unnamed and not (saved or skipped):
                st.warning("Type a merchant name for " + ", ".join(unnamed) + " first.")
            elif saved or skipped:
                parts = []
                if saved:
                    parts.append("Saved " + ", ".join(saved))
                if skipped:
                    parts.append("Marked as not a merchant: " + ", ".join(skipped))
                if unnamed:
                    parts.append("Left out (no merchant name): " + ", ".join(unnamed))
                st.session_state["merchants_prefill"] = ""
                _save(rules_path, ". ".join(parts) + ".", new_merchants, new_not)

    # --- Your merchants ---------------------------------------------------
    st.markdown(f"##### Your merchants ({len(merchants)})")
    counts = {}
    if merchants:
        names = merchant_names(_as_rows(master), merchants)
        counts = names[names != ""].value_counts().to_dict()
    mine = pd.DataFrame(
        [{"Merchant": m["name"], "Pattern": m["pattern"], "Rows": counts.get(m["name"], 0)} for m in merchants],
        columns=["Merchant", "Pattern", "Rows"],
    )
    edited_mine = st.data_editor(
        mine,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        disabled=["Rows"],
        column_config={
            "Merchant": st.column_config.TextColumn("Merchant name", required=True),
            "Pattern": st.column_config.TextColumn(
                "Description contains", help="Separate several with |, like AMAZON | AMZN", required=True
            ),
            "Rows": st.column_config.NumberColumn("Rows", help="Transactions this merchant names"),
        },
        key=f"my_merchants_{version}",
    )
    new_list = [
        clean_merchant({"name": r["Merchant"], "pattern": r["Pattern"]})
        for _, r in edited_mine.iterrows()
        if isinstance(r["Merchant"], str) and r["Merchant"].strip() and isinstance(r["Pattern"], str) and r["Pattern"].strip()
    ]
    if new_list != [m for m in merchants if m["name"] and m["pattern"]]:
        _save(rules_path, "Merchants saved.", new_list, None)

    # --- Not a merchant ---------------------------------------------------
    with st.expander(f"Not a merchant ({len(not_merchants)})"):
        st.caption("Descriptions containing any of these never need a merchant, like checks and transfers. "
                   "Delete a row to bring them back to Needs a merchant.")
        nm = pd.DataFrame({"Description contains": not_merchants})
        edited_nm = st.data_editor(nm, hide_index=True, width="stretch", num_rows="dynamic",
                                   key=f"not_merchants_{version}")
        new_nm = [str(p).strip() for p in edited_nm["Description contains"] if isinstance(p, str) and p.strip()]
        if sorted(new_nm, key=str.lower) != sorted(not_merchants, key=str.lower):
            _save(rules_path, "Not-a-merchant list saved.", None, new_nm)
