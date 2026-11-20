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
from lead_desk.views import render_archive, render_exports, render_leads, render_people, render_pipeline, render_today

VIEWS = ["Today", "Leads", "Pipeline", "People", "Archive", "Exports"]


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
    user = authenticate(email, password, users)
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
    if requested in VIEWS and "view" not in st.session_state:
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
    st.session_state.setdefault("view", "Today")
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
        .block-container {padding-top: 1.3rem; padding-bottom: 3rem;}
        h1 {font-weight: 640; letter-spacing: -0.03em;}
        div[data-testid="stMetric"] {
            background: #fffdf9;
            border: 1px solid #e6dfd4;
            border-radius: 12px;
            padding: 0.55rem 0.75rem 0.2rem;
        }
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
    labels = {
        "Today": "Today",
        "Leads": f"Leads ({len(live)})",
        "Pipeline": "Pipeline",
        "People": f"People ({people_count})",
        "Archive": f"Archive ({archive_count})",
        "Exports": "Exports and runs",
    }
    title, who = st.columns([4, 1.4])
    with title:
        st.markdown("# Weevr Lead Desk")
        st.caption("Study Radar leads for Weevr and Arachne. Work details only. Edits save immediately for both of you.")
    with who:
        role = (user.get("role") or "sales").capitalize()
        st.markdown(f"**{user['name']}**")
        st.caption(role)
        left, right = st.columns(2)
        with left:
            if st.button("Refresh"):
                for key in list(st.session_state.keys()):
                    if str(key).startswith("edit-"):
                        del st.session_state[key]
                st.rerun()
        with right:
            if st.button("Log out"):
                for key in ("user", "last_seen"):
                    st.session_state.pop(key, None)
                st.rerun()
    view = st.segmented_control(
        "Section",
        options=VIEWS,
        key="view",
        format_func=lambda name: labels[name],
        label_visibility="collapsed",
        width="stretch",
    )
    if not model["leads"]:
        st.info(
            "No Study Radar data yet. On a machine that can reach Postgres, run "
            "`python -m sync.upsert path/to/radar.db` or `python scripts/seed_sample.py`."
        )
    view = view or "Today"
    if view == "Today":
        render_today(model)
    elif view == "Leads":
        render_leads(model)
    elif view == "Pipeline":
        render_pipeline(model)
    elif view == "People":
        render_people(model)
    elif view == "Archive":
        render_archive(model)
    else:
        render_exports(model)
