"""Outreach queue, the home screen."""

from __future__ import annotations

import json
from datetime import date, timedelta

import streamlit as st

from lint import lint_draft
from lead_desk.actions import apply_outreach_touch, clear_snooze, save_linkedin_draft, snooze_outreach
from lead_desk.db import get_engine, recycle_engine
from lead_desk.lint_badge import show_lint_badge
from lead_desk.location import LOCATION_OPTIONS
from lead_desk.logic import CONTACT_STAGES, format_date, linkedin_href, london_today, stage_label
from lead_desk.variants import (
    VARIANT_LABELS,
    assigned_text,
    choose_variant,
    existing_assignments,
    mark_link_sent,
    mark_variant_sent,
    draft_was_sent,
    planned_assignments,
    save_assignments,
    set_reply_outcome,
    summarize_results,
    variant_for,
    version_order,
)
from lead_desk.queue import (
    build_queue,
    compact_hook,
    default_open_key,
    dm_display_text,
    draft_blocks,
    filter_cards,
    is_do_not_send,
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


def _copy_draft(text: str, key: str, label: str = "Copy draft") -> None:
    payload = json.dumps(text or "").replace("<", "\\u003c")
    element_id = "copy-" + "".join(ch if ch.isalnum() else "-" for ch in key)
    st.html(
        f"""
        <button type="button" id="{element_id}"
          style="height:2.4rem;padding:0 0.9rem;border-radius:0.5rem;border:1px solid #0F5C5A;background:#F6F3EE;color:#1F1A17;font-weight:600;cursor:pointer;">
          {label}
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
        ("outreach_location", "All"),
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
        for key in ("outreach_firm", "outreach_tier", "outreach_owner", "outreach_location")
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
        firm_col, tier_col, owner_col, location_col = st.columns(4)
        with firm_col:
            firm = st.selectbox("Firm", firms, key="outreach_firm")
        with tier_col:
            tier = st.selectbox("Tier", tiers, key="outreach_tier")
        with owner_col:
            owner = st.selectbox("Owner", owners, key="outreach_owner")
        with location_col:
            location = st.selectbox("Location", list(LOCATION_OPTIONS), key="outreach_location")
    return {
        "firm": firm,
        "tier": tier,
        "stage": stage,
        "owner": owner,
        "location": location,
        "query": query,
        "business": business,
    }


def _attach_variants(cards: list[dict], model: dict) -> None:
    rows = list(model.get("variants") or [])
    planned = planned_assignments(cards, existing_assignments(rows))
    user = st.session_state.get("user")
    if planned and user:
        with get_engine().begin() as conn:
            save_assignments(conn, user, planned)
        for item in planned:
            rows.append(
                {
                    "company_id": item["company_id"],
                    "name_key": item["name_key"],
                    "series_id": item["series_id"],
                    "opp_id": item.get("opp_id"),
                    "variant_assigned": item["variant_assigned"],
                    "variant_choice": None,
                    "variant_sent": None,
                    "draft_text_sent": None,
                    "reply_outcome": "none",
                    "reply_at": None,
                    "link_sent_at": None,
                }
            )
        model["variants"] = rows
    for card in cards:
        for draft in card.get("weevr_drafts") or []:
            row = variant_for(rows, card.get("company_id"), card.get("name_key"), draft.get("series_id"))
            if not row:
                continue
            draft["variant_assigned"] = row.get("variant_assigned")
            draft["variant_choice"] = row.get("variant_choice")
            draft["variant_sent"] = row.get("variant_sent")
            draft["draft_text_sent"] = row.get("draft_text_sent")
            draft["reply_outcome"] = row.get("reply_outcome") or "none"
            draft["reply_at"] = row.get("reply_at")
            draft["link_sent_at"] = row.get("link_sent_at")


def _draft_height(text: str) -> int:
    """Tall enough to show a four-paragraph draft without clipping it."""
    body = text or ""
    if not body.strip():
        return 120
    visual_rows = 0
    for line in body.split("\n"):
        visual_rows += max(1, (len(line) // 88) + 1)
    return min(640, max(120, visual_rows * 24 + 12))


def _lint_fields(body: str, business: str, key_finding: str | None = None) -> dict:
    """Draft dict for the text on screen. word_count is left for lint to compute."""
    fields = {"body": body or "", "business": business}
    if key_finding and str(key_finding).strip():
        fields["key_finding"] = str(key_finding)
    return fields


def _show_variant(letter: str, body: str, assigned: str, business: str, key_finding: str | None = None) -> None:
    shown = dm_display_text(body)
    name = VARIANT_LABELS.get(letter, letter)
    chip = f"{name} · Assigned" if letter == assigned else name
    st.badge(chip, color="primary" if letter == assigned else "gray")
    if letter != assigned:
        st.caption("Not assigned")
    show_lint_badge(
        lint_draft({"channel": "DM", **_lint_fields(shown, business, key_finding)})
    )
    st.code(shown or "No draft yet.", language=None, wrap_lines=True, height="content")


def _ab_panel(card: dict, today: date, business: str) -> None:
    blocks = draft_blocks(card)
    if business != "Weevr" or not blocks:
        return
    covered = []
    for name in [card.get("hook_series"), *(card.get("also_on") or [])]:
        if name and name not in covered:
            covered.append(name)
    if len(covered) > 1:
        st.warning(
            f"Same person on {len(covered)} rows, send once (60-day rule). Also on {', '.join(covered)}."
        )
    status = (card.get("status") or "").strip().casefold()
    if status and status != "current":
        st.caption("Found by web search; confirm on LinkedIn first.")
    for draft in blocks:
        st.markdown(draft["study_line"])
        notes = (draft.get("draft_notes") or "").strip()
        if is_do_not_send(notes):
            st.badge("Do not send", color="red")
            st.warning(notes)
        elif notes:
            st.info(notes)
        assigned = draft.get("variant_assigned") or "A"
        series_key = draft.get("series_id")
        choice_key = f"choice-{card['key']}-{series_key}"
        sent_key = f"sent-text-{card['key']}-{series_key}"
        stored = draft.get("variant_choice") if draft.get("variant_choice") in {"A", "B"} else assigned
        if choice_key not in st.session_state:
            st.session_state[choice_key] = stored

        def _on_switch(
            choice_key=choice_key,
            sent_key=sent_key,
            draft=draft,
            assigned=assigned,
        ):
            picked = st.session_state.get(choice_key)
            if picked not in {"A", "B"}:
                return
            with get_engine().begin() as conn:
                choose_variant(
                    conn,
                    _user(),
                    company_id=card["company_id"],
                    name_key=card["name_key"],
                    series_id=draft["series_id"],
                    opp_id=draft.get("opp_id"),
                    choice=picked,
                    assigned=assigned,
                )
            st.session_state[sent_key] = assigned_text(draft.get("dm_a"), draft.get("dm_b"), picked)
            _wrote()

        selected = st.segmented_control(
            "Version to send",
            ["A", "B"],
            format_func=lambda letter: VARIANT_LABELS.get(letter, letter),
            key=choice_key,
            on_change=_on_switch,
            required=True,
        )
        if selected not in {"A", "B"}:
            selected = stored if stored in {"A", "B"} else "A"
        bodies = {"A": draft.get("dm_a") or "", "B": draft.get("dm_b") or ""}
        first, second = version_order(assigned)
        left, right = st.columns(2)
        with left:
            _show_variant(first, bodies[first], assigned, business, draft.get("finding"))
        with right:
            _show_variant(second, bodies[second], assigned, business, draft.get("finding"))
        if sent_key not in st.session_state:
            st.session_state[sent_key] = draft.get("draft_text_sent") or assigned_text(
                draft.get("dm_a"), draft.get("dm_b"), selected
            )
        sent_text = st.text_area(
            "Text I sent",
            key=sent_key,
            height=_draft_height(st.session_state.get(sent_key) or ""),
        )
        show_lint_badge(
            lint_draft({"channel": "DM", **_lint_fields(sent_text or "", business, draft.get("finding"))})
        )
        _copy_draft(sent_text or "", f"send-{card['key']}-{series_key}", "Copy selected version")

        def _commit_sent(sent_text=sent_text, selected=selected, draft=draft, assigned=assigned):
            with get_engine().begin() as conn:
                mark_variant_sent(
                    conn,
                    _user(),
                    company_id=card["company_id"],
                    name_key=card["name_key"],
                    person_name=card["name"],
                    series_id=draft["series_id"],
                    opp_id=draft.get("opp_id"),
                    text_sent=sent_text or "",
                    dm_a=draft.get("dm_a"),
                    dm_b=draft.get("dm_b"),
                    assigned=assigned,
                    selected=selected,
                    business=business,
                    hook_series_id=card.get("hook_series_id"),
                    chosen_contact_id=card.get("chosen_contact_id"),
                    company_name=card.get("company_name"),
                    today=today,
                )
            _wrote()
            st.session_state.pop(f"confirm-send-{card['key']}-{series_key}", None)
            st.rerun()

        confirm_key = f"confirm-send-{card['key']}-{series_key}"
        if is_do_not_send(notes):
            if st.button("Mark sent", key=f"mark-sent-{card['key']}-{series_key}", type="primary"):
                st.session_state[confirm_key] = True
                st.rerun(scope="fragment")
            if st.session_state.get(confirm_key):
                st.error("This note says do not send. Mark it sent anyway?")
                if st.button("Mark sent anyway", key=f"confirm-sent-{card['key']}-{series_key}"):
                    _commit_sent()
                if st.button("Cancel", key=f"cancel-sent-{card['key']}-{series_key}"):
                    st.session_state[confirm_key] = False
                    st.rerun(scope="fragment")
        elif st.button("Mark sent", key=f"mark-sent-{card['key']}-{series_key}", type="primary"):
            _commit_sent()
        outcomes = [
            ("none", "None"),
            ("reply", "Reply"),
            ("yes", "Yes (walkthrough)"),
            ("not now", "Not now"),
            ("negative", "Negative"),
        ]
        current_outcome = draft.get("reply_outcome") or "none"
        labels = [label for _value, label in outcomes]
        values = [value for value, _label in outcomes]
        picked = st.selectbox(
            "Reply outcome",
            labels,
            index=values.index(current_outcome) if current_outcome in values else 0,
            key=f"reply-{card['key']}-{series_key}",
        )
        reply_on = st.date_input(
            "Reply date",
            value=draft.get("reply_at") or today,
            key=f"reply-date-{card['key']}-{series_key}",
            format="YYYY-MM-DD",
        )
        if st.button("Save reply", key=f"save-reply-{card['key']}-{series_key}"):
            with get_engine().begin() as conn:
                set_reply_outcome(
                    conn,
                    _user(),
                    company_id=card["company_id"],
                    name_key=card["name_key"],
                    series_id=draft["series_id"],
                    reply_outcome=values[labels.index(picked)],
                    reply_at=reply_on,
                )
            _wrote()
            st.rerun()
        link_label = "Walkthrough link sent"
        if draft.get("link_sent_at"):
            link_label = f"Walkthrough link sent {format_date(draft.get('link_sent_at'))}"
        if st.button(link_label, key=f"link-{card['key']}-{series_key}"):
            with get_engine().begin() as conn:
                mark_link_sent(
                    conn,
                    _user(),
                    company_id=card["company_id"],
                    name_key=card["name_key"],
                    series_id=draft["series_id"],
                )
            _wrote()
            st.rerun()


@st.fragment
def _open_card(card: dict, today: date) -> None:
    business = st.session_state.get("business") or "Weevr"
    view = _live(card)
    with st.container(border=True):
        st.subheader(view["name"] or "Unnamed")
        st.badge(stage_label(view["stage"]), color="primary")
        if view.get("do_not_send"):
            st.badge("Do not send", color="red")
        title = view["title"] or "No title"
        place = (view.get("location_label") or "").strip()
        caption = f"{view['firm']} · {title}"
        if place:
            caption = f"{caption} · {place}"
        st.caption(caption)
        st.markdown(f"**Next:** {next_step_line(view, london_today())}")
        blocks = draft_blocks(card) if business == "Weevr" else []
        if blocks:
            _ab_panel(card, today, business)
        elif view.get("draft_source") == "radar" and view.get("note_study_line"):
            st.markdown(view["note_study_line"])
        else:
            st.markdown(compact_hook(view))
        draft_key = f"draft-{card['key']}"
        if draft_key not in st.session_state:
            st.session_state[draft_key] = view.get("draft") or ""
        draft_text = st.session_state.get(draft_key) or ""
        if view.get("draft_source") == "none" and not draft_text.strip():
            st.caption("No draft yet. Type a note and save it. Drafts will also show up here once Study Radar writes them.")
        draft_text = st.text_area(
            "LinkedIn draft",
            key=draft_key,
            height=_draft_height(st.session_state.get(draft_key) or ""),
            label_visibility="collapsed",
        )
        show_lint_badge(
            lint_draft(
                {
                    "channel": "connection note",
                    **_lint_fields(draft_text or "", business, view.get("finding")),
                }
            )
        )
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
    _attach_variants(built["cards"], model)
    cards = filter_cards(
        built["cards"],
        **{key: filters[key] for key in ("firm", "tier", "stage", "owner", "query", "location")},
    )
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
            if card.get("do_not_send"):
                flag, button = st.columns([1, 5], vertical_alignment="center")
                with flag:
                    st.badge("Do not send", color="red")
                with button:
                    opened = st.button(row_label(card, london_today()), key=f"row-{card['key']}", width="stretch")
            else:
                opened = st.button(row_label(card, london_today()), key=f"row-{card['key']}", width="stretch")
            if opened:
                st.session_state.open_card = card["key"]
                st.rerun()
    needs = built["needs_contact"]
    if needs:
        with st.expander(f"Needs a contact ({len(needs)})", expanded=bool(st.session_state.get("show_needs"))):
            st.caption("Active series with nobody in groups A to D.")
            for lead in needs:
                st.markdown(f"**{lead['company']} · {lead['name']}** · {lead['urgency']['label']}")


def _result_frame(rows: list[dict]):
    import pandas as pd

    shown = []
    for row in rows:
        label = VARIANT_LABELS.get(row["variant"], row["variant"])
        rate = "—" if row["reply_rate"] is None else f"{row['reply_rate']}%"
        shown.append(
            {
                "Variant": label,
                "Sent": row["sent"],
                "Replies": row["replies"],
                "Reply rate": rate,
                "Yes": row["yes"],
                "Negative": row["negative"],
            }
        )
    return pd.DataFrame(shown)


def render_ab_results(model: dict) -> None:
    built = build_queue(model, "Weevr")
    _attach_variants(built["cards"], model)
    measured = []
    for card in built["cards"]:
        for draft in card.get("weevr_drafts") or []:
            sent = draft_was_sent(
                draft,
                card.get("li_sent_at"),
                len(card.get("weevr_drafts") or []),
            )
            measured.append(
                {
                    "variant": draft.get("variant_sent") or draft.get("variant_assigned"),
                    "sent": sent,
                    "reply_outcome": draft.get("reply_outcome") or "none",
                    "contact_group": card.get("contact_group") or "",
                }
            )
    summary = summarize_results(measured)
    st.caption("Small samples are directional only.")
    st.subheader("All contact groups")
    st.dataframe(_result_frame(summary["pooled"]), hide_index=True, width="stretch")
    group_names = {
        "A": "A Research",
        "B": "B Editorial",
        "C": "C Insights ops",
        "D": "D Marketing",
        "Context": "Context",
        "Unclassified": "Unclassified",
    }
    for group in summary["by_group"]:
        st.subheader(group_names.get(group["group"], group["group"] or "Unclassified"))
        st.dataframe(_result_frame(group["rows"]), hide_index=True, width="stretch")
