"""Merchant parts of the Rules & merchants page: the Needs a merchant inbox, look-alike
names, Merchants by category and the Not a merchant list.

Merchants are spending rules (Set Merchant to), so everything here saves rules
through the `save` function the page passes in:
save(rules, message, not_merchants=None).
"""

from __future__ import annotations

from typing import Callable

import pandas as pd
import streamlit as st

from .checks import merge_names, similar_names
from .categories import merge_categories
from .merchants import add_merchant_rule, merchant_names_in, merchants_in_category, needs_merchant, plain_merchant_names

ACTIONS = ["", "Save merchant", "Not a merchant"]
MAX_GROUPS = 150

Save = Callable[..., None]


def _bump(name: str) -> None:
    st.session_state[name] = st.session_state.get(name, 0) + 1


def filter_groups(groups: pd.DataFrame, text: str) -> pd.DataFrame:
    """Needs-a-merchant groups whose description text, example or suggested name contain `text`."""
    text = " ".join(text.split()).casefold()
    if not text or groups.empty:
        return groups
    haystack = (groups["Pattern"].astype(str) + " " + groups["Example"].astype(str) + " "
                + groups["Suggested"].astype(str)).map(lambda t: " ".join(t.split()).casefold())
    return groups[haystack.str.contains(text, regex=False)]


def apply_inbox_choices(acted: pd.DataFrame, rules: list[dict], not_merchants: list[str]):
    """Turn the picked inbox rows into rules and not-a-merchant texts.

    Returns (rules, not_merchants, message, names missing). "Save merchant" adds the text to the
    merchant's rule (or a new one); "Not a merchant" adds it to the not-a-merchant list.
    """
    new_rules, new_not = list(rules), list(not_merchants)
    saved, skipped, unnamed = [], [], []
    for _, row in acted.iterrows():
        pattern = "" if pd.isna(row["Pattern"]) else str(row["Pattern"] or "").strip()
        if not pattern:
            continue
        if row["Action"] == "Not a merchant":
            new_not.append(pattern)
            skipped.append(pattern)
            continue
        name = "" if pd.isna(row["Merchant"]) else str(row["Merchant"] or "").strip()
        if not name:
            unnamed.append(pattern)
            continue
        category = "" if pd.isna(row.get("Category")) else str(row.get("Category") or "")
        new_rules = add_merchant_rule(new_rules, name, pattern, category)
        saved.append(f"{pattern} → {name.upper()}")
    parts = []
    if saved:
        parts.append("Saved " + ", ".join(saved))
    if skipped:
        parts.append("Marked as not a merchant: " + ", ".join(skipped))
    if unnamed and parts:
        parts.append("Left out (no merchant name): " + ", ".join(unnamed))
    return new_rules, new_not, (". ".join(parts) + ".") if parts else "", unnamed


@st.fragment
def show_needs_merchant(master: pd.DataFrame, rules: list[dict], not_merchants: list[str], categories: list[str],
                        save: Save) -> None:
    """Descriptions without a merchant. Runs on its own, so picking rows doesn't redraw the whole page."""
    groups = needs_merchant(master, not_merchants)
    covered = int((master["Merchant"].fillna("") != "").sum())
    st.markdown(f"##### Needs a merchant ({len(groups)} groups)")
    st.caption(f"{covered} of {len(master)} transactions have a merchant. Saving one adds it to the table below.")
    if groups.empty:
        st.success("Every transaction has a merchant or is marked as not a merchant.")
        return
    version = st.session_state.get("merchants_version", 0)
    search = st.text_input("Filter descriptions", placeholder="Search description or suggested name",
                           key="needs_merchant_filter")
    shown = filter_groups(groups, search)
    if search.strip():
        st.caption(f"Showing {len(shown)} of {len(groups)} groups. Clear the filter to see them all.")
    table = shown.head(MAX_GROUPS).copy()
    table["Merchant"] = table["Suggested"].where(~table["Not a merchant?"], "")
    existing, plain = set(merchant_names_in(rules)), plain_merchant_names(rules)

    def hint(odd: bool, name: str) -> str:
        name = str(name or "").upper()
        if odd:
            return "Check or transfer?"
        if name in plain:
            return f"Adds to {name}"
        if name in existing:  # its rows have a company, amount or date limit these don't fit
            return f"New row for {name} (its row is limited)"
        return ""

    table["Hint"] = [hint(odd, name) for odd, name in zip(table["Not a merchant?"], table["Merchant"])]
    if st.session_state.get("merchants_prefill") == "all":
        table["Action"] = table["Not a merchant?"].map(lambda x: "Not a merchant" if x else "Save merchant")
    else:
        table["Action"] = ""
    b1, b2, _ = st.columns([1, 1, 3])
    if b1.button("Fill in all suggestions",
                 help="Sets every row's Action to its suggestion. Nothing is saved until you click Save."):
        st.session_state["merchants_prefill"] = "all"
        _bump("merchants_version")
        st.rerun(scope="fragment")
    if b2.button("Clear choices"):
        st.session_state["merchants_prefill"] = ""
        _bump("merchants_version")
        st.rerun(scope="fragment")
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
            "Category": st.column_config.SelectboxColumn(
                "Set Category to", options=categories,
                help="Optional. Fills the Category of this merchant's transactions. You can still change any "
                "transaction on the master sheet.",
            ),
            "Pattern": st.column_config.TextColumn("Description contains",
                                                   help="Shorten it to cover more rows, like AMAZON"),
            "Example": st.column_config.TextColumn("Example description", width="large"),
            "Count": st.column_config.NumberColumn("Rows"),
            "Total": st.column_config.NumberColumn("Total", format="accounting"),
        },
        key=f"needs_merchant_{version}_{search}",
    )
    if len(shown) > MAX_GROUPS:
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
        new_rules, new_not, message, unnamed = apply_inbox_choices(acted, rules, not_merchants)
        if not message:
            st.warning("Type a merchant name for " + ", ".join(unnamed) + " first.")
            return
        st.session_state["merchants_prefill"] = ""
        _bump("merchants_version")
        save(new_rules, message, not_merchants=new_not if new_not != not_merchants else None)


def show_lookalikes(master: pd.DataFrame, rules: list[dict], save: Save, ignored: dict | None = None) -> None:
    """A warning for each merchant name that looks like a misspelling of another, with Merge and
    Keep separate (for two businesses that only look alike, remembered in your rules file)."""
    ignored = ignored or {"names": [], "rows": []}
    counts = master["Merchant"].fillna("").astype(str).str.upper()
    counts = counts[counts != ""].value_counts().to_dict()
    for odd, meant in similar_names(merchant_names_in(rules), counts):
        if sorted([odd, meant]) in ignored["names"]:
            continue
        cols = st.columns([5, 2, 2])
        cols[0].warning(f"**{odd}** looks like a misspelling of **{meant}**.")
        if cols[1].button(f"Merge {odd} into {meant}", key=f"merge_{odd}_{meant}"):
            save(merge_names(rules, odd, meant), f"Merged {odd} into {meant}.")
        if cols[2].button("Keep separate", key=f"keep_{odd}_{meant}",
                          help="They're different businesses. Don't warn about these two again."):
            save(rules, f"Keeping {odd} and {meant} separate. You won't be warned about them again.",
                 ignored={**ignored, "names": ignored["names"] + [sorted([odd, meant])]})


def show_merchants_by_category(master: pd.DataFrame, rules: list[dict]) -> None:
    st.markdown("##### Merchants by category")
    st.caption(
        "Pick a category to see which merchants' transactions are in it on the master sheet, after rules and "
        "your own changes. Read only."
    )
    used = merge_categories(master["Category"].fillna(""), [r["category"] for r in rules if r["merchant"]])
    if not used:
        return
    named = master[(master["Merchant"].fillna("") != "") & (master["Category"].fillna("") != "")]["Category"].value_counts()
    first = used.index(named.index[0]) if len(named) and named.index[0] in used else 0
    pick = st.selectbox("Category", used, index=first, key="merchants_by_category")
    by_cat = merchants_in_category(master, rules, pick)
    if by_cat.empty:
        st.caption("No merchants in this category yet.")
        return
    st.caption(f"{len(by_cat)} merchant(s) in {pick}.")
    st.dataframe(
        by_cat,
        hide_index=True,
        width="stretch",
        column_config={
            "Outgoing": st.column_config.NumberColumn(format="accounting"),
            "Incoming": st.column_config.NumberColumn(format="accounting"),
            "Set by rule": st.column_config.CheckboxColumn(help="Ticked when the merchant's rule sets this Category"),
        },
    )


def show_not_merchants(rules: list[dict], not_merchants: list[str], save: Save) -> None:
    with st.expander("Not a merchant"):  # no count in the label, so it stays open after a change
        st.caption("Descriptions containing any of these never need a merchant, like checks and transfers. "
                   "Delete a row to bring them back to Needs a merchant.")
        version = st.session_state.get("merchants_version", 0)
        edited = st.data_editor(pd.DataFrame({"Description contains": not_merchants}), hide_index=True,
                                width="stretch", num_rows="dynamic", key=f"not_merchants_{version}")
        new = [str(p).strip() for p in edited["Description contains"] if isinstance(p, str) and p.strip()]
        if sorted(new, key=str.lower) != sorted(not_merchants, key=str.lower):
            _bump("merchants_version")
            save(rules, "Not-a-merchant list saved.", not_merchants=new)
