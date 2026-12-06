"""The master sheet table: Excel-style filters and sorting in each column header.

Built on AG Grid (streamlit-aggrid). Each column has a filter box under its
heading, and the menu in each heading has more filter options (contains,
equals, greater than and so on). The Date filter matches text, so 2025 finds
every 2025 transaction and 2025-03 every one from March 2025. Category and Notes can be
edited in the table.
"""

from __future__ import annotations

import pandas as pd
from st_aggrid import AgGrid, GridOptionsBuilder, JsCode

# Show dates as M/D/YYYY while keeping them sortable as YYYY-MM-DD text.
_DATE_FORMAT = JsCode(
    """function(p) {
        if (!p.value) return '';
        const [y, m, d] = String(p.value).slice(0, 10).split('-');
        return Number(m) + '/' + Number(d) + '/' + y;
    }"""
)
# What the Date filter searches: the date as stored (2025-03-14) and as shown (3/14/2025).
_DATE_SEARCH_TEXT = JsCode(
    """function(p) {
        const v = p.data && p.data.Date ? String(p.data.Date).slice(0, 10) : '';
        if (!v) return '';
        const [y, m, d] = v.split('-');
        return v + ' ' + Number(m) + '/' + Number(d) + '/' + y;
    }"""
)
_MONEY_FORMAT = JsCode(
    """function(p) {
        if (p.value === null || p.value === undefined || p.value === '') return '';
        return Number(p.value).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }"""
)

MONEY_COLUMNS = ["Outgoing", "Incoming", "Balance"]
EDITABLE = ["Category", "Notes"]


def _for_grid(rows: pd.DataFrame) -> pd.DataFrame:
    table = rows.copy()
    table.insert(0, "id", table.index.astype(str))
    table["Date"] = pd.to_datetime(table["Date"]).dt.strftime("%Y-%m-%d")
    for col in table.columns:
        if col not in MONEY_COLUMNS and col != "id":
            table[col] = table[col].fillna("").astype(str)
    return table.reset_index(drop=True)


def show_grid(rows: pd.DataFrame, category_choices: list[str], key: str, height: int = 460) -> pd.DataFrame:
    """Draw the table and return the rows currently shown (after filters), with edits, indexed by id."""
    table = _for_grid(rows)
    builder = GridOptionsBuilder.from_dataframe(table)
    builder.configure_default_column(
        filter=True, floatingFilter=True, sortable=True, resizable=True, editable=False, minWidth=90
    )
    builder.configure_column("id", hide=True)
    builder.configure_column("Date Character", hide=True)
    builder.configure_column(
        "Date",
        # A text "contains" filter: 2025 for the whole year, 2025-03 for a month, 3/14/2025 for a day.
        filter="agTextColumnFilter",
        filterParams={"defaultOption": "contains", "filterOptions": ["contains", "notContains", "equals", "startsWith"]},
        filterValueGetter=_DATE_SEARCH_TEXT,
        valueFormatter=_DATE_FORMAT,
        width=150,
        sort="desc",
    )
    for col in MONEY_COLUMNS:
        if col in table.columns:
            builder.configure_column(
                col, type=["numericColumn"], filter="agNumberColumnFilter", valueFormatter=_MONEY_FORMAT, width=115
            )
    builder.configure_column("Description", minWidth=240, flex=2)
    builder.configure_column(
        "Category",
        editable=True,
        cellEditor="agSelectCellEditor",
        cellEditorParams={"values": [""] + list(category_choices)},
        cellStyle={"backgroundColor": "rgba(37, 125, 224, 0.06)"},
    )
    builder.configure_column(
        "Notes", editable=True, minWidth=160, cellStyle={"backgroundColor": "rgba(37, 125, 224, 0.06)"}
    )
    if "Rule" in table.columns:
        builder.configure_column("Rule", headerTooltip="The spending rule that set this Category")
    builder.configure_grid_options(
        singleClickEdit=True,
        stopEditingWhenCellsLoseFocus=True,
        enableCellTextSelection=True,
        tooltipShowDelay=300,
    )
    response = AgGrid(
        table,
        gridOptions=builder.build(),
        height=height,
        data_return_mode="FILTERED_AND_SORTED",
        allow_unsafe_jscode=True,
        show_toolbar=False,
        show_search=False,
        show_download_button=False,
        key=key,
    )
    data = response.data
    if data is None or len(data) == 0:
        return rows.iloc[0:0]
    data = pd.DataFrame(data).set_index("id")
    data.index.name = "id"
    return data
