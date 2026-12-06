"""Budget and Spending Tracker.

Run with:  streamlit run app.py
"""

import sys

import altair as alt
import pandas as pd
import streamlit as st

from tracker.categories import standard_categories
from tracker.companies import DETECT, LAYOUTS, add_company, companies_path, load_companies, read_statement
from tracker.master import (
    DEFAULT_MASTER_PATH,
    DEFAULT_RAW_PATH,
    add_to_master,
    build_master,
    load_raw,
    save_edits,
)
from tracker.detect import refresh_subscriptions
from tracker.merchants_tab import show_merchants_tab
from tracker.rules import default_rules_path, load_categories, load_hidden_categories, load_merchants, load_rules
from tracker.rules_tab import show_rules_tab
try:
    from tracker.grid import show_grid
except ImportError:  # streamlit-aggrid isn't installed yet
    st.error(
        "The master sheet needs one new package. Close the app, then in PowerShell, from the app folder, run:\n\n"
        f"`& '{sys.executable}' -m pip install -r requirements.txt`\n\nand start the app again."
    )
    st.stop()
from tracker.sheets import SHEET_TABS, merge_edits, rows_for_tab
from tracker.spending import match_credits_to_sales, spending_by_month, spending_by_year

RULES_PATH = default_rules_path(DEFAULT_RAW_PATH)
COMPANIES_PATH = companies_path(DEFAULT_RAW_PATH)

BAR_COLOR = "#257de0"

st.set_page_config(page_title="Spending Tracker", layout="wide")
st.title("Spending Tracker")

# --- Upload ----------------------------------------------------------------
with st.sidebar:
    st.header("Add a statement")
    companies = load_companies(COMPANIES_PATH)
    add_new = "➕ Add new…"
    if "pick_company" in st.session_state:  # a company saved on the last run
        st.session_state["company_choice"] = st.session_state.pop("pick_company")
    choice = st.selectbox("Company", [c["name"] for c in companies] + [add_new], key="company_choice")
    if choice == add_new:
        new_name = st.text_input("New company name", placeholder="Chase Freedom")
        layout = st.selectbox(
            "Its file looks like",
            [DETECT] + list(LAYOUTS),
            help="Which columns the CSV has. Leave it on detect and the app works it out from the "
            "file's header. The new company is saved when you add its first file.",
        )
    else:
        new_name = ""
        layout = next(c["layout"] for c in companies if c["name"] == choice)
    uploaded = st.file_uploader("Statement CSV", type=["csv"])
    ready = uploaded is not None and (choice != add_new or new_name.strip())
    if choice == add_new and uploaded is not None and not new_name.strip():
        st.caption("Type the new company's name first.")
    if ready and st.button("Add to master file", type="primary"):
        company = new_name.strip() if choice == add_new else choice
        try:
            rows, layout = read_statement(uploaded, company, layout)
        except Exception as exc:  # show the problem instead of crashing the app
            st.error(f"Couldn't read that file: {exc}")
        else:
            if choice == add_new:
                add_company(COMPANIES_PATH, company, layout)
            added, skipped = add_to_master(rows)
            msg = f"Added {added} transaction(s)."
            if choice == add_new:
                msg = f"Saved {company} as a company. " + msg
            if skipped:
                msg += f" Skipped {skipped} already in the master file."
            found = refresh_subscriptions()
            if found:
                msg += f" Found {len(found)} possible subscription(s). Check them on the Spending Rules tab."
            st.session_state["upload_msg"] = msg
            if choice == add_new:
                st.session_state["pick_company"] = company
            st.rerun()
    if "upload_msg" in st.session_state:
        st.success(st.session_state.pop("upload_msg"))
    st.caption(f"Master file: `{DEFAULT_MASTER_PATH}`")
    st.caption(f"Rules file: `{RULES_PATH}`")

# Once each time the app is opened: look for subscriptions, then apply the saved rules.
if "rules_applied" not in st.session_state:
    found = refresh_subscriptions()
    if found:
        st.toast(f"Found {len(found)} possible subscription(s). Check them on the Spending Rules tab.")
    st.session_state["rules_applied"] = True

raw = load_raw()
rules = load_rules(RULES_PATH)
spending_tab, rules_tab, merchants_tab = st.tabs(["Spending", "Spending Rules", "Merchants"])

with rules_tab:
    show_rules_tab(raw, rules, RULES_PATH)

with merchants_tab:
    show_merchants_tab(raw, RULES_PATH)

with spending_tab:
    if raw.empty:
        st.info("Upload a statement CSV in the sidebar to get started.")
        st.stop()

    # --- Spending over time ----------------------------------------------------
    chart_slot = st.container()
    period = st.radio("Group by", ["Year", "Month"], horizontal=True, label_visibility="collapsed")

    if period == "Year":
        totals = spending_by_year(raw)
        totals["period"] = totals["year"].astype(str)
        title = "Spending by calendar year"
    else:
        totals = spending_by_month(raw)
        totals["period"] = totals["date_character"]
        title = "Spending by month"
    totals["label"] = totals["spent"].map(lambda v: f"${v:,.2f}")

    base = alt.Chart(totals).encode(
        x=alt.X("period:N", title=None, sort=None, axis=alt.Axis(labelAngle=0 if period == "Year" else -45)),
        y=alt.Y("spent:Q", title="Spent ($)", axis=alt.Axis(format="$,.0f", grid=True, gridOpacity=0.4)),
    )
    bar_width = {"size": 48} if period == "Year" else {}
    bars = base.mark_bar(color=BAR_COLOR, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, **bar_width).encode(
        tooltip=[alt.Tooltip("period:N", title=period), alt.Tooltip("label:N", title="Spent")]
    )
    chart = bars
    if len(totals) <= 12:  # value labels only while they fit; hover shows them otherwise
        chart = bars + base.mark_text(dy=-8, color="gray").encode(text="label:N")

    with chart_slot:
        st.subheader(title)
        st.altair_chart(chart.properties(height=360), width="stretch")

    with st.expander("Table view"):
        st.dataframe(
            totals[["period", "spent"]].rename(columns={"period": period, "spent": "Spent ($)"}),
            hide_index=True,
        )

    # --- Master sheet ---------------------------------------------------------
    st.subheader("Master sheet")
    st.caption(
        "Filter like in Excel: type in the box under any column heading, or click the menu in the heading "
        "for more options (contains, greater than, between dates). Click a heading to sort. "
        "Click a Category or Notes cell to change it; it saves by itself as soon as you leave the cell. "
        "A Category you pick here beats any spending rule."
    )
    master = build_master(raw, rules, with_rule=True, merchants=load_merchants(RULES_PATH))
    rule_names = {r["id"]: r["name"] or r["pattern"] for r in rules}
    master["Rule"] = master["Rule"].map(lambda rid: rule_names.get(rid, ""))
    category_choices = sorted(
        (set(standard_categories(load_hidden_categories(RULES_PATH))) | set(load_categories(RULES_PATH)) | set(master["Category"].dropna())
         | {r["category"] for r in rules}) - {""},
        key=str.lower,
    )
    tab_rows = {tab: rows_for_tab(master, tab) for tab in SHEET_TABS}
    tabs = st.tabs([f"{tab} ({len(tab_rows[tab])})" for tab in SHEET_TABS])
    edited_tabs = []
    for tab, container in zip(SHEET_TABS, tabs):
        with container:
            shown = show_grid(tab_rows[tab], category_choices, key=f"master_grid_{tab}")
            out = pd.to_numeric(shown["Outgoing"], errors="coerce").sum()
            inc = pd.to_numeric(shown["Incoming"], errors="coerce").sum()
            st.caption(f"Showing {len(shown)} of {len(tab_rows[tab])} rows · Outgoing ${out:,.2f} · Incoming ${inc:,.2f}")
            edited_tabs.append(shown)
    # Save edits as soon as a cell changes, so nothing is lost if you forget.
    merged = merge_edits(master, edited_tabs)
    cols = ["Category", "Notes"]
    changed = (merged[cols].fillna("").astype(str) != master[cols].fillna("").astype(str)).any(axis=1)
    if changed.any():
        save_edits(merged[changed])
        st.toast(f"Saved {int(changed.sum())} change(s).")
        st.rerun()

    # --- How each row was counted ---------------------------------------------
    with st.expander("How each transaction was counted"):
        st.caption(
            "A Payment or Return that exactly matches an earlier Sale cancels it. "
            "Payments with no matching Sale are treated as bill payments and ignored."
        )
        detail = match_credits_to_sales(raw)
        st.dataframe(
            detail[["transaction_date", "description", "type", "amount", "status", "source"]],
            hide_index=True,
            width="stretch",
        )
