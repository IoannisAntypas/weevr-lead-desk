"""Login gate and the page shell."""

from __future__ import annotations

import time

import streamlit as st

from lead_desk.auth import authenticate, session_is_expired
from lead_desk.actions import materialize_auto_lapses
from lead_desk.db import get_engine
from lead_desk.model import build_model, live_leads
from lead_desk.queries import load_desk
from lead_desk.urls import lookup_setting
from lead_desk.g2_engine import Desk
from lead_desk.g2_store import load_g2_desk, save_g2_desk
from lead_desk.g3_view import (
    founder_name_safe,
    preview_nudge,
    render_how_we_work,
    render_pilot_page,
    render_pipeline_page,
    render_sunday_page,
    render_today_page,
)
from lead_desk.logic import london_today
from lead_desk.outreach_view import render_ab_results, render_outreach
from lead_desk.quality_view import render_quality
from lead_desk.prospects_view import render_hidden_archive, render_prospects
from lead_desk.views import (
    render_archive,
    render_audit,
    render_exports,
    render_leads,
    render_people,
    render_pipeline,
    render_today,
)

MAIN_VIEWS = ["Prospects", "Today", "Pipeline", "Hidden"]
MORE_VIEWS = [
    "Research",
    "Outreach",
    "Desk pipeline",
    "Radar today",
    "People",
    "Pilot",
    "Archive",
    "Exports",
    "Audit",
    "Quality",
    "Results",
    "How we work",
    "Sunday draft",
]
NAV_LABELS = {
    "Prospects": "Prospects",
    "Today": "Contact now",
    "Pipeline": "Pipeline",
    "Hidden": "Archive",
}
VIEW_ALIASES = {"Leads": "Research"}


def _users() -> list[dict]:
    raw = list(st.secrets.get("users", []))
    users = []
    for item in raw:
        users.append(
            {
                "email": str(item["email"]),
                "name": str(item.get("name") or item["email"]),
                "password_hash": str(item["password_hash"]),
                "role": str(item.get("role") or "sales"),
            }
        )
    return users


def _timeout_minutes() -> int:
    raw = lookup_setting(["session_timeout_minutes", "SESSION_TIMEOUT_MINUTES"]) or "120"
    try:
        return int(raw)
    except ValueError:
        return 120


def _login(users: list[dict]) -> None:
    st.markdown("# Weevr Lead Desk")
    st.caption("Private desk for Study Radar leads. Work details only.")
    if st.session_state.get("timeout_message"):
        st.warning("Your session timed out. Sign in again.")
    if not users:
        st.error("No users are configured. Add a [[users]] table to secrets. See .streamlit/secrets.toml.example.")
        return
    with st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary")
    if not submitted:
        return
    email_text = (email or "").strip()
    password_text = password or ""
    if not email_text or not password_text:
        st.warning("Enter your email and password.")
        return
    user = authenticate(email_text, password_text, users)
    if user is None:
        st.error("Email or password is incorrect.")
        return
    st.session_state.user = user
    st.session_state.last_seen = time.time()
    st.session_state.timeout_message = False
    st.rerun()


def _guard(users: list[dict]) -> dict | None:
    user = st.session_state.get("user")
    if not user:
        _login(users)
        return None
    now = time.time()
    if session_is_expired(st.session_state.get("last_seen", now), now, _timeout_minutes()):
        for key in ("user", "last_seen"):
            st.session_state.pop(key, None)
        st.session_state.timeout_message = True
        st.rerun()
    st.session_state.last_seen = now
    return user


def _init_filters() -> None:
    requested = st.query_params.get("view")
    if requested:
        requested = VIEW_ALIASES.get(requested, requested)
    known = set(MAIN_VIEWS + MORE_VIEWS)
    if requested in known and "view" not in st.session_state:
        st.session_state.view = requested
    lead = st.query_params.get("lead")
    if lead and "selected_series_id" not in st.session_state:
        try:
            st.session_state.selected_series_id = int(lead)
        except ValueError:
            pass
    st.session_state.setdefault("firm", "All")
    st.session_state.setdefault("tier", "All")
    st.session_state.setdefault("practice", "All")
    st.session_state.setdefault("region", "All")
    st.session_state.setdefault("status", "All")
    st.session_state.setdefault("business", "Weevr")
    st.session_state.setdefault("query", "")
    st.session_state.setdefault("all_cols", False)
    st.session_state.setdefault("view", "Prospects")
    st.session_state.setdefault("outreach_firm", "All")
    st.session_state.setdefault("outreach_tier", "All")
    st.session_state.setdefault("outreach_stage", "All")
    st.session_state.setdefault("outreach_owner", "All")
    st.session_state.setdefault("outreach_query", "")
    st.session_state.setdefault("pipe_stage", "New")
    st.session_state.setdefault("people_firm", "All")
    st.session_state.setdefault("people_location", "All")
    st.session_state.setdefault("people_query", "")
    st.session_state.setdefault("prospects_location", "All")
    st.session_state.setdefault("research_location", "All")
    st.session_state.setdefault("outreach_location", "All")
    st.session_state.setdefault("desk_location", "All")
    st.session_state.setdefault("g3-pipe-location", "All")
    st.session_state.setdefault("people_multi", False)
    st.session_state.setdefault("archive_kind", "All")
    st.session_state.setdefault("archive_reason", "All")


def _style() -> None:
    # Streamlit's toolbar is 3.75rem tall and paints over the page. The
    # signed-in row keeps a 0.6rem gap, below that bar. The login page does not.
    top = "calc(3.75rem + 0.6rem)" if st.session_state.get("user") else "0.6rem"
    st.markdown(
        f"""
        <style>
        .block-container {{padding-top: {top}; padding-bottom: 2rem;}}
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    _style()
    users = _users()
    st.session_state.users = users
    user = _guard(users)
    if user is None:
        return
    _init_filters()
    engine = get_engine()
    with engine.begin() as conn:
        materialize_auto_lapses(conn)
    with engine.connect() as conn:
        model = build_model(load_desk(conn))
    live = live_leads(model)
    people_count = len(model["people"])
    archive_count = sum(1 for row in model["drops"] if row["active"])
    role = (user.get("role") or "sales").capitalize()
    title, who, refresh, leave = st.columns([3.2, 1.6, 0.8, 0.8], vertical_alignment="center")
    with title:
        st.markdown("### Weevr Lead Desk")
    with who:
        st.caption(f"{user['name']} · {role}")
    with refresh:
        if st.button("Refresh", width="stretch"):
            for key in list(st.session_state.keys()):
                if str(key).startswith("edit-") or str(key).startswith("card-live-"):
                    del st.session_state[key]
            st.rerun()
    with leave:
        if st.button("Log out", width="stretch"):
            for key in ("user", "last_seen"):
                st.session_state.pop(key, None)
            st.rerun()
    pending = st.session_state.pop("pending_nav", None)
    if pending in MAIN_VIEWS + MORE_VIEWS:
        st.session_state.view = pending
        st.session_state.main_nav = pending if pending in MAIN_VIEWS else None
    view = st.session_state.get("view") or "Prospects"
    if view not in MAIN_VIEWS + MORE_VIEWS:
        view = "Prospects"
        st.session_state.view = view
    if st.session_state.get("main_nav") not in MAIN_VIEWS:
        st.session_state.main_nav = view if view in MAIN_VIEWS else None
    nav, more = st.columns([5, 1.1])
    with nav:
        picked = st.segmented_control(
            "Section",
            options=MAIN_VIEWS,
            key="main_nav",
            required=False,
            format_func=lambda name: NAV_LABELS[name],
            label_visibility="collapsed",
            width="stretch",
        )
    with more:
        with st.popover("More", width="stretch"):
            if st.button(f"Research ({len(live)})", key="more-research", width="stretch"):
                st.session_state.pending_nav = "Research"
                st.rerun()
            if st.button("Outreach", key="more-outreach", width="stretch"):
                st.session_state.pending_nav = "Outreach"
                st.rerun()
            if st.button("Desk pipeline", key="more-desk-pipeline", width="stretch"):
                st.session_state.pending_nav = "Desk pipeline"
                st.rerun()
            if st.button("Radar today", key="more-radar-today", width="stretch"):
                st.session_state.pending_nav = "Radar today"
                st.rerun()
            if st.button(f"People ({people_count})", key="more-people", width="stretch"):
                st.session_state.pending_nav = "People"
                st.rerun()
            if st.button("Pilot", key="more-pilot", width="stretch"):
                st.session_state.pending_nav = "Pilot"
                st.rerun()
            if st.button(f"Series archive ({archive_count})", key="more-archive", width="stretch"):
                st.session_state.pending_nav = "Archive"
                st.rerun()
            if st.button("Exports & runs", key="more-exports", width="stretch"):
                st.session_state.pending_nav = "Exports"
                st.rerun()
            if st.button("Audit", key="more-audit", width="stretch"):
                st.session_state.pending_nav = "Audit"
                st.rerun()
            if st.button("Data quality", key="more-quality", width="stretch"):
                st.session_state.pending_nav = "Quality"
                st.rerun()
            if st.button("A/B results", key="more-results", width="stretch"):
                st.session_state.pending_nav = "Results"
                st.rerun()
            if st.button("How we work", key="more-how", width="stretch"):
                st.session_state.pending_nav = "How we work"
                st.rerun()
            if st.button("Sunday draft", key="more-sunday", width="stretch"):
                st.session_state.pending_nav = "Sunday draft"
                st.rerun()
    if picked in MAIN_VIEWS and picked != view:
        st.session_state.view = picked
        st.rerun()
    view = st.session_state.get("view") or "Prospects"
    more_labels = {
        "Research": "Research",
        "Outreach": "Outreach",
        "Desk pipeline": "Desk pipeline",
        "Radar today": "Radar today",
        "People": "People",
        "Pilot": "Pilot",
        "Archive": "Series archive",
        "Exports": "Exports & runs",
        "Audit": "Audit",
        "Quality": "Data quality",
        "Results": "A/B results",
        "How we work": "How we work",
        "Sunday draft": "Sunday draft",
    }
    if view in more_labels:
        st.caption(more_labels[view])
    if not model["leads"]:
        st.info(
            "No Study Radar data yet. On a machine that can reach Postgres, run "
            "`python -m sync.upsert path/to/radar.db` or `python scripts/seed_sample.py`."
        )
    g2_desk, g2_error = _g2_desk(engine)
    user_name = (user.get("name") or "").strip()

    def _save_g2() -> None:
        if g2_desk is None:
            return
        with engine.begin() as conn:
            save_g2_desk(conn, g2_desk)

    if g2_desk is not None and view in ("Today", "Pipeline", "Pilot"):
        if g2_desk.advance(london_today(), by=founder_name_safe(user_name) or "Lead Desk"):
            _save_g2()

    _show_view(view, model, g2_desk, g2_error, user_name, _save_g2)


def _show_view(view, model, g2_desk, g2_error, user_name, save) -> None:
    """One page per view. Prospects and Archive do not fall through to Exports."""
    today = london_today()
    study_index = _study_index(model)
    locations = model.get("locations") or {}
    if view == "Prospects":
        render_prospects(model.get("contact_people") or [], g2_desk, user_name, today, study_index)
    elif view == "Hidden":
        render_hidden_archive(user_name, g2_desk, locations)
    elif view in ("Today", "Pipeline", "Pilot") and g2_error:
        st.error("Task cards could not be loaded. Nothing was written. " + g2_error)
    elif view == "Today" and g2_desk is not None:
        render_today_page(g2_desk, user_name, today, save, study_index, _prepared_for(g2_desk), locations)
        st.caption(preview_nudge(g2_desk, user_name, today))
        st.caption("Nudge preview only. Not scheduled and not sent.")
    elif view == "Pipeline" and g2_desk is not None:
        render_pipeline_page(g2_desk, user_name, locations)
    elif view == "Pilot" and g2_desk is not None:
        render_pilot_page(g2_desk)
    elif view == "How we work":
        render_how_we_work()
    elif view == "Sunday draft":
        render_sunday_page([])
    elif view == "Outreach":
        render_outreach(model)
    elif view == "Desk pipeline":
        render_pipeline(model)
    elif view == "Research":
        render_leads(model)
    elif view == "Radar today":
        render_today(model)
    elif view == "People":
        render_people(model)
    elif view == "Archive":
        render_archive(model)
    elif view == "Audit":
        render_audit()
    elif view == "Quality":
        render_quality(model)
    elif view == "Results":
        render_ab_results(model)
    elif view == "Exports":
        render_exports(model)


def _study_index(model: dict) -> dict:
    from lead_desk.study_panel import study_index_from_model

    return study_index_from_model(model)


def _prepared_for(desk: Desk) -> dict:
    from lead_desk.db import get_engine
    from lead_desk.people_list import person_key_text
    from lead_desk.prepared import load_prepared

    keys = [person_key_text(prospect.name, prospect.company_id) for prospect in desk.prospects]
    with get_engine().connect() as conn:
        return load_prepared(conn, keys)


def _g2_desk(engine) -> tuple[Desk | None, str | None]:
    """Load the six new tables. A failure is shown; it is not an empty day."""
    try:
        with engine.connect() as conn:
            return load_g2_desk(conn), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"
