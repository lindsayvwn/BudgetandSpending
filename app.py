"""Budget and Spending Tracker.

Run with:  streamlit run app.py
"""

import altair as alt
import pandas as pd
import streamlit as st

from tracker.categories import PRESET_CATEGORIES
from tracker.importers import IMPORTERS
from tracker.master import DEFAULT_MASTER_PATH, add_to_master, build_master, load_raw, save_edits
from tracker.spending import match_credits_to_sales, spending_by_year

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
    st.caption(f"Master file: `{DEFAULT_MASTER_PATH}`")

raw = load_raw()
if raw.empty:
    st.info("Upload a statement CSV in the sidebar to get started.")
    st.stop()

# --- Spending by year ------------------------------------------------------
st.subheader("Spending by calendar year")
yearly = spending_by_year(raw)
yearly["label"] = yearly["spent"].map(lambda v: f"${v:,.2f}")
yearly["year"] = yearly["year"].astype(str)

base = alt.Chart(yearly).encode(
    x=alt.X("year:N", title=None, axis=alt.Axis(labelAngle=0)),
    y=alt.Y("spent:Q", title="Spent ($)", axis=alt.Axis(format="$,.0f", grid=True, gridOpacity=0.4)),
)
bars = base.mark_bar(color=BAR_COLOR, cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=48).encode(
    tooltip=[alt.Tooltip("year:N", title="Year"), alt.Tooltip("label:N", title="Spent")]
)
labels = base.mark_text(dy=-8, color="gray").encode(text="label:N")
st.altair_chart((bars + labels).properties(height=360), width="stretch")

with st.expander("Table view"):
    st.dataframe(
        yearly[["year", "spent"]].rename(columns={"year": "Year", "spent": "Spent ($)"}),
        hide_index=True,
    )

# --- Master spending sheet ------------------------------------------------
st.subheader("Master spending sheet")
st.caption("Change a Category or add Notes, then click Save changes.")
master = build_master(raw)
category_choices = sorted(set(PRESET_CATEGORIES) | set(master["Category"].dropna()) - {""})
edited = st.data_editor(
    master,
    hide_index=True,
    width="stretch",
    height=420,
    disabled=["Date", "Date Character", "Company", "Spent", "Remuneration", "Merchant"],
    column_config={
        "Date": st.column_config.DateColumn(format="M/D/YYYY"),
        "Spent": st.column_config.NumberColumn(format="accounting"),
        "Category": st.column_config.SelectboxColumn(options=category_choices),
        "Notes": st.column_config.TextColumn(width="large"),
    },
    key="master_editor",
)
if st.button("Save changes"):
    save_edits(edited)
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
