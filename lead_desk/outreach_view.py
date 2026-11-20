"""Outreach queue, the home screen."""

from __future__ import annotations

import html
import json
from datetime import date, timedelta

import streamlit as st
import streamlit.components.v1 as components

from lead_desk.actions import apply_outreach_touch, clear_snooze, save_linkedin_draft, snooze_outreach
from lead_desk.db import get_engine
from lead_desk.logic import CONTACT_STAGES, format_date, linkedin_href, stage_label
from lead_desk.queue import build_queue, filter_cards, followups_due, is_snoozed, next_step_text

TOUCHES = (
    ("linkedin_sent", "Mark LinkedIn sent", "primary"),
    ("connected", "Connected", "secondary"),
    ("followed_up", "Followed up", "secondary"),
    ("replied", "Replied", "secondary"),
    ("meeting", "Meeting", "secondary"),
)


def _user() -> dict:
    return st.session_state["user"]


def _ladder(stage: int) -> str:
    parts = []
    for index, label in enumerate(CONTACT_STAGES):
        if index == stage:
            style = "border:1px solid #0F5C5A;background:#E7F0EF;color:#1F1A17;font-weight:650;"
        elif index < stage:
            style = "border:1px solid #E7E1D6;background:#F6F3EE;color:#1F1A17;"
        else:
            style = "border:1px solid #E7E1D6;background:transparent;color:#8a8178;"
        parts.append(
            f'<span style="display:inline-block;margin:0 6px 6px 0;padding:3px 10px;border-radius:999px;{style}">'
            f"{index} {html.escape(label)}</span>"
        )
    return "".join(parts)


def _linkedin_link(url: str | None) -> None:
    href = linkedin_href(url)
    if not href:
        st.caption("No LinkedIn URL")
        return
    safe = html.escape(href, quote=True)
    st.markdown(
        f'<a href="{safe}" target="_blank" rel="noopener noreferrer" '
        'style="display:inline-block;padding:0.4rem 0.9rem;border-radius:8px;'
        'background:#0F5C5A;color:#ffffff;text-decoration:none;font-weight:600;">LinkedIn</a>',
        unsafe_allow_html=True,
    )


def _copy_button(text: str) -> None:
    payload = json.dumps(text).replace("<", "\\u003c")
    components.html(
        f"""
        <button id="copy" style="padding:6px 12px;border-radius:8px;border:1px solid #0F5C5A;background:#fffdf9;color:#0F5C5A;font-weight:600;cursor:pointer;">
          Copy
        </button>
        <script>
        const text = {payload};
        const btn = document.getElementById("copy");
        btn.onclick = () => navigator.clipboard.writeText(text).then(() => {{ btn.textContent = "Copied"; }});
        </script>
        """,
        height=46,
    )


def _identity(card: dict) -> dict:
    return {
        "company_id": card["company_id"],
        "person_name": card["name"],
        "chosen_contact_id": card["chosen_contact_id"],
        "fallback_contact_id": card["fallback_contact_id"],
        "hook_series_id": card["hook_series_id"],
    }


def _persist_draft(conn, card: dict, text: str) -> None:
    if card["draft_source"] == "edit":
        if text == (card["draft"] or ""):
            return
    elif text == (card["radar_note"] or ""):
        return
    save_linkedin_draft(conn, _user(), draft=text, **_identity(card))


def _filters(cards: list[dict]) -> dict:
    firms = ["All", *sorted({card["firm"] for card in cards if card.get("firm")})]
    tiers = ["All", *sorted({card["tier_label"] for card in cards if card.get("tier_label")})]
    owners = ["All", "Unassigned"]
    for name in sorted({card["owner"] for card in cards if card.get("owner")}):
        if name not in owners:
            owners.append(name)
    for user in st.session_state.get("users") or []:
        if user.get("name") and user["name"] not in owners:
            owners.append(user["name"])
    stages = ["All", *[str(index) for index in range(len(CONTACT_STAGES))]]
    for key, options in (
        ("outreach_firm", firms),
        ("outreach_tier", tiers),
        ("outreach_stage", stages),
        ("outreach_owner", owners),
    ):
        if st.session_state.get(key, "All") not in options:
            st.session_state[key] = "All"
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        firm = st.selectbox("Firm", firms, key="outreach_firm")
    with c2:
        tier = st.selectbox("Tier", tiers, key="outreach_tier")
    with c3:
        stage = st.selectbox(
            "Stage",
            stages,
            key="outreach_stage",
            format_func=lambda value: "All" if value == "All" else stage_label(value),
        )
    with c4:
        owner = st.selectbox("Owner", owners, key="outreach_owner")
    d1, d2 = st.columns([3, 1])
    with d1:
        query = st.text_input("Search", placeholder="Name, firm, series, finding", key="outreach_query")
    with d2:
        business = st.selectbox("Business", ["Weevr", "Arachne"], key="business")
    return {"firm": firm, "tier": tier, "stage": stage, "owner": owner, "query": query, "business": business}


def _render_card(card: dict, today: date) -> None:
    with st.container(border=True):
        left, right = st.columns([4, 2])
        with left:
            st.subheader(card["name"] or "Unnamed")
            title = card["title"] or "No title"
            st.caption(f"{card['firm']} · {title}")
        with right:
            st.markdown(_ladder(card["stage"]), unsafe_allow_html=True)
        st.markdown(f"**Why this person:** {card['why']}")
        if card["fallback_label"]:
            st.markdown(f"**Fallback:** {card['fallback_label']}")
        else:
            st.caption("No fallback contact on these series.")
        status = (card.get("status") or "").lower()
        if status and status != "current":
            st.caption("Found by web search; confirm on LinkedIn first.")
        _linkedin_link(card.get("linkedin_url"))
        st.markdown(f"**Series:** {card['hook_series']}")
        st.markdown(f"**Hook:** {card['hook_text']}")
        st.caption(card["window_text"])
        if card["also_on"]:
            st.caption("Also on: " + "; ".join(card["also_on"]))
        step = next_step_text(card)
        urgency = card.get("urgency_label") or ""
        st.markdown(f"**Next step:** {step}" + (f" · {urgency}" if urgency else ""))
        if is_snoozed(card, today):
            st.caption(f"Snoozed until {format_date(card['snooze_until'])}.")
        if card.get("lock_until") and today <= card["lock_until"]:
            st.warning(f"Locked until {format_date(card['lock_until'])}.")
        else:
            st.caption("Free to contact.")
        if card.get("li_sent_at"):
            st.caption(f"LinkedIn sent {format_date(card['li_sent_at'])}.")
        draft_key = f"draft-{card['key']}"
        if draft_key not in st.session_state:
            st.session_state[draft_key] = card["draft"] or ""
        if card["draft_source"] == "none" and not (st.session_state.get(draft_key) or "").strip():
            st.info("No draft yet")
        draft_text = st.text_area("LinkedIn draft", key=draft_key, height=120)
        st.caption(f"{len(draft_text or '')} characters")
        _copy_button(draft_text or "")
        if st.button("Save draft", key=f"save-{card['key']}"):
            with get_engine().begin() as conn:
                _persist_draft(conn, card, draft_text or "")
            st.rerun()
        columns = st.columns(len(TOUCHES))
        for column, (touch, label, kind) in zip(columns, TOUCHES):
            with column:
                if st.button(label, key=f"{touch}-{card['key']}", type=kind):
                    with get_engine().begin() as conn:
                        _persist_draft(conn, card, draft_text or "")
                        apply_outreach_touch(
                            conn,
                            _user(),
                            touch,
                            series_ids=list(card["series_ids"]),
                            company_name=card["company_name"],
                            business=st.session_state.get("business") or "Weevr",
                            today=today,
                            **_identity(card),
                        )
                    st.rerun()
        snooze_col, drop_col, clear_col = st.columns(3)
        with snooze_col:
            until = st.date_input(
                "Snooze until",
                value=today + timedelta(days=14),
                key=f"snooze-{card['key']}",
                format="YYYY-MM-DD",
            )
            if st.button("Snooze", key=f"do-snooze-{card['key']}"):
                with get_engine().begin() as conn:
                    snooze_outreach(conn, _user(), until=until, **_identity(card))
                st.rerun()
        with drop_col:
            st.write("")
            st.write("")
            if st.button("Drop…", key=f"drop-card-{card['key']}"):
                from lead_desk.views import drop_dialog

                drop_dialog(
                    "series",
                    card["hook_series_id"],
                    f"{card['firm']} · {card['hook_series']}",
                )
        with clear_col:
            if is_snoozed(card, today) and st.button("Clear snooze", key=f"clear-{card['key']}"):
                with get_engine().begin() as conn:
                    clear_snooze(
                        conn,
                        _user(),
                        company_id=card["company_id"],
                        person_name=card["name"],
                        hook_series_id=card["hook_series_id"],
                    )
                st.rerun()
        if st.button("Open in Research", key=f"open-{card['key']}"):
            st.session_state.selected_series_id = card["hook_series_id"]
            st.session_state.pending_nav = "Research"
            st.rerun()


def render_outreach(model: dict) -> None:
    business = st.session_state.get("business") or "Weevr"
    built = build_queue(model, business)
    filters = _filters(built["cards"])
    if filters["business"] != business:
        built = build_queue(model, filters["business"])
    cards = filter_cards(built["cards"], **{key: filters[key] for key in ("firm", "tier", "stage", "owner", "query")})
    today = built["today"]
    due = followups_due(cards, today)
    snoozed = sum(1 for card in cards if is_snoozed(card, today))
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("In queue", len(cards))
    m2.metric("Follow-ups due", len(due))
    m3.metric("Needs a contact", len(built["needs_contact"]))
    m4.metric("Snoozed", snoozed)
    st.caption(
        "One card per person. The same person on several series stays on one card. "
        "The queue sorts by the next step, then by how soon the next edition is. "
        "A stage change logs the touch and moves the deal pipeline forward only."
    )
    if due:
        preview = "; ".join(f"{card['name']} ({next_step_text(card)})" for card in due[:8])
        extra = len(due) - 8
        if extra > 0:
            preview += f"; and {extra} more"
        st.info(f"Follow-ups due: {preview}")
    else:
        st.caption("No follow-ups due.")
    if not cards:
        st.info("No one matches these filters.")
    for card in cards:
        _render_card(card, today)
    needs = built["needs_contact"]
    if needs:
        with st.expander(f"Needs a contact ({len(needs)})"):
            st.caption("Active series with nobody in groups A to D. They stay off the queue.")
            for lead in needs:
                st.markdown(f"**{lead['company']} · {lead['name']}** · {lead['urgency']['label']}")
