"""The Rules & merchants page of the app: one table for spending rules and merchants."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from .categories import PRESET_CATEGORIES, category_users, rename_category, visible_categories
from .detect import describe, update_rules_from_data
from .master import build_master, master_rows, rebuild_master, rename_override, set_override
from .checks import duplicate_groups, merge_effect, merge_rules, rule_overlaps
from .merchant_inbox import show_lookalikes, show_merchants_by_category, show_needs_merchant, show_not_merchants
from .rules import (
    MATCH_TYPES,
    STATUSES,
    clean_rule,
    current_price,
    join_patterns,
    load_categories,
    load_hidden_categories,
    load_ignored,
    load_not_merchants,
    match_rules,
    load_rejected,
    load_rules,
    new_id,
    save_hidden_categories,
    save_ignored,
    save_not_merchants,
    save_rules,
)

ANY_COMPANY = "Any"


def _as_date(value):
    return None if not value else date.fromisoformat(value)


BASIC_COLUMNS = ["Name", "Merchant", "Pattern", "Category", "Limits", "Matches"]
# Shown with More options: every condition and the subscription details.
MORE_COLUMNS = ["Name", "Merchant", "Category", "Match", "Pattern", "Classification", "Company", "Min amount",
                "Max amount", "Matches", "Confirmed", "Status", "Start", "End", "Current price", "Every", "Auto-track",
                "Notes"]
SORTS = ["Merchant A–Z", "Priority"]
TABLE_COLUMNS = ["id", "Limits", "Confirmed", "Name", "Match", "Pattern", "Classification", "Company", "Min amount", "Max amount",
                 "Category", "Merchant", "Status", "Start", "End", "Current price", "Every", "Matches", "Auto-track", "Notes"]


def _money(v: float) -> str:
    return f"${v:,.2f}"


def limits(rule: dict) -> str:
    """The conditions besides the Description text, in a few words: "$14.99–$24.99 · Bank Account"."""
    parts = []
    low, high = rule.get("min_amount"), rule.get("max_amount")
    if low is not None and high is not None:
        parts.append(_money(low) if low == high else f"{_money(low)}–{_money(high)}")
    elif low is not None:
        parts.append(f"{_money(low)} or more")
    elif high is not None:
        parts.append(f"up to {_money(high)}")
    if rule.get("match") and rule["match"] != "contains":
        parts.append(rule["match"])
    if rule.get("classification"):
        parts.append(f"Classification {rule['classification']}")
    if rule.get("company"):
        parts.append(f"only {rule['company']}")
    start, end = rule.get("start"), rule.get("end")
    fmt = lambda d: f"{int(d[5:7])}/{int(d[8:10])}/{d[:4]}"
    if start and end:
        parts.append(f"{fmt(start)}–{fmt(end)}")
    elif start:
        parts.append(f"from {fmt(start)}")
    elif end:
        parts.append(f"until {fmt(end)}")
    return " · ".join(parts)


def _rules_table(rules: list[dict], counts: dict[str, int]) -> pd.DataFrame:
    rows = [
        {
            "id": r["id"],
            "Name": r["name"],
            "Match": r["match"],
            "Pattern": r["pattern"],
            "Company": r["company"] or ANY_COMPANY,
            "Classification": r["classification"],
            "Min amount": r["min_amount"],
            "Max amount": r["max_amount"],
            "Category": r["category"],
            "Merchant": r["merchant"],
            "Status": r["status"],
            "Start": _as_date(r["start"]),
            "End": _as_date(r["end"]),
            "Current price": current_price(r),
            "Matches": counts.get(r["id"], 0),
            "Notes": r["notes"],
            "Every": r["frequency"],
            "Limits": limits(r),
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


def sort_rules(rules: list[dict], how: str) -> list[dict]:
    """Rules in priority order (as stored), or by merchant name A to Z with merchant-less rules last."""
    if how != "Merchant A–Z":
        return list(rules)
    return sorted(rules, key=lambda r: (not r["merchant"], r["merchant"].casefold(), (r["name"] or r["pattern"]).casefold()))


def filter_rules(rules: list[dict], text: str = "", categories=(), statuses=()) -> list[dict]:
    """Rules whose name, pattern, merchant, classification or notes contain text, in the picked categories/statuses."""
    text = text.strip().lower()
    out = []
    for r in rules:
        haystack = " ".join(str(r.get(k) or "") for k in ("name", "pattern", "merchant", "classification", "notes"))
        if text and text not in haystack.lower():
            continue
        if categories and r["category"] not in categories:
            continue
        if statuses and r["status"] not in statuses:
            continue
        out.append(r)
    return out


def merge_filtered(rules: list[dict], shown: list[dict], edited: list[dict]) -> list[dict]:
    """Put edits made on a filtered table back into the full list.

    Rules that were hidden stay as they are, a shown rule missing from edited was
    deleted, and rules with new ids were added.
    """
    shown_ids = {r["id"] for r in shown}
    by_id = {r["id"]: r for r in edited}
    out = []
    for r in rules:
        if r["id"] not in shown_ids:
            out.append(r)
        elif r["id"] in by_id:
            out.append(by_id[r["id"]])
    known = {r["id"] for r in rules}
    return out + [r for r in edited if r["id"] not in known]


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
        classification = "" if _blank(row.get("Classification")) else str(row["Classification"]).strip()
        merchant = "" if _blank(row.get("Merchant")) else str(row["Merchant"]).strip()
        if not pattern and not name and not classification and not merchant:
            continue  # an empty new row
        rid = "" if _blank(row.get("id")) else str(row["id"])
        previous = by_id.get(rid, {})
        # A name the app made up (the old merchant or text) follows the merchant and text.
        if previous and name in (previous.get("merchant"), previous.get("pattern")):
            name = ""
        company = "" if _blank(row.get("Company")) else str(row["Company"])
        rule = clean_rule(
            {
                **previous,
                "id": rid or new_id(),
                "name": name,
                "match": "contains" if _blank(row.get("Match")) else row.get("Match"),
                "pattern": pattern,
                "company": "" if company == ANY_COMPANY else company,
                "classification": classification,
                "min_amount": None if _blank(row.get("Min amount")) else row["Min amount"],
                "max_amount": None if _blank(row.get("Max amount")) else row["Max amount"],
                "category": "" if _blank(row.get("Category")) else row["Category"],
                "merchant": merchant,
                "status": "Active" if _blank(row.get("Status")) else row.get("Status"),
                "start": None if _blank(row.get("Start")) else row["Start"],
                "end": None if _blank(row.get("End")) else row["End"],
                "notes": "" if _blank(row.get("Notes")) else row.get("Notes"),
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
    hidden: list[str] | None = None,
    not_merchants: list[str] | None = None,
    renamed: tuple[list[str], str] | None = None,
    ignored: dict | None = None,
    source: str = "",
) -> None:
    """Save, re-apply the rules to the master file and redraw. The step before can be undone once.

    `hidden` replaces the list of removed standard categories, `not_merchants` the not-a-merchant list.
    `ignored` replaces the dismissed warnings (see rules.load_ignored).
    `renamed` is (row ids, old name) of hand-picked Categories a rename changed, so Undo can put them back.
    """
    if undoable:
        st.session_state["rules_undo"] = {
            "what": message,
            "rules": load_rules(rules_path),
            "rejected": load_rejected(rules_path),
            "categories": load_categories(rules_path),
            "hidden": load_hidden_categories(rules_path),
            "not_merchants": load_not_merchants(rules_path),
            "renamed": renamed,
            "ignored": load_ignored(rules_path),
        }
    else:
        st.session_state.pop("rules_undo", None)
    save_rules(rules, rules_path, rejected, categories)
    if hidden is not None:
        save_hidden_categories(rules_path, hidden)
    if not_merchants is not None:
        save_not_merchants(rules_path, not_merchants)
    if ignored is not None:
        save_ignored(rules_path, ignored)
    rebuild_master(rules_path=rules_path)
    _bump("rules_editor_version")
    st.session_state["rules_message"] = message
    st.session_state["rules_message_new"] = True
    st.session_state["rules_message_from"] = source
    st.rerun()


def _show_message_and_undo(rules_path: Path) -> None:
    """The last change, with an Undo button that stays until the next change.

    The box is always there (empty when there's no message), so the page below it keeps its
    place: a box appearing above would make Streamlit redraw everything under it, which
    closes open sections and moves the page.
    """
    slot = st.container()
    message = st.session_state.get("rules_message")
    if not message:
        return
    undo = st.session_state.get("rules_undo")
    cols = slot.columns([5, 1])
    cols[0].success(message)
    if undo and cols[1].button("Undo", help="Put things back the way they were before this change"):
        _undo(rules_path, undo)


def _undo(rules_path: Path, undo: dict) -> None:
    if undo.get("renamed"):
        set_override(*undo["renamed"])
    _save_and_reload(undo["rules"], rules_path, f"Undid: {undo['what']}", undo["rejected"],
                     undo["categories"], undoable=False, hidden=undo.get("hidden"),
                     not_merchants=undo.get("not_merchants"), ignored=undo.get("ignored"),
                     source=st.session_state.get("rules_message_from", ""))


HOW_IT_WORKS = """
**What a row does**

- Each row in *Your rules & merchants* says: when the Description contains this text, set the
  **Merchant** and/or the **Category**. Upper and lower case don't matter. Put several texts,
  separated by `|`, to match any of them: `verizon | vzwrlss`.
- A row can set just a Merchant, just a Category, or both. Merchant and Category are worked out
  separately: a transaction's Merchant comes from the first row that matches it and sets a
  Merchant, and its Category from the first row that matches it and sets a Category.
- Which row is first: rows with an amount limit, then rows on the Description, then rows on
  Classification alone. Within each group, the higher row in Priority order wins. *Rows that
  overlap* lists every case where that decides something, so nothing is chosen silently.
- A Category you pick by hand on the master sheet always beats a row here.
- Merchant names are kept in capitals, so Exxon is saved as EXXON. A name that looks like a
  misspelling of another (EXON next to EXXON) gets a warning and a **Merge** button.

**Needs a merchant**

- Lists descriptions without a merchant, grouped by how they start, most common first. Check the
  suggested name, pick **Save merchant** (or **Not a merchant** for checks and transfers), then
  click **Save choices**. **Fill in all suggestions** picks an Action for every row at once.
- You can shorten *Description contains* first, like `AMAZON` instead of `AMAZON MKTPL`, so one
  row covers more transactions. Saving a merchant that already has a plain row adds the text to
  that row instead of making a second one.

**More options**

- Turn on *More options* for the rule name, *When Description…* (contains, starts with or exact),
  *…and Classification has* (like `UTILITIES`, which works on its own too), *Only from* a company,
  *Amount from* and *Amount to* (set both to 19.99 for exactly $19.99), and the subscription
  details: Status, Start, End, prices and Auto-track.
- *Add a rule with conditions* builds one of these step by step and shows what it would match.

**How subscriptions are found**

- The app looks at money going out. Charges from the same merchant and company count as a
  subscription when there are 3 or more about a month, 2 months or 3 months apart, or 2 or more
  about a year apart. Each charge can be up to 25% more or less than the one before, so a price
  increase stays the same subscription and is added to its price history.
- A bill that comes about once a month but changes a lot in amount (like gas or electric) is
  suggested as **Utilities**. Credit card payments are never suggested.
- It's marked Retired when the next charge is more than 45 days late (400 for yearly).
- Found ones get Category Subscription straight away and wait at the top for you to Confirm or
  Reject. Rejected ones can be restored from *Rejected suggestions*.
"""


def show_saved_toast() -> None:
    """After a save, the message also pops up in the corner, wherever you are on the page."""
    if st.session_state.pop("rules_message_new", False) and st.session_state.get("rules_message"):
        st.toast(st.session_state["rules_message"])


def show_categories(raw: pd.DataFrame, rules: list[dict], rules_path: Path) -> None:
    """Every category in the pick lists, for the sidebar: add, rename, and remove unless a rule sets it."""
    custom = load_categories(rules_path)
    hidden = load_hidden_categories(rules_path)
    statement = raw["category"].fillna("").astype(str) if not raw.empty else pd.Series(dtype=str)
    picked = raw["category_override"].fillna("").astype(str) if not raw.empty else pd.Series(dtype=str)
    statement_counts = statement[statement != ""].str.strip().str.casefold().value_counts().to_dict()
    standard = {c.casefold() for c in PRESET_CATEGORIES}
    yours = {c.casefold() for c in custom}
    names = visible_categories(hidden, custom, [r["category"] for r in rules], statement, picked)

    def save(message: str, **changes) -> None:
        _save_and_reload(changes.pop("rules", rules), rules_path, message, source="categories", **changes)

    # The label stays the same when a category is added or removed, so the section stays open.
    with st.expander("Your categories"):
        if st.session_state.get("rules_message_from") == "categories" and st.session_state.get("rules_message"):
            st.success(st.session_state["rules_message"])
            undo = st.session_state.get("rules_undo")
            if undo and st.button("Undo", key="categories_undo",
                                  help="Put things back the way they were before this change"):
                _undo(rules_path, undo)
        st.caption(
            f"{len(names)} categories: the standard ones, the ones from your statements (like Shopping from a Chase "
            "file) and the ones you added. Click the pencil to rename one (it changes in your rules and on transactions "
            "you picked it for) or remove it (not while a rule sets it). Saved on your computer, never on GitHub."
        )
        with st.form("add_category", clear_on_submit=True, border=False):
            new = st.text_input("New category", placeholder="Mom's Wifi", label_visibility="collapsed")
            if st.form_submit_button("Add category") and new.strip():
                name = " ".join(new.split())
                hidden_match = next((h for h in hidden if h.casefold() == name.casefold()), None)
                if hidden_match:
                    save(f"Brought back the category {hidden_match}.", hidden=[h for h in hidden if h != hidden_match])
                elif name.casefold() in {c.casefold() for c in names}:
                    st.info(f"{name} is already a category.")
                else:
                    save(f"Added the category {name}.", categories=custom + [name])

        for name in names:
            key = name.casefold()
            kind = "Standard" if key in standard else "Yours" if key in yours else (
                "From statements" if key in statement_counts else "Picked on transactions")
            users = category_users(name, rules)
            used = ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")
            cols = st.columns([4, 1], vertical_alignment="center")
            in_use = f" · {len(users)} rule{'s' if len(users) != 1 else ''}" if users else ""
            cols[0].markdown(f"{name}  \n:gray[{kind}{in_use}]")
            with cols[1].popover("", icon=":material/edit:", help=f"Rename or remove {name}"):
                if kind == "From statements":
                    st.caption("Comes from your statements, so it can't be renamed: the statement's text stays the same.")
                else:
                    with st.form(f"rename_cat_{name}", border=False):
                        to = st.text_input("Rename to", value=name, key=f"rename_to_{name}")
                        if st.form_submit_button("Rename", type="primary"):
                            to = " ".join(to.split())
                            if to and to != name:
                                merged = to.casefold() != key and to.casefold() in {c.casefold() for c in names}
                                new_rules, new_custom, new_hidden = rename_category(name, to, rules, custom, hidden)
                                ids = rename_override(name, to)
                                note = f" It was merged with the existing {to}." if merged else ""
                                save(f"Renamed the category {name} to {to}.{note}", rules=new_rules,
                                     categories=new_custom, hidden=new_hidden, renamed=(ids, name))
                if users:
                    st.caption(f"Can't remove it while it's used by {used}.")
                elif st.button("Remove", key=f"remove_cat_{name}",
                               help=f"{statement_counts[key]} transaction(s) keep it from the statement until you "
                               "change them" if key in statement_counts else None):
                    save(f"Removed the category {name}.",
                         categories=[c for c in custom if c.casefold() != key],
                         hidden=hidden + [name] if key not in yours or key in standard or key in statement_counts
                         else hidden)
        if hidden:
            st.caption("Removed: " + ", ".join(sorted(hidden, key=str.lower))
                       + ". Type one in the box above and click Add category to bring it back.")


def _show_dismissed(rules: list[dict], rules_path: Path) -> None:
    """Warnings you marked Keep separate, each with Warn again."""
    ignored = load_ignored(rules_path)
    with st.expander("Kept separate"):
        if not (ignored["names"] or ignored["rows"] or ignored.get("overlaps")):
            st.caption("Nothing yet. Look-alike names and possible duplicates you mark Keep separate are listed here.")
            return
        st.caption("Warnings you dismissed. Warn again brings one back.")
        by_id = {r["id"]: r for r in rules}
        for pair in ignored["names"]:
            cols = st.columns([4, 1])
            cols[0].write(f"Names {pair[0]} and {pair[1]}")
            if cols[1].button("Warn again", key=f"unignore_names_{'_'.join(pair)}"):
                _save_and_reload(rules, rules_path, f"You'll be warned about {pair[0]} and {pair[1]} again.",
                                 ignored={**ignored, "names": [p for p in ignored["names"] if p != pair]})
        for pair in ignored.get("overlaps", []):
            names = [by_id[i]["name"] or by_id[i]["pattern"] for i in pair if i in by_id]
            if len(names) < 2:
                continue
            cols = st.columns([4, 1])
            cols[0].write(f"Overlap of {names[0]} and {names[1]}")
            if cols[1].button("Warn again", key=f"unignore_overlap_{'_'.join(pair)}"):
                _save_and_reload(rules, rules_path, f"You'll be warned about {names[0]} and {names[1]} again.",
                                 ignored={**ignored, "overlaps": [p for p in ignored["overlaps"] if p != pair]})
        for group in ignored["rows"]:
            names = [by_id[i]["merchant"] or by_id[i]["pattern"] for i in group if i in by_id]
            if not names:
                continue  # those rows are gone
            cols = st.columns([4, 1])
            cols[0].write("Rows " + ", ".join(names))
            if cols[1].button("Warn again", key=f"unignore_rows_{'_'.join(group)}"):
                _save_and_reload(rules, rules_path, "Those rows can be listed as possible duplicates again.",
                                 ignored={**ignored, "rows": [g for g in ignored["rows"] if g != group]})


def _show_rejected(raw: pd.DataFrame, rules: list[dict], rules_path: Path, rejected: list[str]) -> None:
    with st.expander("Rejected suggestions"):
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


def _describe_rule(r: dict) -> str:
    parts = [r["merchant"] or "(no merchant)", f"“{r['pattern'] or 'Classification ' + r['classification']}”",
             r["category"] or "(no category)"]
    if r["company"]:
        parts.append(f"only {r['company']}")
    if r["start"] or r["end"]:
        parts.append(f"{r['start'] or '…'} to {r['end'] or '…'}")
    if r["source"] == "detected":
        parts.append("found subscription" + (f", {len(r['price_history'])} prices" if r["price_history"] else ""))
    return " · ".join(parts)


def _show_duplicates(raw: pd.DataFrame, rules: list[dict], rules_path: Path, rejected: list[str]) -> None:
    """Rows that say the same thing, with a button to fold each group into one."""
    ignored = load_ignored(rules_path)
    groups = [g for g in duplicate_groups(rules) if sorted(g) not in ignored["rows"]]
    if not groups:
        return
    rows = master_rows(raw)
    by_id = {r["id"]: r for r in rules}
    effects = [merge_effect(rows, rules, g) for g in groups]
    with st.expander("Possible duplicates", expanded=True):
        st.caption(
            "These rows set the same Merchant, or one's text covers the other's, and nothing they set disagrees. "
            "Often one is a subscription the app found and one is a merchant you saved. Merge folds each group "
            "into one row: every text, the Merchant and Category, and all price history are kept. Differing "
            "company or date limits are dropped, so the row covers everything each one did."
        )
        safe = [g for g, n in zip(groups, effects) if n == 0]
        if len(safe) > 1 and st.button(f"Merge all {len(safe)} that change no transactions", type="primary"):
            new, dropped = rules, []
            for g in safe:
                new, gone = merge_rules(new, g)
                dropped += gone
            _save_and_reload(new, rules_path, f"Merged {len(safe)} groups of duplicate rows.", rejected + dropped)
        for n, (g, effect) in enumerate(zip(groups, effects)):
            members = [by_id[i] for i in g]
            name = next((r["merchant"] for r in members if r["merchant"]), "") or members[0]["pattern"]
            cols = st.columns([5, 2])
            cols[0].markdown(f"**{name}**, {len(g)} rows:  \n" + "  \n".join("- " + _describe_rule(r) for r in members))
            cols[0].caption("No transaction changes." if effect == 0 else
                            f"Merging changes the Merchant or Category of {effect} transaction(s), because the "
                            "merged row drops a company or date limit.")
            if cols[1].button("Merge into one row", key=f"merge_dupes_{n}_{g[0]}"):
                new, dropped = merge_rules(rules, g)
                _save_and_reload(new, rules_path, f"Merged {len(g)} rows into one for {name}.", rejected + dropped)
            if cols[1].button("Keep separate", key=f"keep_dupes_{n}_{g[0]}",
                              help="These rows are meant to be separate. Stop listing them here."):
                _save_and_reload(rules, rules_path, f"Keeping the {name} rows separate. They won't be listed "
                                 "as possible duplicates again.",
                                 ignored={**ignored, "rows": ignored["rows"] + [sorted(g)]})


def _show_overlaps(raw: pd.DataFrame, rules: list[dict], rules_path: Path, rejected: list[str]) -> None:
    """Rows that catch the same transactions. Only real conflicts warn, and each can be settled."""
    overlaps = rule_overlaps(master_rows(raw), rules)
    if not len(overlaps):
        return
    ignored = load_ignored(rules_path)
    by_id = {r["id"]: r for r in rules}
    pair = lambda o: sorted([o["Used id"], o["Other id"]])
    intended = overlaps.apply(lambda o: bool(o["Same result"]) or bool(o["Exception"]) or pair(o) in ignored["overlaps"],
                              axis=1)
    conflicts = overlaps[~intended]
    if len(conflicts):
        st.warning(
            f"{len(conflicts)} pair(s) of rows catch the same transactions but set a different Merchant or "
            "Category, and only one is used. Settle each one under *Rows that overlap* below."
        )
    with st.expander("Rows that overlap", expanded=bool(len(conflicts))):
        st.caption(
            "When two rows match the same transaction and both set the Merchant (or both set the Category), only "
            "one is used: rows with an amount limit first, then rows on the Description, then rows on Classification "
            "alone. Within each group, the row higher in Priority order wins."
        )
        for n, (_, o) in enumerate(conflicts.iterrows()):
            used, other = by_id[o["Used id"]], by_id[o["Other id"]]
            cols = st.columns([5, 2])
            sets = lambda r: ", ".join(x for x in (r["merchant"] and f"Merchant {r['merchant']}",
                                                   r["category"] and f"Category {r['category']}") if x)
            cols[0].markdown(
                f"**{o['Used']}** (sets {sets(used)}) wins over **{o['Also matches']}** (sets {sets(other)}) "
                f"on {o['Rows']} transaction(s), like *{o['Example']}*."
            )
            if cols[1].button("Intended", key=f"overlap_ok_{n}_{o['Used id']}_{o['Other id']}",
                              help="That's how you want it. Stop warning about these two."):
                _save_and_reload(rules, rules_path, f"Marked {o['Used']} over {o['Also matches']} as intended.",
                                 ignored={**ignored, "overlaps": ignored["overlaps"] + [pair(o)]})
            same_limits = (used["min_amount"], used["max_amount"]) == (other["min_amount"], other["max_amount"])
            merchants_agree = not used["merchant"] or not other["merchant"] or used["merchant"] == other["merchant"]
            if same_limits and merchants_agree:
                for cat in dict.fromkeys(c for c in (used["category"], other["category"]) if c):
                    if cols[1].button(f"Merge as {cat}", key=f"overlap_merge_{n}_{cat}_{o['Used id']}",
                                      help="Make the two rows one, with this Category, keeping all texts and prices."):
                        new, dropped = merge_rules(rules, [used["id"], other["id"]], category=cat)
                        _save_and_reload(new, rules_path, f"Merged {o['Used']} and {o['Also matches']} as {cat}.",
                                         rejected + dropped)
        quiet = overlaps[intended]
        if len(quiet):
            st.caption("On purpose (no warning): an amount exception, the same result, or marked Intended.")
            st.dataframe(
                quiet.assign(Why=quiet.apply(lambda o: "Amount exception" if o["Exception"] else (
                    "Same result" if o["Same result"] else "Marked intended"), axis=1))[
                    ["Used", "Also matches", "Rows", "Example", "Why"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "Used": st.column_config.TextColumn("Row used"),
                    "Also matches": st.column_config.TextColumn("Row ignored for these transactions"),
                    "Example": st.column_config.TextColumn("Example description", width="large"),
                },
            )


def _counts(master: pd.DataFrame | None) -> dict[str, int]:
    """Transactions each rule sets the Category or the Merchant of."""
    if master is None:
        return {}
    ids = pd.concat([master["Rule"], master["Merchant rule"].where(master["Merchant rule"] != master["Rule"], "")])
    return ids[ids != ""].value_counts().to_dict()


def show_rules_tab(raw: pd.DataFrame, rules: list[dict], rules_path: Path) -> None:
    st.subheader("Rules & merchants")
    st.caption(
        "One list for everything the app fills in by itself. Each row says: when the Description contains this "
        "text, set the Merchant and/or the Category. For example, Description contains VZWRLSS → Merchant "
        "VERIZON, Category Phone. Open *How it works* below for the details."
    )
    _show_message_and_undo(rules_path)

    rejected = load_rejected(rules_path)
    custom = load_categories(rules_path)
    not_merchants = load_not_merchants(rules_path)
    with st.container():  # comes and goes; the container keeps the rest of the page in place
        _show_review(rules, rules_path, rejected)

    def save(new_rules: list[dict], message: str, not_merchants: list[str] | None = None,
             ignored: dict | None = None) -> None:
        _save_and_reload(new_rules, rules_path, message, not_merchants=not_merchants, ignored=ignored)

    master = build_master(raw, rules, with_rule=True) if not raw.empty else None
    counts = _counts(master)
    companies = sorted(set(raw["source"].dropna()) - {""}) if not raw.empty else []
    categories = visible_categories(
        load_hidden_categories(rules_path),
        custom,
        [r["category"] for r in rules],
        master["Category"].dropna() if master is not None else [],
    )

    if master is not None:
        show_needs_merchant(master, rules, not_merchants, categories, save)

    with st.expander("Add a rule with conditions (amount, company, Classification)"):
        _show_rule_builder(master, rules, rules_path, categories, companies, raw)

    st.markdown(f"##### Your rules & merchants ({len(rules)})")
    with st.container():
        if master is not None:
            show_lookalikes(master, rules, save, load_ignored(rules_path))
            _show_duplicates(raw, rules, rules_path, rejected)
    f1, f2, f3, f4 = st.columns([3, 2, 2, 2])
    search = f1.text_input("Filter", placeholder="Search merchant, text, name, notes", key="rules_filter_text")
    pick_cats = f2.multiselect(
        "Category", sorted({r["category"] for r in rules if r["category"]}), key="rules_filter_cats",
        placeholder="All categories",
    )
    sort = f3.selectbox("Sort", SORTS, key="rules_sort",
                        help="Priority is the order rules are tried in: when two rules match the same "
                        "transaction, the higher one wins. Sorting A–Z only changes what you see.")
    more = f4.toggle("More options", key="rules_more",
                     help="Rule name, match type, Classification, company, amounts, dates, status and prices")
    pick_status = []
    if more:
        pick_status = st.multiselect(
            "Status", [s for s in STATUSES if any(r["status"] == s for r in rules)], key="rules_filter_status",
            placeholder="All statuses",
        )
    shown = sort_rules(filter_rules(rules, search, pick_cats, pick_status), sort)
    if len(shown) != len(rules):
        st.caption(f"Showing {len(shown)} of {len(rules)}. Clear the filters to see them all.")
    table = _rules_table(shown, counts)
    version = st.session_state.get("rules_editor_version", 0)
    edited = st.data_editor(
        table,
        hide_index=True,
        width="stretch",
        num_rows="dynamic",
        column_order=MORE_COLUMNS if more else BASIC_COLUMNS,
        disabled=["Current price", "Matches", "Every", "Limits"],
        column_config={
            "Merchant": st.column_config.TextColumn(
                "Merchant", help="The business, like VERIZON. Kept in capitals. Leave blank for a Category-only rule."
            ),
            "Name": st.column_config.TextColumn("Rule name", help="A label for the row, like Linda Wifi"),
            "Limits": st.column_config.TextColumn(
                "Only when", help="Amount, company, Classification or date limits. Change them with More options. "
                "A row with an amount limit is an exception: it wins over rows without one."),
            "Match": st.column_config.SelectboxColumn(
                "When Description…", options=MATCH_TYPES, default="contains", required=True
            ),
            "Pattern": st.column_config.TextColumn(
                "…this text" if more else "Description contains",
                help="Text to look for in the Description, upper or lower case. Separate several with | to match "
                "any of them, like VERIZON | VZWRLSS.",
            ),
            "Classification": st.column_config.TextColumn(
                "…and Classification has",
                help="Optional. Only match rows whose bank Classification contains this, like UTILITIES. "
                "Can be used without any Description text.",
            ),
            "Company": st.column_config.SelectboxColumn(
                "Only from", options=[ANY_COMPANY] + companies, default=ANY_COMPANY, help="Only match this company"
            ),
            "Min amount": st.column_config.NumberColumn(
                "Amount from", format="%.2f", min_value=0,
                help="Only match amounts of at least this much (leave blank for no limit)",
            ),
            "Max amount": st.column_config.NumberColumn(
                "Amount to", format="%.2f", min_value=0,
                help="Only match amounts up to this much. Same as Amount from for an exact amount.",
            ),
            "Category": st.column_config.SelectboxColumn(
                "Category", options=categories,
                help="Optional. The Category matching transactions get. You can still change any transaction on "
                "the master sheet.",
            ),
            "Status": st.column_config.SelectboxColumn(options=STATUSES, default="Active", required=True),
            "Start": st.column_config.DateColumn(format="M/D/YYYY", help="Only match on or after this date"),
            "End": st.column_config.DateColumn(
                format="M/D/YYYY", help="Only match on or before this date. A past End retires the rule."
            ),
            "Current price": st.column_config.NumberColumn(
                format="accounting", help="Latest price from the price history below"
            ),
            "Matches": st.column_config.NumberColumn(
                "Rows", help="Transactions on the master sheet this row sets the Merchant or Category of"
            ),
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
        # The key changes with the toggle, sort and filters: the table keeps its old columns/rows otherwise.
        key=f"rules_editor_{version}_{more}_{sort}_{hash((search, tuple(pick_cats), tuple(pick_status)))}",
    )
    st.caption("Changes save as soon as you leave a cell. To delete a row, tick the box at its left and press "
               "Delete. Use Undo above to take one back.")
    idle = [r["name"] or r["pattern"] for r in rules
            if not (r["category"] or r["merchant"]) or not (r["pattern"] or r["classification"])]
    idle_slot = st.container()
    if idle:
        idle_slot.warning("These rows do nothing yet. Each needs Description text (or a Classification) and a Merchant "
                   "or Category: " + ", ".join(idle))
    with st.container():  # comes and goes; keeps what follows in place
        if master is not None:
            _show_overlaps(raw, rules, rules_path, rejected)
    new_rules = merge_filtered(rules, shown, _rules_from_table(edited, shown))
    if new_rules != rules:
        kept = {r["id"] for r in new_rules}
        # A found subscription you delete is remembered, so it isn't suggested again.
        dropped = [r["detected_key"] for r in rules if r["id"] not in kept and r["detected_key"]]
        _save_and_reload(new_rules, rules_path, "Saved and applied.", rejected + dropped)

    if master is not None:
        show_merchants_by_category(master, rules)

    with st.expander("How it works", expanded=False):
        st.markdown(HOW_IT_WORKS)
    show_not_merchants(rules, not_merchants, save)
    _show_rejected(raw, rules, rules_path, rejected)
    _show_dismissed(rules, rules_path)

    if not rules:
        return

    # --- One rule up close ------------------------------------------------
    st.divider()
    st.subheader("One row up close: matches and price history")
    names = {r["id"]: f"{r['name'] or r['pattern']} ({r['status']})" for r in sort_rules(rules, "Merchant A–Z")}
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
        if updated["price_history"] != rule["price_history"]:
            prices = [e["amount"] for e in updated["price_history"]]
            if len(set(prices)) > 1 and updated["status"] == "Active":
                updated["status"] = "Price changed"
            _bump("history_editor_version")
            _save_and_reload(
                [updated if r["id"] == rid else r for r in rules], rules_path, f"Price history for {rule['name']} saved."
            )

    with col_matches:
        if master is None:
            st.caption("No transactions yet.")
        else:
            shown = master[(master["Rule"] == rid) | (master["Merchant rule"] == rid)]
            st.caption(
                f"{len(shown)} transaction(s) on the master sheet get their Category or Merchant from this rule "
                "(not counting Categories you changed by hand)."
            )
            st.dataframe(
                shown[["Date", "Company", "Description", "Outgoing", "Incoming", "Merchant", "Category"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "Date": st.column_config.DateColumn(format="M/D/YYYY"),
                    "Outgoing": st.column_config.NumberColumn(format="accounting"),
                    "Incoming": st.column_config.NumberColumn(format="accounting"),
                },
            )


AMOUNT_CHOICES = ["any amount", "exactly", "between"]
CATEGORY_HINTS = {"paycheck": "Paycheck rows go to the Income tab."}


def _pick_description() -> None:
    picked = st.session_state.get("new_rule_pick") or []
    st.session_state["new_rule_text"] = join_patterns(picked)


@st.fragment
def _show_rule_builder(
    master: pd.DataFrame | None,
    rules: list[dict],
    rules_path: Path,
    categories: list[str],
    companies: list[str],
    raw: pd.DataFrame | None = None,
) -> None:
    """A step-by-step form for one new rule, with a preview of what it matches."""
    with st.container():
        st.caption("For a plain *Description contains X → Merchant Y*, use Needs a merchant above or add a row to "
                   "the table below. This form adds conditions and shows what a rule would match first.")
        if master is not None:
            descriptions = sorted(master["Description"].dropna().astype(str).unique(), key=str.lower)
            st.multiselect(
                "Start from descriptions in your transactions (optional, pick as many as you like)",
                descriptions,
                placeholder="Type to search, like DEPOSIT - ACH",
                key="new_rule_pick",
                on_change=_pick_description,
                help="Copies the descriptions into the box below, separated by |. The rule matches any of them. "
                "You can shorten them there to the part that stays the same.",
            )
        row = st.columns([2, 4, 2])
        match = row[0].selectbox("When the Description", MATCH_TYPES, key="new_rule_match")
        text = row[1].text_input(
            "this text",
            key="new_rule_text",
            placeholder="DEPOSIT - ACH ACME",
            help="Shorten it to the part that stays the same each time. Separate several with |.",
        )
        company = row[2].selectbox("from", [ANY_COMPANY] + companies, key="new_rule_company")
        known = sorted(set(master["Classification"].dropna().astype(str)) - {""}) if master is not None else []
        picked_classes = st.multiselect(
            "and the bank's Classification is (optional)",
            known,
            key="new_rule_classes",
            placeholder="Like UTILITIES. Leave empty to ignore Classification.",
            help="Use this on its own, without Description text, for a rule like Classification UTILITIES → Utilities. "
            "Banks that don't send a Classification aren't affected, so keep Description rules too.",
        )

        row = st.columns([2, 2, 2])
        amount_kind = row[0].selectbox("and the amount is", AMOUNT_CHOICES, key="new_rule_amount_kind")
        low = high = None
        if amount_kind == "exactly":
            low = high = row[1].number_input("Amount", min_value=0.0, step=1.0, format="%.2f", key="new_rule_exact")
        elif amount_kind == "between":
            low = row[1].number_input("From", min_value=0.0, step=1.0, format="%.2f", key="new_rule_low")
            high = row[2].number_input("To", min_value=0.0, step=1.0, format="%.2f", key="new_rule_high")

        row = st.columns([2, 2, 2])
        merchant = row[0].text_input("then set Merchant to", placeholder="ACME CORP", key="new_rule_merchant")
        category = row[1].selectbox(
            "and/or Category to", categories, index=None, placeholder="Like Paycheck", key="new_rule_category"
        )
        name = row[2].text_input("Rule name (optional)", placeholder=merchant or text or "ACME paycheck", key="new_rule_name")
        if category and category.lower() in CATEGORY_HINTS:
            st.caption(CATEGORY_HINTS[category.lower()])

        rule = clean_rule(
            {
                "name": name or merchant or text or (f"Classification {join_patterns(picked_classes)}" if picked_classes else ""),
                "match": match,
                "pattern": text,
                "company": "" if company == ANY_COMPANY else company,
                "classification": join_patterns(picked_classes),
                "min_amount": low,
                "max_amount": high,
                "category": category or "",
                "merchant": merchant,
            }
        )
        if (text.strip() or picked_classes) and master is not None:
            rows = master.rename(
                columns={"Description": "description", "Company": "source", "Date": "transaction_date",
                         "Classification": "classification"}
            )
            rows["amount"] = rows["Outgoing"].fillna(rows["Incoming"])
            hits = master[match_rules(rows, [{**rule, "category": rule["category"] or "x"}]) != ""]
            st.caption(f"This rule matches **{len(hits)}** transaction(s) on the master sheet.")
            if raw is not None and len(hits):
                probe = {**rule, "category": rule["category"] or "x"}
                for _, o in rule_overlaps(master_rows(raw), [probe] + rules, only=rule["id"]).iterrows():
                    other = o["Also matches"] if o["Used"] == _label(probe) else o["Used"]
                    st.warning(
                        f"The rule **{other}** already matches {o['Rows']} of these, like *{o['Example']}*. "
                        f"Only one rule is used per transaction: **{o['Used']}** would win. "
                        "Make the text more specific, or change or delete the other rule."
                    )
            if len(hits):
                st.dataframe(
                    hits[["Date", "Company", "Description", "Outgoing", "Incoming", "Category", "Merchant"]].head(50),
                    hide_index=True,
                    width="stretch",
                    height=min(38 + 35 * len(hits), 250),
                    column_config={
                        "Date": st.column_config.DateColumn(format="M/D/YYYY"),
                        "Outgoing": st.column_config.NumberColumn(format="accounting"),
                        "Incoming": st.column_config.NumberColumn(format="accounting"),
                    },
                )
        ready = bool(text.strip() or picked_classes) and bool(category or merchant.strip())
        if st.button("Add rule", type="primary", disabled=not ready,
                     help=None if ready else "Fill in the text (or a Classification) and a Merchant or Category"):
            for key in ("new_rule_pick", "new_rule_text", "new_rule_merchant", "new_rule_name", "new_rule_category",
                        "new_rule_classes"):
                st.session_state.pop(key, None)
            # New rules go first, so they win over older ones that match the same rows.
            _save_and_reload([rule] + rules, rules_path, f"Added the rule {rule['name']}.")


def _label(rule: dict) -> str:
    return rule["name"] or rule["pattern"]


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
