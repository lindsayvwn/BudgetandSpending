"""The Merchants tab of the app."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from .master import build_master, master_rows, rebuild_master
from .checks import merchant_overlaps, merge_names, similar_names
from .merchants import (
    MERCHANTS_TAB,
    add_mapping,
    apply_merchant_edits,
    clean_merchant,
    filter_merchant_table,
    merchant_clashes,
    merchant_names,
    merchant_table,
    merchants_in_category,
    needs_merchant,
)
from .categories import standard_categories
from .rules import (
    load_categories,
    load_hidden_categories,
    load_merchants,
    load_not_merchants,
    load_rules,
    match_rules,
    save_merchants,
    save_rules,
)

ACTIONS = ["", "Save merchant", "Not a merchant"]
MAX_GROUPS = 150


def _bump(name: str) -> None:
    st.session_state[name] = st.session_state.get(name, 0) + 1


def _save(rules_path: Path, message: str, merchants=None, not_merchants=None, undoable: bool = True,
          rules=None) -> None:
    if undoable:
        st.session_state["merchants_undo"] = {
            "what": message,
            "merchants": load_merchants(rules_path),
            "not_merchants": load_not_merchants(rules_path),
            "rules": load_rules(rules_path),
        }
    else:
        st.session_state.pop("merchants_undo", None)
    if rules is not None:
        save_rules(rules, rules_path)
    save_merchants(rules_path, merchants, not_merchants)
    rebuild_master(rules_path=rules_path)
    st.session_state["merchants_message"] = message
    _bump("merchants_version")
    st.rerun()


def filter_groups(groups: pd.DataFrame, text: str) -> pd.DataFrame:
    """Needs-a-merchant groups whose description text, example or suggested name contain `text`."""
    text = " ".join(text.split()).casefold()
    if not text or groups.empty:
        return groups
    haystack = (groups["Pattern"].astype(str) + " " + groups["Example"].astype(str) + " "
                + groups["Suggested"].astype(str)).map(lambda t: " ".join(t.split()).casefold())
    return groups[haystack.str.contains(text, regex=False)]


def counts_by_key(raw_rows: pd.DataFrame, merchants: list[dict], rules: list[dict]) -> dict[str, int]:
    """Rows named by each rule ("r:<id>") and by each Merchants-tab name."""
    counts: dict[str, int] = {}
    if not len(raw_rows):
        return counts
    names = merchant_names(raw_rows, merchants)
    matched = match_rules(raw_rows, rules)
    from_rule = {r["id"]: r.get("merchant") for r in rules}
    for rid, name in zip(matched, names):
        key = f"r:{rid}" if rid and from_rule.get(rid) else name
        if key:
            counts[key] = counts.get(key, 0) + 1
    return counts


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
4. **Your merchants** lists names from this tab and from spending rules' *Set Merchant to*, A to Z,
   with a filter box. Renaming a rule's merchant here changes the rule too.
5. **Default Category** (optional) fills the Category of every transaction with that merchant, like
   EXXON → Gas. You can still change any transaction on the master sheet, and a spending rule's
   Category wins over it. On a row set by a rule, it's that rule's Category.
6. Merchant names are kept in capitals, so "Exxon" is saved as EXXON. A name that looks like a
   misspelling of another (EXON next to EXXON) gets a warning and a **Merge** button.
7. **Your merchants** and **Not a merchant** save as soon as you change them. Undo takes back the last change. A spending rule's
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
            _save(rules_path, f"Undid: {undo['what']}", undo["merchants"], undo["not_merchants"], undoable=False,
                  rules=undo.get("rules"))

    with st.expander("How it works", expanded=False):
        st.markdown(HOW)

    if raw.empty:
        st.info("Upload a statement first.")
        return

    merchants = [clean_merchant(m) for m in load_merchants(rules_path)]
    category_choices = sorted(
        (set(standard_categories(load_hidden_categories(rules_path))) | set(load_categories(rules_path)) | {r["category"] for r in load_rules(rules_path)}
         | {m["category"] for m in merchants} | set(raw["category"].fillna("").astype(str))) - {""},
        key=str.lower,
    )
    category_column = st.column_config.SelectboxColumn(
        "Default Category",
        options=category_choices,
        help="Optional. Fills the Category of this merchant's transactions automatically. You can still change "
        "any transaction on the master sheet, and a spending rule's Category wins over this.",
    )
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
        needs_search = st.text_input(
            "Filter descriptions", placeholder="Search description or suggested name", key="needs_merchant_filter"
        )
        shown_groups = filter_groups(groups, needs_search)
        if needs_search.strip():
            st.caption(f"Showing {len(shown_groups)} of {len(groups)} groups. Clear the filter to see them all.")
        table = shown_groups.head(MAX_GROUPS).copy()
        table["Merchant"] = table["Suggested"].where(~table["Not a merchant?"], "")
        existing = {m["name"] for m in merchants}
        table["Hint"] = [
            "Check or transfer?" if odd else (f"Adds to {name}" if name in existing else "")
            for odd, name in zip(table["Not a merchant?"], table["Merchant"])
        ]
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
            table.assign(Category="")[["Action", "Merchant", "Category", "Pattern", "Example", "Count", "Total", "Hint"]],
            hide_index=True,
            width="stretch",
            height=min(38 + 35 * len(table), 460),
            disabled=["Example", "Count", "Total", "Hint"],
            column_config={
                "Action": st.column_config.SelectboxColumn(
                    "Action", options=ACTIONS, help="Pick one per row, then click Save choices below", width="medium"
                ),
                "Merchant": st.column_config.TextColumn("Merchant name", help="Suggested; change it if it's wrong"),
                "Category": category_column,
                "Pattern": st.column_config.TextColumn(
                    "Description contains", help="Shorten it to cover more rows, like AMAZON"
                ),
                "Example": st.column_config.TextColumn("Example description", width="large"),
                "Count": st.column_config.NumberColumn("Rows"),
                "Total": st.column_config.NumberColumn("Total", format="accounting"),
            },
            key=f"needs_merchant_{version}_{needs_search}",
        )
        if len(shown_groups) > MAX_GROUPS:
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
                    category = "" if pd.isna(row.get("Category")) else str(row.get("Category") or "")
                    new_merchants = add_mapping(new_merchants, name, pattern, category)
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
    rules = load_rules(rules_path)
    every = merchant_table(merchants, rules)
    st.markdown(f"##### Your merchants ({len({r['name'].casefold() for r in every})})")
    st.caption(
        "Merchant names from this tab and from spending rules' *Set Merchant to*, A to Z. "
        "Change a name in either place and it changes here too. Rows set by a rule: rename the merchant here, "
        "or delete the row to clear the rule's merchant (the rule stays). Change a rule's text on the Spending Rules tab."
    )
    raw_rows = master_rows(raw)
    clashes = merchant_clashes(raw_rows, rules, merchants)
    if len(clashes):
        st.warning(
            "These rules set a different merchant than this tab would. The rule wins on the master sheet. "
            "Rename one so they agree."
        )
        st.dataframe(clashes, hide_index=True, width="stretch")
    counts = counts_by_key(raw_rows, merchants, rules)
    rule_merchant = {f"r:{r['id']}": r["merchant"] for r in rules}
    name_rows: dict[str, int] = {}
    for key, n in counts.items():
        name = rule_merchant.get(key, key)
        name_rows[name] = name_rows.get(name, 0) + n
    for odd, meant in similar_names([r["name"] for r in every], name_rows):
        cols = st.columns([5, 2])
        cols[0].warning(f"**{odd}** looks like a misspelling of **{meant}**.")
        if cols[1].button(f"Merge {odd} into {meant}", key=f"merge_{odd}_{meant}"):
            new_m, new_r = merge_names(merchants, rules, odd, meant)
            _save(rules_path, f"Merged {odd} into {meant}.", new_m, None, rules=new_r)
    overlaps = merchant_overlaps(raw_rows, merchants)
    if len(overlaps):
        with st.expander(f"Merchant entries that overlap ({len(overlaps)})", expanded=True):
            st.caption(
                "These entries both match the same transactions, so only the first one is used. "
                "Make one pattern more specific, or merge them into one merchant."
            )
            st.dataframe(overlaps, hide_index=True, width="stretch", column_config={
                "Used": st.column_config.TextColumn("Merchant used"),
                "Also matches": st.column_config.TextColumn("Ignored for these rows"),
                "Example": st.column_config.TextColumn("Example description", width="large"),
            })
    search = st.text_input("Filter merchants", placeholder="Search name, text or rule", key="merchants_filter")
    shown = filter_merchant_table(every, search)
    if len(shown) != len(every):
        st.caption(f"Showing {len(shown)} of {len(every)}. Clear the filter to see them all.")
    mine = pd.DataFrame(
        [
            {
                "key": r["key"],
                "Merchant": r["name"],
                "Pattern": r["pattern"],
                "Category": r["category"],
                "Set by": r["set_by"],
                "Rows": counts.get(r["key"], 0) if r["set_by"] != MERCHANTS_TAB else counts.get(r["name"], 0),
            }
            for r in shown
        ],
        columns=["key", "Merchant", "Category", "Pattern", "Set by", "Rows"],
    )
    edited_mine = st.data_editor(
        mine,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        column_order=["Merchant", "Category", "Pattern", "Set by", "Rows"],
        disabled=["Set by", "Rows"],
        column_config={
            "Merchant": st.column_config.TextColumn("Merchant name", required=True),
            "Category": category_column,
            "Pattern": st.column_config.TextColumn(
                "Description contains", help="Separate several with |, like AMAZON | AMZN", required=True
            ),
            "Set by": st.column_config.TextColumn(help="This tab, or the spending rule that sets this merchant"),
            "Rows": st.column_config.NumberColumn("Rows", help="Transactions this row names"),
        },
        key=f"my_merchants_{version}_{search}",
    )
    edited_rows = [
        {
            "key": "" if pd.isna(r["key"]) else str(r["key"]),
            "name": "" if pd.isna(r["Merchant"]) else str(r["Merchant"]),
            "pattern": "" if pd.isna(r["Pattern"]) else str(r["Pattern"]),
            "category": "" if pd.isna(r["Category"]) else str(r["Category"]),
        }
        for _, r in edited_mine.iterrows()
    ]
    new_list, new_rules, ignored = apply_merchant_edits(merchants, rules, shown, edited_rows)
    if ignored:
        st.warning("A rule's text can only be changed on the Spending Rules tab: " + ", ".join(ignored) + ".")
    if new_list != [m for m in merchants if m["name"] and m["pattern"]] or new_rules != rules:
        _save(rules_path, "Merchants saved.", new_list, None, rules=new_rules if new_rules != rules else None)

    # --- Merchants by category (read only) ---------------------------------
    st.markdown("##### Merchants by category")
    st.caption(
        "Pick a category to see which merchants' transactions are in it on the master sheet, after rules, "
        "default categories and your own changes. Read only: change merchants above, or a transaction's "
        "Category on the master sheet."
    )
    used = sorted({c for c in master["Category"].fillna("") if c} | {m["category"] for m in merchants if m["category"]},
                  key=str.lower)
    if used:
        pick = st.selectbox("Category", used, key="merchants_by_category")
        by_cat = merchants_in_category(master, merchants, pick)
        if by_cat.empty:
            st.caption("No merchants in this category yet.")
        else:
            st.caption(f"{len(by_cat)} merchant(s) in {pick}.")
            st.dataframe(
                by_cat,
                hide_index=True,
                width="stretch",
                column_config={
                    "Outgoing": st.column_config.NumberColumn(format="accounting"),
                    "Incoming": st.column_config.NumberColumn(format="accounting"),
                    "Default Category": st.column_config.CheckboxColumn(
                        help="Ticked when this is the merchant's Default Category"
                    ),
                },
            )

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
