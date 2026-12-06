"""The Insights page: where the money goes, and paychecks over time."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from .master import DATA_DIR
from .insights import (
    ALL_TIME,
    by_category,
    by_merchant,
    cash_flow,
    in_year,
    is_rent,
    is_school,
    ignored_rows,
    load_ignored,
    save_ignored,
    load_rent_share,
    save_rent_share,
    left_out_payments,
    load_not_spending,
    not_spending_rows,
    save_not_spending,
    settings_path,
    over_time,
    paycheck_rows,
    paycheck_summary,
    spending_rows,
    spending_summary,
    years_in,
)

SPENT = "#257de0"  # blue: spending
PAID = "#f47230"  # orange: paychecks
FADED = "#b6d5f8"  # light blue: years not picked
GRID = alt.Axis(format="$,.0f", grid=True, gridOpacity=0.35, title=None)

_CSS = """
<style>
.ins-hero {padding: 4px 2px 0 2px;}
.ins-hero .k {font-size: 0.95rem; opacity: 0.7; margin: 0;}
.ins-hero .v {font-size: 3rem; font-weight: 700; line-height: 1.1; margin: 2px 0 4px 0;}
.ins-hero .s {font-size: 0.95rem; opacity: 0.75; margin: 0;}
.ins-card {border: 1px solid rgba(128,128,128,0.25); border-radius: 10px; padding: 12px 14px; height: 100%;}
.ins-card .k {font-size: 0.8rem; opacity: 0.7; margin: 0; text-transform: uppercase; letter-spacing: .03em;}
.ins-card .v {font-size: 1.45rem; font-weight: 650; margin: 2px 0;}
.ins-card .s {font-size: 0.85rem; opacity: 0.75; margin: 0;}
</style>
"""


_CTX: dict = {}  # path and ignored ids, set by show_insights for the Ignore checkboxes


def _ignore_table(rows: pd.DataFrame, key: str, height: int | None = None, by_date: bool = True) -> None:
    """Rows with an Ignore checkbox; ticking or unticking saves at once."""
    path, ignored = _CTX["path"], set(_CTX["ignored"])
    show = rows.sort_values("date", ascending=False) if by_date else rows
    # A fresh table after every save, so a tick never lands on the wrong row when rows come and go.
    key = f"{key}_{len(ignored)}_{abs(hash(frozenset(ignored))) % 10**8}"
    table = pd.DataFrame({
        "Ignore": show.index.isin(ignored),
        "Date": show["Date"].values,
        "Company": show["Company"].values,
        "Description": show["Description"].values,
        "Category": show["Category"].fillna("").values,
        "Amount": show["spent"].values,
    }, index=show.index)
    edited = st.data_editor(
        table, hide_index=True, width="stretch", key=key, height=height,
        disabled=["Date", "Company", "Description", "Category", "Amount"],
        column_config={
            "Ignore": st.column_config.CheckboxColumn(help="Tick to leave this transaction out of spending."),
            "Amount": st.column_config.NumberColumn(format="dollar"),
        },
    )
    ticked = set(edited.index[edited["Ignore"]])
    new = (ignored - set(table.index)) | ticked
    if new != ignored:
        save_ignored(path, new)
        st.session_state["ins_ignore_open"] = key.startswith("ins_ignore_")  # keep the list open to tick more
        st.toast("Saved. Spending figures updated.")
        st.rerun()


def _usd(v: float | None, cents: bool = False) -> str:
    if v is None:
        return "–"
    sign = "-" if v < 0 else ""
    return f"{sign}${abs(v):,.2f}" if cents else f"{sign}${abs(v):,.0f}"


def _pct(v: float | None, signed: bool = False) -> str:
    if v is None:
        return "–"
    return f"{v:+.0%}" if signed else f"{v:.0%}"


def _esc(text) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("$", "&#36;")


def _card(col, title: str, value: str, sub: str = "") -> None:
    col.markdown(
        f'<div class="ins-card"><p class="k">{_esc(title)}</p><p class="v">{_esc(value)}</p>'
        f'<p class="s">{_esc(sub) or "&nbsp;"}</p></div>',
        unsafe_allow_html=True,
    )


def _cards(items: list[tuple[str, str, str]], per_row: int = 4) -> None:
    for start in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, item in zip(cols, items[start:start + per_row]):
            _card(col, *item)
        st.write("")


def _hero(title: str, value: str, sub: str) -> None:
    st.markdown(
        f'<div class="ins-hero"><p class="k">{_esc(title)}</p><p class="v">{_esc(value)}</p>'
        f'<p class="s">{_esc(sub)}</p></div>',
        unsafe_allow_html=True,
    )


def _period_name(year: int | None) -> str:
    return "all time" if year is None else str(year)


# --- Spending ---------------------------------------------------------------

def _spending_cards(s: dict, year: int | None) -> None:
    with st.container(border=True):
        bits = [f"{_usd(s['monthly_average'])} a month on average over {s['months']} month(s)"]
        if s["vs_last_year"] is not None:
            word = "more" if s["vs_last_year"] > 0 else "less"
            bits.append(f"{abs(s['vs_last_year']):.0%} {word} than {year - 1}")
        _hero(f"Total spent · {_period_name(year)}", _usd(s["spent"], cents=True), " · ".join(bits))
        st.write("")
        top, big, merch, busy = s["top_category"], s["biggest_purchase"], s["top_merchant"], s["busiest_month"]
        rate = s["savings_rate"]
        _cards([
            ("Paychecks in", _usd(s["income"]), "take-home pay" if s["income"] else "no paychecks found"),
            ("Left over", _usd(s["net"]) if s["income"] else "–",
             "paychecks minus spending" if s["income"] else "needs paycheck data"),
            ("Savings rate", _pct(rate) if rate is not None else "–",
             "of take-home pay kept" if rate is not None else "needs paycheck data"),
            ("Transactions", f"{s['transactions']:,}",
             f"avg {_usd(s['spent'] / s['transactions'], cents=True)} each" if s["transactions"] else ""),
            ("Largest category", top["name"] if top else "–",
             f"{_usd(top['spent'])} · {_pct(top['share'])} of spending" if top else ""),
            ("Top merchant", merch["name"] if merch else "–",
             f"{_usd(merch['spent'])} over {merch['transactions']} purchase(s)" if merch else ""),
            ("Biggest purchase", _usd(big["spent"], cents=True) if big else "–",
             f"{big['what']} · {big['date']:%b %d, %Y}" if big else ""),
            ("Priciest month", f"{busy['month']:%B %Y}" if busy else "–", _usd(busy["spent"]) if busy else ""),
        ])


def _over_time_chart(spend_all: pd.DataFrame, year: int | None) -> None:
    head, pick = st.columns([3, 2], vertical_alignment="bottom")
    period = pick.segmented_control("View", ["Year", "Month"], default="Month",
                                    key="ins_period", label_visibility="collapsed") or "Year"
    if period == "Year":
        data = over_time(spend_all, "spent", "Year")
        title = "Spending by calendar year"
    else:
        data = over_time(in_year(spend_all, year), "spent", "Month", year)
        title = "Spending by month" + (f" · {year}" if year else "")
    head.subheader(title)
    if data.empty:
        st.caption("Nothing to show yet.")
        return
    data["shown"] = data["value"].map(lambda v: _usd(v, cents=True))
    data["picked"] = (data["year"] == year) if (period == "Year" and year) else True
    base = alt.Chart(data).encode(
        x=alt.X("label:N", sort=None, title=None,
                axis=alt.Axis(labelAngle=0 if period == "Year" or len(data) <= 12 else -45)),
        y=alt.Y("value:Q", axis=GRID),
    )
    size = {"size": 48} if period == "Year" else {}
    bars = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, **size).encode(
        color=alt.condition("datum.picked", alt.value(SPENT), alt.value(FADED)),
        tooltip=[alt.Tooltip("label:N", title=period), alt.Tooltip("shown:N", title="Spent")],
    )
    layers = bars
    nonzero = data[data["value"] != 0]
    if len(nonzero):
        avg = nonzero["value"].mean()
        rule = alt.Chart(pd.DataFrame({"avg": [avg], "t": [f"Average {_usd(avg)}"]})).encode(y="avg:Q")
        layers = layers + rule.mark_rule(strokeDash=[4, 4], color="gray", opacity=0.7) + rule.mark_text(
            align="right", dx=-2, dy=-6, color="gray", x={"expr": "width"}).encode(text="t:N")
    if len(data) <= 12:
        layers = layers + base.mark_text(dy=-8, color="gray", fontSize=11).encode(text="shown:N")
    st.altair_chart(layers.properties(height=340), width="stretch")


def _category_section(spend: pd.DataFrame, year: int | None) -> None:
    cats = by_category(spend)
    left, right = st.columns([3, 2])
    picked = None
    with left:
        st.subheader("Where the money went")
        st.caption("Click a category to see what's in it.")
        if cats.empty:
            st.caption("Nothing to show yet.")
        else:
            data = cats.copy()
            data["shown"] = data["spent"].map(lambda v: _usd(v, cents=True))
            data["pct"] = data["share"].map(_pct)
            data["text"] = data["shown"] + "  (" + data["pct"] + ")"
            click = alt.selection_point(name="cat", fields=["category"], on="click", toggle=False)
            base = alt.Chart(data).encode(
                y=alt.Y("category:N", sort=None, title=None, axis=alt.Axis(labelLimit=180)),
                x=alt.X("spent:Q", axis=GRID, scale=alt.Scale(domainMax=float(data["spent"].max()) * 1.25)),
            )
            bars = base.mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, height={"band": 0.75}).encode(
                color=alt.value(SPENT),
                opacity=alt.condition(click, alt.value(1.0), alt.value(0.35)),
                tooltip=[alt.Tooltip("category:N", title="Category"), alt.Tooltip("shown:N", title="Spent"),
                         alt.Tooltip("pct:N", title="Share"), alt.Tooltip("transactions:Q", title="Transactions")],
            ).add_params(click)
            labels = base.mark_text(align="left", dx=4, color="gray", fontSize=11).encode(text="text:N")
            event = st.altair_chart(
                (bars + labels).properties(height=max(160, 26 * len(data))),
                width="stretch", on_select="rerun", key=f"ins_cats_{year}",
            )
            chosen = (event or {}).get("selection", {}).get("cat") or []
            if chosen:
                picked = chosen[0].get("category")
    with right:
        st.subheader("Top merchants")
        merch = by_merchant(spend if picked is None else spend[spend["category"] == picked])
        if picked:
            st.caption(f"In {picked}")
        else:
            st.caption("Where you spend the most.")
        if merch.empty:
            st.caption("Nothing to show yet.")
        else:
            merch["shown"] = merch["spent"].map(lambda v: _usd(v, cents=True))
            base = alt.Chart(merch).encode(
                y=alt.Y("merchant:N", sort=None, title=None, axis=alt.Axis(labelLimit=160)),
                x=alt.X("spent:Q", axis=GRID, scale=alt.Scale(domainMax=float(merch["spent"].max()) * 1.3)),
            )
            chart = base.mark_bar(color=SPENT, cornerRadiusTopRight=4, cornerRadiusBottomRight=4,
                                  height={"band": 0.75}).encode(
                tooltip=[alt.Tooltip("merchant:N", title="Merchant"), alt.Tooltip("shown:N", title="Spent"),
                         alt.Tooltip("transactions:Q", title="Purchases")]
            ) + base.mark_text(align="left", dx=4, color="gray", fontSize=11).encode(text="shown:N")
            st.altair_chart(chart.properties(height=max(160, 26 * len(merch))), width="stretch")

    if picked:
        _category_detail(spend, picked, year)

    with st.expander("Category table (like a pivot table)"):
        table = cats.rename(columns={"category": "Category", "spent": "Spent", "share": "Share of spending",
                                     "transactions": "Transactions", "average": "Average purchase"})
        st.dataframe(
            table, hide_index=True, width="stretch",
            column_config={
                "Spent": st.column_config.NumberColumn(format="dollar"),
                "Average purchase": st.column_config.NumberColumn(format="dollar"),
                "Share of spending": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
            },
        )
        st.caption(f"Grand total: {_usd(float(cats['spent'].sum()) if len(cats) else 0, cents=True)}")


def _category_detail(spend: pd.DataFrame, category: str, year: int | None) -> None:
    rows = spend[spend["category"] == category]
    with st.container(border=True):
        st.markdown(f"#### {category}")
        monthly = over_time(rows, "spent", "Month", year)
        avg = monthly["value"].mean() if len(monthly) else 0
        _cards([
            ("Spent", _usd(float(rows["spent"].sum()), cents=True), _period_name(year)),
            ("Per month", _usd(avg), "on average"),
            ("Purchases", f"{len(rows):,}", ""),
            ("Average purchase", _usd(float(rows["spent"].mean()), cents=True) if len(rows) else "–", ""),
        ])
        if len(monthly):
            monthly["shown"] = monthly["value"].map(lambda v: _usd(v, cents=True))
            chart = alt.Chart(monthly).mark_bar(color=SPENT, cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
                x=alt.X("label:N", sort=None, title=None, axis=alt.Axis(labelAngle=-45 if len(monthly) > 12 else 0)),
                y=alt.Y("value:Q", axis=GRID),
                tooltip=[alt.Tooltip("label:N", title="Month"), alt.Tooltip("shown:N", title="Spent")],
            )
            st.altair_chart(chart.properties(height=220), width="stretch")
        st.caption("Tick Ignore to leave a transaction out of spending.")
        _ignore_table(rows, key=f"ins_cat_ignore_{category}_{year}", height=260)


def _cash_flow_chart(spend: pd.DataFrame, pay: pd.DataFrame, year: int | None) -> None:
    flow = cash_flow(spend, pay, year)
    if flow.empty or not (flow["kind"] == "Paychecks").any() or flow.loc[flow["kind"] == "Paychecks", "value"].sum() == 0:
        return
    st.subheader("Paychecks vs spending by month")
    flow["shown"] = flow["value"].map(lambda v: _usd(v, cents=True))
    order = ["Paychecks", "Spent"]
    chart = alt.Chart(flow).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("label:N", sort=None, title=None, axis=alt.Axis(labelAngle=-45 if flow["label"].nunique() > 12 else 0)),
        xOffset=alt.XOffset("kind:N", sort=order),
        y=alt.Y("value:Q", axis=GRID),
        color=alt.Color("kind:N", sort=order, scale=alt.Scale(domain=order, range=[PAID, SPENT]),
                        legend=alt.Legend(title=None, orient="top")),
        tooltip=[alt.Tooltip("label:N", title="Month"), alt.Tooltip("kind:N", title=" "),
                 alt.Tooltip("shown:N", title="Amount")],
    )
    st.altair_chart(chart.properties(height=300), width="stretch")
    wide = flow.pivot(index="label", columns="kind", values="value").reindex(flow["label"].unique())
    wide["Left over"] = wide.get("Paychecks", 0) - wide.get("Spent", 0)
    good = int((wide["Left over"] > 0).sum())
    st.caption(f"You kept money in {good} of {len(wide)} month(s).")


def _spending_view(spend_all: pd.DataFrame, pay_all: pd.DataFrame, year: int | None) -> None:
    spend = in_year(spend_all, year)
    if spend.empty:
        st.info(f"No spending found for {_period_name(year)}.")
        return
    _spending_cards(spending_summary(spend_all, pay_all, year), year)
    _over_time_chart(spend_all, year)
    _category_section(spend, year)
    _cash_flow_chart(spend, in_year(pay_all, year), year)


# --- Paychecks --------------------------------------------------------------

def _paycheck_view(pay_all: pd.DataFrame, spend_all: pd.DataFrame, year: int | None) -> None:
    pay = in_year(pay_all, year)
    if pay_all.empty:
        st.info(
            "No paychecks found yet. Paychecks are the rows on the Income sheet: a bank row with "
            "Classification PAYCHECK, or any row whose Category is Paycheck. Set a deposit's Category to "
            "Paycheck on the Data page (or make a rule for it) and it shows up here."
        )
        return
    if pay.empty:
        st.info(f"No paychecks in {year}.")
        return
    p = paycheck_summary(pay_all, year)
    with st.container(border=True):
        sub = f"{p['count']} paycheck(s) · {_usd(p['average'], cents=True)} on average"
        if p["average_vs_last_year"] is not None:
            sub += f" · average {_pct(p['average_vs_last_year'], signed=True)} vs {year - 1}"
        _hero(f"Take-home pay · {_period_name(year)}", _usd(p["total"], cents=True), sub)
        st.write("")
        latest, high = p["latest"], p["highest"]
        change = ""
        if latest and latest["previous"]:
            diff = latest["amount"] - latest["previous"]
            change = "same as the one before" if abs(diff) < 0.005 else (
                f"{'+' if diff > 0 else '-'}{_usd(abs(diff), cents=True)} vs the one before")
        spent = float(in_year(spend_all, year)["spent"].sum())
        _cards([
            ("Latest paycheck", _usd(latest["amount"], cents=True), f"{latest['date']:%b %d, %Y} · {change}".strip(" ·")),
            ("Highest paycheck", _usd(high["amount"], cents=True), f"{high['date']:%b %d, %Y}"),
            ("Average paycheck", _usd(p["average"], cents=True), f"over {p['count']} paycheck(s)"),
            ("Spent vs pay", _pct(spent / p["total"]) if p["total"] else "–", f"{_usd(spent)} of spending"),
        ])

    head, pick = st.columns([3, 2], vertical_alignment="bottom")
    view = pick.segmented_control("Show", ["Each paycheck", "Month", "Year"], default="Each paycheck",
                                  key="pay_view", label_visibility="collapsed") or "Each paycheck"
    if view == "Each paycheck":
        head.subheader("Each paycheck")
        data = pay[["date", "amount", "Description"]].copy()
        data["shown"] = data["amount"].map(lambda v: _usd(v, cents=True))
        base = alt.Chart(data).encode(
            x=alt.X("date:T", title=None, axis=alt.Axis(format="%b %Y")),
            y=alt.Y("amount:Q", axis=GRID, scale=alt.Scale(zero=False, padding=20)),
        )
        line = base.mark_line(color=PAID, strokeWidth=2)
        dots = base.mark_circle(color=PAID, size=80, opacity=1).encode(
            tooltip=[alt.Tooltip("date:T", title="Date", format="%b %d, %Y"),
                     alt.Tooltip("shown:N", title="Paycheck"), alt.Tooltip("Description:N")]
        )
        avg = alt.Chart(pd.DataFrame({"avg": [p["average"]], "t": [f"Average {_usd(p['average'], cents=True)}"]}))
        layers = line + dots + avg.mark_rule(strokeDash=[4, 4], color="gray", opacity=0.7).encode(y="avg:Q") + \
            avg.mark_text(align="right", x={"expr": "width"}, dx=-2, dy=-6, color="gray").encode(y="avg:Q", text="t:N")
        st.altair_chart(layers.properties(height=320).interactive(bind_y=False), width="stretch")
        st.caption("Hover a dot for details. Scroll on the chart to zoom in on a stretch of time.")
    else:
        source = pay_all if view == "Year" else pay
        data = over_time(source, "amount", view, None if view == "Year" else year)
        title = "Take-home pay by year" if view == "Year" else "Take-home pay by month" + (f" · {year}" if year else "")
        head.subheader(title)
        data["shown"] = data["value"].map(lambda v: _usd(v, cents=True))
        data["picked"] = (data["year"] == year) if (view == "Year" and year) else True
        base = alt.Chart(data).encode(
            x=alt.X("label:N", sort=None, title=None, axis=alt.Axis(labelAngle=0 if len(data) <= 12 else -45)),
            y=alt.Y("value:Q", axis=GRID),
        )
        size = {"size": 48} if view == "Year" else {}
        bars = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, **size).encode(
            color=alt.condition("datum.picked", alt.value(PAID), alt.value("#fbd0b9")),
            tooltip=[alt.Tooltip("label:N", title=view), alt.Tooltip("shown:N", title="Take-home pay")],
        )
        chart = bars + base.mark_text(dy=-8, color="gray", fontSize=11).encode(text="shown:N") if len(data) <= 12 else bars
        st.altair_chart(chart.properties(height=320), width="stretch")

    _cash_flow_chart(in_year(spend_all, year), pay, year)

    with st.expander("All paychecks"):
        table = pay.sort_values("date", ascending=False)[["Date", "Company", "Description", "amount", "Notes"]]
        st.dataframe(table.rename(columns={"amount": "Amount"}), hide_index=True, width="stretch",
                     column_config={"Amount": st.column_config.NumberColumn(format="dollar")})


# --- Page -------------------------------------------------------------------

def _left_out_note(master: pd.DataFrame, year: int | None, no_rent: bool, not_spending: list[str],
                   no_school: bool = False, ignored=(), rent_share: float = 1.0) -> None:
    """Say what isn't counted, so the totals can be checked against the Data page."""
    bits = ["Only money going out is counted; refunds and other money coming in don't lower spending."]
    mine = in_year(ignored_rows(master, ignored), year)
    if len(mine):
        bits.append(f"Ignored by you: {len(mine)} transaction(s) ({_usd(float(mine['spent'].sum()), cents=True)}).")
    skipped = in_year(not_spending_rows(master, not_spending), year)
    if len(skipped):
        per = skipped.groupby("item")["spent"].agg(["sum", "size"])
        listed = ", ".join(f"{name} ({_usd(float(r['sum']))}, {int(r['size'])} row(s))" for name, r in per.iterrows())
        bits.append(f"Not counted as spending: {listed}.")
    paid = in_year(left_out_payments(master), year)
    if len(paid):
        bits.append(f"{len(paid)} credit card payment(s) ({_usd(float(paid['spent'].sum()))}) are left out "
                    "so purchases aren't counted twice.")
    if no_rent:
        rent = in_year(spending_rows(master), year)
        rent = rent[is_rent(rent)]
        bits.append(f"Rent left out: {_usd(float(rent['spent'].sum()))}." if len(rent) else "No rent found to leave out.")
    elif rent_share != 1.0:
        rent = in_year(spending_rows(master, not_spending=not_spending, ignored=ignored), year)
        rent = rent[is_rent(rent)]
        if len(rent):
            full = float(rent["spent"].sum())
            bits.append(f"Rent counted at your {rent_share:.0%} share: {_usd(full * rent_share)} of {_usd(full)}.")
    if no_school:
        school = in_year(spending_rows(master, not_spending=not_spending), year)
        school = school[is_school(school)]
        bits.append(f"Carnegie Mellon left out: {_usd(float(school['spent'].sum()), cents=True)} "
                    f"({len(school)} purchase(s))." if len(school) else "No Carnegie Mellon purchases found to leave out.")
    st.caption(" ".join(bits))


def _not_spending_editor(master: pd.DataFrame, items: list[str], path) -> None:
    with st.expander(f"Not counted as spending ({len(items)})"):
        st.caption(
            "Money going out that isn't spending, like moving money into an investment account "
            "(FID BKG SVC LLC is Fidelity). A row is left out of every spending figure when its Description "
            "contains one of these, or its Merchant or Category is one. Pick a merchant or category, or type "
            "any text from a Description and press Enter. Paychecks aren't affected."
        )
        merchants = master["Merchant"].fillna("").astype(str).str.strip()
        categories = master["Category"].fillna("").astype(str).str.strip()
        options = list(dict.fromkeys(items + sorted(set(merchants[merchants != ""]) | set(categories[categories != ""]))))
        picked = st.multiselect("Not counted as spending", options, default=items, accept_new_options=True,
                                key="ins_not_spending", label_visibility="collapsed",
                                placeholder="Add a merchant, category or Description text")
        if [p.strip() for p in picked] != items:
            save_not_spending(path, picked)
            st.toast("Saved. Spending figures updated.")
            st.rerun()
        skipped = not_spending_rows(master, items)
        if len(skipped):
            show = skipped.sort_values("date", ascending=False)[["Date", "Company", "Description", "item", "spent"]]
            st.dataframe(show.rename(columns={"item": "Left out by", "spent": "Amount"}), hide_index=True,
                         width="stretch", height=min(300, 38 + 35 * len(show)),
                         column_config={"Amount": st.column_config.NumberColumn(format="dollar")})


def _rent_split_editor(share: float, path) -> None:
    with st.expander(f"Rent split (you pay {share:.0%})"):
        st.caption("You split rent, so only your share of each Rent row counts as spending. "
                   "Turning on Exclude rent leaves rent out completely instead.")
        pct = st.number_input("Your share of rent (%)", min_value=0, max_value=100, step=5,
                              value=int(round(share * 100)), key="ins_rent_share")
        if abs(pct / 100 - share) > 1e-9:
            save_rent_share(path, pct / 100)
            st.toast("Saved. Spending figures updated.")
            st.rerun()


def _ignore_editor(master: pd.DataFrame, year: int | None, candidates: pd.DataFrame, ignored: list[str]) -> None:
    with st.expander(f"Ignore transactions ({len(ignored)} ignored)",
                     expanded=st.session_state.pop("ins_ignore_open", False)):
        st.caption(
            "Tick Ignore on any transaction to leave it out of every spending figure; untick it to count it "
            "again. Biggest first. You can also tick Ignore in a category's list (click a category in "
            "Where the money went)."
        )
        search = st.text_input("Search", key="ins_ignore_search", placeholder="Search Description, Company or Category",
                               label_visibility="collapsed")
        mine = in_year(ignored_rows(master, ignored), year)
        rows = pd.concat([mine, in_year(candidates, year)])
        rows = rows[~rows.index.duplicated()]
        if search.strip():
            text = (rows["Description"].fillna("") + " " + rows["Company"].fillna("") + " "
                    + rows["Category"].fillna("")).str.casefold()
            rows = rows[text.str.contains(search.strip().casefold(), regex=False)]
        rows = rows.assign(_ig=rows.index.isin(set(ignored))).sort_values(["_ig", "spent"], ascending=False)
        rows = rows.head(300)
        if rows.empty:
            st.caption("No transactions match.")
            return
        _ignore_table(rows, key=f"ins_ignore_{year}_{search}", height=320, by_date=False)


def show_insights(master: pd.DataFrame) -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
    pay_all = paycheck_rows(master)
    years = years_in(spending_rows(master), pay_all)
    path = settings_path(DATA_DIR)
    not_spending = load_not_spending(path)
    ignored = load_ignored(path)
    _CTX.update(path=path, ignored=ignored)

    view_col, range_col, year_col, rent_col, school_col = st.columns([1.8, 1.8, 1.1, 1.3, 1.9],
                                                                     vertical_alignment="center")
    view = view_col.segmented_control("Insights", ["Spending", "Paychecks"], default="Spending",
                                      key="ins_view", label_visibility="collapsed") or "Spending"
    scope = range_col.segmented_control("Time", [ALL_TIME, "By Year"], default="By Year",
                                        key="ins_scope", label_visibility="collapsed") or ALL_TIME
    year = None
    if scope == "By Year" and years:
        this_year = pd.Timestamp.today().year  # open on this year, or the latest year with data
        year = year_col.selectbox("Year", years, index=years.index(this_year) if this_year in years else 0,
                                  key="ins_year", label_visibility="collapsed")
    no_rent = rent_col.toggle("Exclude rent", key="ins_no_rent",
                              help="Leave out every row whose Category is Rent, so you see what you control. "
                                   "When off, rent counts at your share (set under Rent split).")
    no_school = school_col.toggle("Exclude Carnegie Mellon", key="ins_no_school",
                                  help="Leave out Carnegie Mellon purchases (school, reimbursed later).")
    rent_share = load_rent_share(path)
    spend_all = spending_rows(master, exclude_rent=no_rent, not_spending=not_spending, exclude_school=no_school,
                              ignored=ignored, rent_share=rent_share)
    _left_out_note(master, year, no_rent, not_spending, no_school, ignored, rent_share)
    _rent_split_editor(rent_share, path)
    _not_spending_editor(master, not_spending, path)
    _ignore_editor(master, year, spend_all, ignored)

    if view == "Paychecks":
        _paycheck_view(pay_all, spend_all, year)
    else:
        _spending_view(spend_all, pay_all, year)
