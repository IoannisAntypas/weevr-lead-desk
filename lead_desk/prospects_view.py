"""Prospects and the hidden Archive. Add starts someone. Hide does not."""

from __future__ import annotations

from datetime import date

import streamlit as st

from lead_desk.add_person import add_person_to_contact_now
from lead_desk.db import get_engine
from lead_desk.g2_engine import Desk, StartRefused
from lead_desk.g3_view import founder_name_safe
from lead_desk.hidden import hidden_keys, hidden_rows, hide_person, unhide_person
from lead_desk.logic import format_date, london_today
from lead_desk.people_list import timing_tags_text


def started_person_ids(desk: Desk | None) -> set:
    if desk is None:
        return set()
    return {prospect.person_id for prospect in desk.prospects if prospect.person_id is not None}


def prospects_for_list(rows: list[dict], desk: Desk | None, hidden: set[str]) -> list[dict]:
    """People who are not hidden and not already on the sequence."""
    started = started_person_ids(desk)
    shown = []
    for row in rows:
        if row.get("person_key") in hidden:
            continue
        ids = set(row.get("person_ids") or [])
        if row.get("person_id") is not None:
            ids.add(row.get("person_id"))
        if ids & started:
            continue
        shown.append(row)
    return shown


def render_timing_tags(today: date | None = None) -> None:
    today = today or london_today()
    st.markdown(timing_tags_text(today))


def render_prospects(rows: list[dict], desk: Desk | None, user_name: str, on: date) -> None:
    notice = st.session_state.pop("added_notice", None)
    if notice:
        st.success(notice)
    render_timing_tags(on)
    with get_engine().connect() as conn:
        hidden = hidden_keys(conn)
    available = prospects_for_list(rows, desk, hidden)
    firms = ["All", *sorted({row["company"] for row in available if row.get("company")})]
    tags = ["All", *sorted({row["next_study"] for row in available if row.get("next_study")})]
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        firm = st.selectbox("Firm", firms, key="prospects_firm")
    with c2:
        role = st.selectbox("Role", ["All", "A", "B"], key="prospects_role")
    with c3:
        tag = st.selectbox("Timing", tags, key="prospects_timing")
    with c4:
        query = st.text_input("Name", key="prospects_query")
    needle = (query or "").strip().casefold()
    shown = []
    for row in available:
        if firm != "All" and row.get("company") != firm:
            continue
        if role != "All" and row.get("role") != role:
            continue
        if tag != "All" and row.get("next_study") != tag:
            continue
        if needle and needle not in (row.get("name") or "").casefold():
            continue
        shown.append(row)
    noun = "person" if len(shown) == 1 else "people"
    st.caption(f"{len(shown)} {noun}. Tags are a guide. They do not block Add to Contact now.")
    if desk is None:
        st.error("Contact now could not be loaded. Nothing was started.")
    if not shown:
        st.caption("No one to add.")
        return
    for row in shown:
        _prospect_row(row, desk, user_name, on)


def render_hidden_archive(user_name: str) -> None:
    st.subheader("Archive")
    st.caption("Hidden from Prospects. Unhide puts them back. Nothing here is started.")
    with get_engine().connect() as conn:
        rows = hidden_rows(conn)
    if not rows:
        st.caption("No one is hidden.")
        return
    for row in rows:
        label = row.get("name") or "Unnamed"
        if row.get("company"):
            label = f"{label} · {row['company']}"
        left, right = st.columns([4, 1])
        with left:
            st.markdown(label)
            when = row.get("hidden_at")
            who = row.get("hidden_by") or ""
            st.caption(f"Hidden {format_date(when)} {who}".strip())
        with right:
            if st.button("Unhide", key=f"unhide-{row['person_key']}", width="stretch"):
                with get_engine().begin() as conn:
                    unhide_person(conn, row["person_key"])
                st.rerun()


def _prospect_row(row: dict, desk: Desk | None, user_name: str, on: date) -> None:
    key = row.get("person_key") or row.get("name")
    title = row.get("title") or ""
    label = f"{row.get('name') or 'Unnamed'} · {row.get('company') or 'No company'}"
    if title:
        label = f"{label} · {title}"
    st.markdown(label)
    st.caption(
        f"{row.get('role') or ''} · {row.get('series') or 'No series'} · {row.get('next_study') or ''}"
        f" · Last study {row.get('last_study') or 'not recorded'}"
    )
    add, hide = st.columns(2)
    with add:
        if st.button("Add to Contact now", key=f"add-{key}", width="stretch", disabled=desk is None):
            _add(row, desk, user_name, on)
    with hide:
        if st.button("Hide", key=f"hide-{key}", width="stretch"):
            with get_engine().begin() as conn:
                hide_person(conn, row, founder_name_safe(user_name))
            st.rerun()


def _add(row: dict, desk: Desk, user_name: str, on: date) -> None:
    try:
        with get_engine().begin() as conn:
            add_person_to_contact_now(conn, desk, row, on, founder_name_safe(user_name))
    except StartRefused as exc:
        st.error(str(exc))
        return
    name = row.get("name") or "This person"
    st.session_state.added_notice = f"Added {name} to Contact now"
    st.rerun()
