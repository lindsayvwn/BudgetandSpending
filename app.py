"""Budget and Spending Tracker.

Run with:  streamlit run app.py
"""

import altair as alt
import pandas as pd
import streamlit as st

from tracker.categories import PRESET_CATEGORIES
from tracker.importers import IMPORTERS
from tracker.master import (
    DEFAULT_MASTER_PATH,
    DEFAULT_RAW_PATH,
    add_to_master,
    build_master,
    load_raw,
    save_edits,
)
from tracker.detect import refresh_subscriptions
from tracker.rules import default_rules_path, load_categories, load_rules
from tracker.rules_tab import show_rules_tab
from tracker.sheets import SHEET_TABS, filter_master, merge_edits, rows_for_tab
from tracker.spending import match_credits_to_sales, spending_by_month, spending_by_year

RULES_PATH = default_rules_path(DEFAULT_RAW_PATH)

BAR_COLOR = "#257de0"

st.set_page_config(page_title="Spending Tracker", layout="wide")
st.title("Spending Tracker")

# --- Upload ----------------------------------------------------------------
with st.sidebar:
    st.header("Add a statement")
    card = st.selectbox("Company", list(IMPORTERS))
    uploaded = st.file_uploader("Statement CSV", type=["csv"])
    if uploaded is not None and st.button("Add to master file", type="primary"):
        try:
            rows = IMPORTERS[card](uploaded)
        except Exception as exc:  # show the problem instead of crashing the app
            st.error(f"Couldn't read that file: {exc}")
        else:
            added, skipped = add_to_master(rows)
            msg = f"Added {added} transaction(s)."
            if skipped:
                msg += f" Skipped {skipped} already in the master file."
            st.success(msg)
            found = refresh_subscriptions()
            if found:
                st.info(f"Found {len(found)} possible subscription(s). Check them on the Spending Rules tab.")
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
spending_tab, rules_tab = st.tabs(["Spending", "Spending Rules"])

with rules_tab:
    show_rules_tab(raw, rules, RULES_PATH)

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
        "Search or filter, then change a Category or add Notes and click Save changes. "
        "Save before you change the filters, or unsaved edits are lost. "
        "A Category you pick here beats any spending rule. Click a column heading to sort."
    )
    master = build_master(raw, rules, with_rule=True)
    rule_names = {r["id"]: r["name"] or r["pattern"] for r in rules}
    master["Rule"] = master["Rule"].map(lambda rid: rule_names.get(rid, ""))
    category_choices = sorted(
        (set(PRESET_CATEGORIES) | set(load_categories(RULES_PATH)) | set(master["Category"].dropna())
         | {r["category"] for r in rules}) - {""},
        key=str.lower,
    )
    # Search and filters, shared by every tab.
    with st.container(border=True):
        top = st.columns([3, 2, 2])
        search = top[0].text_input("Search", placeholder="Words or amounts, like verizon or 19.99")
        companies = top[1].multiselect("Company", sorted(master["Company"].dropna().unique()))
        category_filter = top[2].multiselect(
            "Category", sorted(set(master["Category"].fillna("").replace("", "(blank)")), key=str.lower)
        )
        bottom = st.columns([3, 2, 2])
        first_day, last_day = pd.to_datetime(master["Date"]).min().date(), pd.to_datetime(master["Date"]).max().date()
        dates = bottom[0].date_input(
            "Dates", value=(first_day, last_day), min_value=first_day, max_value=last_day, format="MM/DD/YYYY"
        )
        min_amount = bottom[1].number_input("Amount from", min_value=0.0, value=None, step=1.0, format="%.2f")
        max_amount = bottom[2].number_input("Amount to", min_value=0.0, value=None, step=1.0, format="%.2f")
    start, end = (tuple(dates) + (None, None))[:2] if isinstance(dates, (tuple, list)) else (dates, None)
    shown = filter_master(master, search, companies, category_filter, start, end, min_amount, max_amount)
    filter_key = hash((search, tuple(companies), tuple(category_filter), str(start), str(end), min_amount, max_amount))

    tab_rows = {tab: rows_for_tab(shown, tab) for tab in SHEET_TABS}
    tabs = st.tabs([f"{tab} ({len(tab_rows[tab])})" for tab in SHEET_TABS])
    edited_tabs = []
    for tab, container in zip(SHEET_TABS, tabs):
        rows = tab_rows[tab]
        with container:
            out, inc = rows["Outgoing"].sum(), rows["Incoming"].sum()
            st.caption(f"{len(rows)} of {len(master)} rows · Outgoing ${out:,.2f} · Incoming ${inc:,.2f}")
            edited_tabs.append(
                st.data_editor(
                    rows,
                    hide_index=True,
                    width="stretch",
                    height=420,
                    column_order=[c for c in master.columns if c != "Date Character"],
                    disabled=[c for c in master.columns if c not in ("Category", "Notes")],
                    column_config={
                        "Date": st.column_config.DateColumn(format="M/D/YYYY"),
                        "Outgoing": st.column_config.NumberColumn(format="accounting"),
                        "Incoming": st.column_config.NumberColumn(format="accounting"),
                        "Balance": st.column_config.NumberColumn(format="accounting"),
                        "Category": st.column_config.SelectboxColumn(options=category_choices),
                        "Notes": st.column_config.TextColumn(width="medium"),
                        "Rule": st.column_config.TextColumn(help="The spending rule that set this Category"),
                    },
                    key=f"master_editor_{tab}_{filter_key}",
                )
            )
    if st.button("Save changes"):
        save_edits(merge_edits(master, edited_tabs))
        st.success("Saved.")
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
