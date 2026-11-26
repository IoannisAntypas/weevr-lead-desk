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
from lead_desk.outreach_view import render_ab_results, render_outreach
from lead_desk.quality_view import render_quality
from lead_desk.views import render_archive, render_audit, render_exports, render_leads, render_people, render_pipeline, render_today

MAIN_VIEWS = ["Outreach", "Pipeline", "Research"]
MORE_VIEWS = ["Today", "People", "Archive", "Exports", "Audit", "Quality", "Results"]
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
    st.session_state.setdefault("view", "Outreach")
    st.session_state.setdefault("outreach_firm", "All")
    st.session_state.setdefault("outreach_tier", "All")
    st.session_state.setdefault("outreach_stage", "All")
    st.session_state.setdefault("outreach_owner", "All")
    st.session_state.setdefault("outreach_query", "")
    st.session_state.setdefault("pipe_stage", "New")
    st.session_state.setdefault("people_firm", "All")
    st.session_state.setdefault("people_query", "")
    st.session_state.setdefault("people_multi", False)
    st.session_state.setdefault("archive_kind", "All")
    st.session_state.setdefault("archive_reason", "All")


def _style() -> None:
    st.markdown(
        """
        <style>
        .block-container {padding-top: 0.6rem; padding-bottom: 2rem;}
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
    view = st.session_state.get("view") or "Outreach"
    if view not in MAIN_VIEWS + MORE_VIEWS:
        view = "Outreach"
        st.session_state.view = view
    if "main_nav" not in st.session_state:
        st.session_state.main_nav = view if view in MAIN_VIEWS else None
    nav, more = st.columns([5, 1.1])
    with nav:
        picked = st.segmented_control(
            "Section",
            options=MAIN_VIEWS,
            key="main_nav",
            required=False,
            format_func=lambda name: {
                "Outreach": "Outreach",
                "Pipeline": "Pipeline",
                "Research": f"Research ({len(live)})",
            }[name],
            label_visibility="collapsed",
            width="stretch",
        )
    with more:
        with st.popover("More", width="stretch"):
            if st.button("Today", key="more-today", width="stretch"):
                st.session_state.pending_nav = "Today"
                st.rerun()
            if st.button(f"People ({people_count})", key="more-people", width="stretch"):
                st.session_state.pending_nav = "People"
                st.rerun()
            if st.button(f"Archive ({archive_count})", key="more-archive", width="stretch"):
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
    if picked in MAIN_VIEWS and picked != view:
        st.session_state.view = picked
        st.rerun()
    view = st.session_state.get("view") or "Outreach"
    more_labels = {
        "Today": "Today",
        "People": "People",
        "Archive": "Archive",
        "Exports": "Exports & runs",
        "Audit": "Audit",
        "Quality": "Data quality",
        "Results": "A/B results",
    }
    if view in more_labels:
        st.caption(more_labels[view])
    if not model["leads"]:
        st.info(
            "No Study Radar data yet. On a machine that can reach Postgres, run "
            "`python -m sync.upsert path/to/radar.db` or `python scripts/seed_sample.py`."
        )
    if view == "Outreach":
        render_outreach(model)
    elif view == "Pipeline":
        render_pipeline(model)
    elif view == "Research":
        render_leads(model)
    elif view == "Today":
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
    else:
        render_exports(model)
