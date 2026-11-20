"""Outreach queue, the home screen."""

from __future__ import annotations

import json
from datetime import date, timedelta

import streamlit as st

from lead_desk.actions import apply_outreach_touch, clear_snooze, save_linkedin_draft, snooze_outreach
from lead_desk.db import get_engine, recycle_engine
from lead_desk.logic import CONTACT_STAGES, format_date, linkedin_href, london_today, stage_label
from lead_desk.queue import (
    build_queue,
    compact_hook,
    default_open_key,
    filter_cards,
    followups_due,
    is_snoozed,
    next_step_line,
    other_actions,
    primary_action,
    row_label,
)


def _user() -> dict:
    return st.session_state["user"]


def _identity(card: dict) -> dict:
    return {
        "company_id": card["company_id"],
        "person_name": card["name"],
        "chosen_contact_id": card["chosen_contact_id"],
        "fallback_contact_id": card["fallback_contact_id"],
        "hook_series_id": card["hook_series_id"],
    }


def _live(card: dict) -> dict:
    overlay = st.session_state.get(f"card-live-{card['key']}") or {}
    merged = dict(card)
    merged.update(overlay)
    return merged


def _remember(card: dict, **fields) -> None:
    current = dict(st.session_state.get(f"card-live-{card['key']}") or {})
    current.update(fields)
    st.session_state[f"card-live-{card['key']}"] = current


def _persist_draft(conn, card: dict, text: str) -> None:
    if card["draft_source"] == "edit":
        if text == (card["draft"] or ""):
            return
    elif text == (card["radar_note"] or ""):
        return
    save_linkedin_draft(conn, _user(), draft=text, **_identity(card))
    _remember(card, draft=text, draft_source="edit")


def _copy_draft(text: str, key: str) -> None:
    payload = json.dumps(text or "").replace("<", "\\u003c")
    element_id = "copy-" + "".join(ch if ch.isalnum() else "-" for ch in key)
    st.html(
        f"""
        <button type="button" id="{element_id}"
          style="height:2.4rem;padding:0 0.9rem;border-radius:0.5rem;border:1px solid #0F5C5A;background:#F6F3EE;color:#1F1A17;font-weight:600;cursor:pointer;">
          Copy draft
        </button>
        <script>
          const button = document.getElementById("{element_id}");
          const draft = {payload};
          button.addEventListener("click", function () {{
            navigator.clipboard.writeText(draft);
          }});
        </script>
        """,
        unsafe_allow_javascript=True,
        width="content",
    )


def _wrote() -> None:
    recycle_engine()
    st.session_state.audit_nonce = int(st.session_state.get("audit_nonce") or 0) + 1


def _apply(card: dict, touch: str, draft_text: str, today: date, business: str) -> None:
    view = _live(card)
    with get_engine().begin() as conn:
        _persist_draft(conn, view, draft_text or "")
        after = apply_outreach_touch(
            conn,
            _user(),
            touch,
            series_ids=list(view["series_ids"]),
            company_name=view["company_name"],
            business=business,
            today=today,
            **_identity(view),
        )
    _remember(
        card,
        stage=after["contact_stage"],
        next_action=after["next_action"],
        next_action_at=after["next_action_at"],
        li_sent_at=after["li_sent_at"],
        snooze_until=after.get("snooze_until"),
        draft_source="edit" if (draft_text or "") != (card.get("radar_note") or "") else card.get("draft_source"),
        draft=draft_text or "",
    )
    _wrote()
    st.rerun(scope="fragment")


def _clear_filters() -> None:
    if not st.session_state.pop("clear_outreach_filters", False):
        return
    for key, value in (
        ("outreach_firm", "All"),
        ("outreach_tier", "All"),
        ("outreach_stage", "All"),
        ("outreach_owner", "All"),
        ("outreach_query", ""),
        ("outreach_focus", None),
    ):
        st.session_state[key] = value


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
    hidden = sum(
        1
        for key in ("outreach_firm", "outreach_tier", "outreach_owner")
        if st.session_state.get(key, "All") not in ("All", None)
    )
    left, mid, right = st.columns([3, 1.3, 1.1])
    with left:
        query = st.text_input("Search", placeholder="Name, firm, series, finding", key="outreach_query")
    with mid:
        stage = st.selectbox(
            "Stage",
            stages,
            key="outreach_stage",
            format_func=lambda value: "All stages" if value == "All" else stage_label(value),
        )
    with right:
        business = st.selectbox("Business", ["Weevr", "Arachne"], key="business")
    with st.expander(f"Filters ({hidden})" if hidden else "Filters"):
        firm_col, tier_col, owner_col = st.columns(3)
        with firm_col:
            firm = st.selectbox("Firm", firms, key="outreach_firm")
        with tier_col:
            tier = st.selectbox("Tier", tiers, key="outreach_tier")
        with owner_col:
            owner = st.selectbox("Owner", owners, key="outreach_owner")
    return {"firm": firm, "tier": tier, "stage": stage, "owner": owner, "query": query, "business": business}


@st.fragment
def _open_card(card: dict, today: date) -> None:
    business = st.session_state.get("business") or "Weevr"
    view = _live(card)
    with st.container(border=True):
        st.subheader(view["name"] or "Unnamed")
        st.badge(stage_label(view["stage"]), color="primary")
        title = view["title"] or "No title"
        st.caption(f"{view['firm']} · {title}")
        st.markdown(f"**Next:** {next_step_line(view, london_today())}")
        st.markdown(compact_hook(view))
        draft_key = f"draft-{card['key']}"
        if draft_key not in st.session_state:
            st.session_state[draft_key] = view.get("draft") or ""
        draft_text = st.session_state.get(draft_key) or ""
        if view.get("draft_source") == "none" and not draft_text.strip():
            st.caption("No draft yet. Type a note and save it. Drafts will also show up here once Study Radar writes them.")
        draft_text = st.text_area("LinkedIn draft", key=draft_key, height=68, label_visibility="collapsed")
        meta = st.container(horizontal=True, vertical_alignment="center", width="content")
        with meta:
            st.caption(f"{len(draft_text or '')} characters")
            if st.button("Save draft", key=f"save-{card['key']}"):
                with get_engine().begin() as conn:
                    _persist_draft(conn, view, draft_text or "")
                _wrote()
                st.rerun(scope="fragment")
        actions = st.container(horizontal=True, vertical_alignment="center")
        with actions:
            _copy_draft(draft_text or "", card["key"])
            href = linkedin_href(view.get("linkedin_url"))
            if href:
                st.link_button("Open LinkedIn", href)
            else:
                st.caption("No LinkedIn URL")
            primary = primary_action(view["stage"])
            if primary and st.button(primary[1], key=f"{primary[0]}-{card['key']}", type="primary", help=primary[2]):
                _apply(card, primary[0], draft_text or "", today, business)
        extras = other_actions(view["stage"])
        if extras:
            more = st.container(horizontal=True)
            with more:
                for touch, label, hint in extras:
                    if st.button(label, key=f"{touch}-{card['key']}", help=hint):
                        _apply(card, touch, draft_text or "", today, business)
        with st.popover("More actions"):
            until = st.date_input(
                "Snooze until",
                value=today + timedelta(days=14),
                key=f"snooze-{card['key']}",
                format="YYYY-MM-DD",
            )
            if st.button("Snooze", key=f"do-snooze-{card['key']}"):
                with get_engine().begin() as conn:
                    after = snooze_outreach(conn, _user(), until=until, **_identity(card))
                _remember(
                    card,
                    snooze_until=after["snooze_until"],
                    next_action=after["next_action"],
                    next_action_at=after["next_action_at"],
                )
                _wrote()
                st.rerun(scope="fragment")
            if is_snoozed(view, today) and st.button("Clear snooze", key=f"clear-{card['key']}"):
                with get_engine().begin() as conn:
                    clear_snooze(
                        conn,
                        _user(),
                        company_id=card["company_id"],
                        person_name=card["name"],
                        hook_series_id=card["hook_series_id"],
                    )
                _remember(card, snooze_until=None, next_action=None, next_action_at=None)
                _wrote()
                st.rerun(scope="fragment")
            if st.button("Drop…", key=f"drop-card-{card['key']}"):
                from lead_desk.views import drop_dialog

                drop_dialog("series", card["hook_series_id"], f"{card['firm']} · {card['hook_series']}")
            if st.button("Open in Research", key=f"open-{card['key']}"):
                st.session_state.selected_series_id = card["hook_series_id"]
                st.session_state.pending_nav = "Research"
                st.rerun()
        with st.expander("Details"):
            st.markdown(f"**Why this person:** {view['why']}")
            if view.get("fallback_label"):
                st.markdown(f"**Fallback:** {view['fallback_label']}")
            else:
                st.caption("No fallback contact on these series.")
            st.caption(view.get("window_text") or "")
            if view.get("also_on"):
                st.caption("Also on: " + "; ".join(view["also_on"]))
            status = (view.get("status") or "").lower()
            if status and status != "current":
                st.caption("Found by web search; confirm on LinkedIn first.")
            if view.get("lock_until") and today <= view["lock_until"]:
                st.warning(f"Locked until {format_date(view['lock_until'])}.")
            if view.get("li_sent_at"):
                st.caption(f"LinkedIn sent {format_date(view['li_sent_at'])}.")


def _counts(cards: list[dict], due: list[dict], needs: list, today: date) -> None:
    snoozed = [card for card in cards if is_snoozed(card, today)]
    focus = st.session_state.get("outreach_focus")
    row = st.container(horizontal=True, vertical_alignment="center")
    with row:
        st.caption(f"{len(cards)} in queue")
        if due and st.button(f"{len(due)} follow-ups due", key="focus-due"):
            st.session_state.outreach_focus = None if focus == "due" else "due"
            st.rerun()
        if needs and st.button(f"{len(needs)} need a contact", key="focus-needs"):
            st.session_state.show_needs = not st.session_state.get("show_needs")
            st.rerun()
        if snoozed and st.button(f"{len(snoozed)} snoozed", key="focus-snoozed"):
            st.session_state.outreach_focus = None if focus == "snoozed" else "snoozed"
            st.rerun()
        if focus and st.button("Clear", key="clear-focus"):
            st.session_state.outreach_focus = None
            st.rerun()


def render_outreach(model: dict) -> None:
    _clear_filters()
    for key in list(st.session_state):
        if str(key).startswith("card-live-"):
            del st.session_state[key]
    business = st.session_state.get("business") or "Weevr"
    built = build_queue(model, business)
    filters = _filters(built["cards"])
    if filters["business"] != business:
        built = build_queue(model, filters["business"])
    cards = filter_cards(built["cards"], **{key: filters[key] for key in ("firm", "tier", "stage", "owner", "query")})
    today = built["today"]
    due = followups_due(cards, today)
    _counts(cards, due, built["needs_contact"], today)
    focus = st.session_state.get("outreach_focus")
    if focus == "due":
        cards = due
    elif focus == "snoozed":
        cards = [card for card in cards if is_snoozed(card, today)]
    if not cards:
        st.info("No one matches these filters.")
        if st.button("Clear filters"):
            st.session_state.clear_outreach_filters = True
            st.rerun()
    else:
        open_key = st.session_state.get("open_card")
        if open_key not in {card["key"] for card in cards}:
            open_key = default_open_key(cards)
            st.session_state.open_card = open_key
        # The open card stays at the top so choosing another row does not
        # shove it down the page. Streamlit still reruns the script, which
        # scrolls to the top; there is no supported way to keep the scroll offset.
        open_card = next(card for card in cards if card["key"] == open_key)
        _open_card(open_card, today)
        for card in cards:
            if card["key"] == open_key:
                continue
            if st.button(row_label(card, london_today()), key=f"row-{card['key']}", width="stretch"):
                st.session_state.open_card = card["key"]
                st.rerun()
    needs = built["needs_contact"]
    if needs:
        with st.expander(f"Needs a contact ({len(needs)})", expanded=bool(st.session_state.get("show_needs"))):
            st.caption("Active series with nobody in groups A to D.")
            for lead in needs:
                st.markdown(f"**{lead['company']} · {lead['name']}** · {lead['urgency']['label']}")
