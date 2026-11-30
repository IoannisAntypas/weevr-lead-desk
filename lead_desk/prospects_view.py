"""Prospects and the hidden Archive. Add starts someone. Hide does not."""

from __future__ import annotations

from datetime import date

import streamlit as st

from lead_desk.actions import AUTO_LAPSE_DAYS, restore_entity
from lead_desk.add_person import add_person_to_contact_now
from lead_desk.db import get_engine
from lead_desk.g2_engine import Desk, StartRefused
from lead_desk.g3_view import founder_name_safe
from lead_desk.hidden import hidden_keys, hidden_rows, hide_person, unhide_person
from lead_desk.lapsed import lapsed_series
from lead_desk.location import LOCATION_OPTIONS, bucket_matches, location_label
from lead_desk.logic import format_date, london_today
from lead_desk.people_list import timing_tags_text
from lead_desk.queries import load_desk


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


def prospect_caption(row: dict) -> str:
    """Role, series, timing, and location on one line."""
    label = row.get("location_label") or location_label(row.get("location"))
    parts = [row.get("role") or "", row.get("series") or "No series", row.get("next_study") or ""]
    if label:
        parts.append(label)
    parts.append(f"Last study {row.get('last_study') or 'not recorded'}")
    return " · ".join(part for part in parts if part)


def filter_prospects(
    rows: list[dict],
    *,
    firm: str = "All",
    role: str = "All",
    timing: str = "All",
    query: str = "",
    location="All",
) -> list[dict]:
    needle = (query or "").strip().casefold()
    shown = []
    for row in rows:
        if firm != "All" and row.get("company") != firm:
            continue
        if role != "All" and row.get("role") != role:
            continue
        if timing != "All" and row.get("next_study") != timing:
            continue
        if not bucket_matches(row.get("location_bucket"), location):
            continue
        if needle and needle not in (row.get("name") or "").casefold():
            continue
        shown.append(row)
    return shown


def render_timing_tags(today: date | None = None) -> None:
    today = today or london_today()
    st.markdown(timing_tags_text(today))


def render_prospects(rows: list[dict], desk: Desk | None, user_name: str, on: date, study_index=None) -> None:
    notice = st.session_state.pop("added_notice", None)
    if notice:
        st.success(notice)
    render_timing_tags(on)
    with get_engine().connect() as conn:
        hidden = hidden_keys(conn)
    available = prospects_for_list(rows, desk, hidden)
    firms = ["All", *sorted({row["company"] for row in available if row.get("company")})]
    tags = ["All", *sorted({row["next_study"] for row in available if row.get("next_study")})]
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        firm = st.selectbox("Firm", firms, key="prospects_firm")
    with c2:
        role = st.selectbox("Role", ["All", "A", "B"], key="prospects_role")
    with c3:
        tag = st.selectbox("Timing", tags, key="prospects_timing")
    with c4:
        location = st.selectbox("Location", list(LOCATION_OPTIONS), key="prospects_location")
    with c5:
        query = st.text_input("Name", key="prospects_query")
    shown = filter_prospects(available, firm=firm, role=role, timing=tag, query=query or "", location=location)
    noun = "person" if len(shown) == 1 else "people"
    st.caption(f"{len(shown)} {noun}. Tags are a guide. They do not block Add to Contact now.")
    if desk is None:
        st.error("Contact now could not be loaded. Nothing was started.")
    if not shown:
        st.caption("No one to add.")
        return
    for row in shown:
        _prospect_row(row, desk, user_name, on, study_index)


def render_hidden_archive(user_name: str, desk: Desk | None = None, locations: dict | None = None) -> None:
    st.subheader("Hidden people")
    st.caption("Hidden from Prospects. Unhide puts them back. Nothing here is started.")
    with get_engine().connect() as conn:
        rows = hidden_rows(conn)
    if not rows:
        st.caption("No one is hidden.")
    for row in rows:
        label = row.get("name") or "Unnamed"
        if row.get("company"):
            label = f"{label} · {row['company']}"
        left, right = st.columns([4, 1])
        with left:
            st.markdown(label)
            when = row.get("hidden_at")
            who = row.get("hidden_by") or ""
            hidden_line = f"Hidden {format_date(when)} {who}".strip()
            place = location_label((locations or {}).get(row.get("person_id")))
            if place:
                hidden_line = f"{hidden_line} · {place}"
            st.caption(hidden_line)
        with right:
            if st.button("Unhide", key=f"unhide-{row['person_key']}", width="stretch"):
                with get_engine().begin() as conn:
                    unhide_person(conn, row["person_key"])
                st.rerun()
    render_lapsed_series(user_name, desk)


def _prospect_row(row: dict, desk: Desk | None, user_name: str, on: date, study_index=None) -> None:
    key = row.get("person_key") or row.get("name")
    title = row.get("title") or ""
    label = f"{row.get('name') or 'Unnamed'} · {row.get('company') or 'No company'}"
    if title:
        label = f"{label} · {title}"
    st.markdown(label)
    st.caption(prospect_caption(row))
    add, inspect, hide = st.columns(3)
    with add:
        if st.button("Add to Contact now", key=f"add-{key}", width="stretch", disabled=desk is None):
            _add(row, desk, user_name, on)
    with inspect:
        if st.button("Inspect", key=f"inspect-{key}", width="stretch"):
            st.session_state.inspect_key = key
            st.rerun()
    with hide:
        if st.button("Hide", key=f"hide-{key}", width="stretch"):
            with get_engine().begin() as conn:
                hide_person(conn, row, founder_name_safe(user_name))
            st.rerun()
    if st.session_state.get("inspect_key") == key:
        _inspect(row, study_index)


def _inspect(row: dict, study_index) -> None:
    """Read-only. Does not start the person."""
    from lead_desk.g3_view import render_study_panel
    from lead_desk.study_panel import facts_for_series

    render_study_panel(facts_for_series(study_index, row.get("series_id")), f"inspect-{row.get('person_key')}")
    if st.button("Close", key=f"inspect-close-{row.get('person_key')}", width="stretch"):
        st.session_state.inspect_key = None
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


def render_lapsed_series(user_name: str, desk: Desk | None) -> None:
    """Auto-lapsed series. Add and Restore run only when a button is clicked."""
    st.subheader("Lapsed series")
    st.caption(
        f"Series more than {AUTO_LAPSE_DAYS} days past the expected next edition. "
        "Restore ends that auto-lapse. Add starts a person only when you click."
    )
    notice = st.session_state.pop("lapsed_notice", None)
    if notice:
        st.success(notice)
    query = st.text_input("Search firm or series", key="lapsed_query")
    on = london_today()
    with get_engine().connect() as conn:
        found = lapsed_series(load_desk(conn), on, query or "")
    st.caption(f"{len(found)} series.")
    if not found:
        st.caption("No lapsed series.")
        return
    for row in found:
        st.markdown(f"**{row['firm'] or 'No firm'} · {row['series']}**")
        overdue = "unknown" if row["days_overdue"] is None else f"{row['days_overdue']} days overdue"
        st.caption(f"Last edition {row['last_edition_text']} · Expected {row['next_text']} · {overdue}")
        if st.button("Restore series", key=f"lapsed-restore-{row['drop_id']}", width="stretch"):
            _restore(row)
        with st.expander(f"People on {row['series']}"):
            if not row["people"]:
                st.caption("No people on this series.")
            for person in row["people"]:
                left, right = st.columns([3, 2])
                with left:
                    title = f" · {person['title']}" if person.get("title") else ""
                    st.markdown(f"{person['name']}{title}")
                    place = person.get("location_label") or ""
                    role = person.get("role") or ""
                    st.caption(" · ".join(bit for bit in (role, place) if bit))
                with right:
                    if st.button(
                        "Add to Contact now",
                        key=f"lapsed-add-{row['series_id']}-{person.get('person_id')}",
                        width="stretch",
                        disabled=desk is None,
                    ):
                        _add_from_archive(person, desk, user_name, on)


def _restore(row: dict) -> None:
    user = st.session_state.get("user") or {"email": "", "name": "Lead Desk"}
    with get_engine().begin() as conn:
        restore_entity(conn, user, int(row["drop_id"]))
    st.session_state.lapsed_notice = f"Restored {row['series']}"
    st.rerun()


def _add_from_archive(person: dict, desk: Desk, user_name: str, on: date) -> None:
    try:
        with get_engine().begin() as conn:
            add_person_to_contact_now(conn, desk, person, on, founder_name_safe(user_name))
    except StartRefused as exc:
        st.error(str(exc))
        return
    name = person.get("name") or "This person"
    st.session_state.lapsed_notice = f"Added {name} to Contact now"
    st.rerun()
