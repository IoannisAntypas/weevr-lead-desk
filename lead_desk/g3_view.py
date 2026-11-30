"""G3 screens. One column, large buttons. The desk never sends."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st

from lead_desk.g2_engine import Desk
from lead_desk.g3_logic import (
    contact_panels,
    PIPELINE_COLUMNS,
    coming_up,
    counts,
    do_today,
    format_due,
    handoff_note,
    opener_used,
    other_founder,
    pipeline_column,
    pilot_table,
    progress_line,
    replies,
    waiting_on,
    why_line,
)
from lead_desk.g3_nudge import nudge_for, sunday_summary
from lead_desk.lint_badge import show_lint_badge
import lint

ROOT = Path(__file__).resolve().parents[1]
HOW_WE_WORK = ROOT / "how_we_work.md"


def how_we_work_text() -> str:
    return HOW_WE_WORK.read_text(encoding="utf-8")


REPLIES_EMPTY = "Replies show up here when you tap Reply on a card and save it."
REPLY_HINT = "Saving a reply puts a card in Replies."


def clear_open_card(state: dict) -> None:
    state["g3_open"] = None


def render_today_page(desk: Desk, user_name: str, on: date, save, study_index=None, prepared=None) -> None:
    _phone_style()
    if st.button("How we work", key="g3-how-link", width="stretch"):
        st.session_state.pending_nav = "How we work"
        st.rerun()
    panels = contact_panels(desk, user_name, on)
    other = other_founder(user_name) or "the other founder"
    with _panel(f"Do now ({len(panels['do_now'])})"):
        if not panels["do_now"]:
            st.caption("Nothing overdue.")
        for prospect, task in panels["do_now"]:
            _row(desk, prospect, task, on, user_name, save, study_index, prepared, overdue=True)
    with _panel(f"Do today ({len(panels['do_today'])})"):
        if not panels["do_today"]:
            st.caption("Nothing due.")
        for prospect, task in panels["do_today"]:
            _row(desk, prospect, task, on, user_name, save, study_index, prepared, overdue=False)
    with _panel(f"Coming up this week ({len(panels['coming_up'])})"):
        if not panels["coming_up"]:
            st.caption("Nothing in the next 7 days.")
        for prospect, task in panels["coming_up"]:
            _coming_row(desk, prospect, task, on, user_name, save, study_index, prepared)
    with _panel(f"Replies ({len(panels['replies'])})"):
        if not panels["replies"]:
            st.caption(REPLIES_EMPTY)
        for prospect, task in panels["replies"]:
            _row(desk, prospect, task, on, user_name, save, study_index, prepared, overdue=False)
    with _panel(f"Waiting on {other} ({len(panels['waiting'])})"):
        if not panels["waiting"]:
            st.caption("Nothing waiting.")
        for prospect, task in panels["waiting"]:
            _waiting_row(prospect, task)


def render_pipeline_page(desk: Desk, user_name: str) -> None:
    _phone_style()
    owners = ["All", "Yiannis", "Gurpreet"]
    batches = ["All", *sorted({item.batch for item in desk.prospects if item.batch})]
    owner = st.selectbox("Owner", owners, key="g3-pipe-owner")
    batch = st.selectbox("Batch", batches or ["All"], key="g3-pipe-batch")
    chosen = []
    for prospect in desk.prospects:
        tasks = desk.tasks_for(prospect)
        if batch != "All" and prospect.batch != batch:
            continue
        if owner != "All" and owner not in {task.owner for task in tasks} and prospect.status != "active":
            if not any(task.owner == owner for task in tasks):
                continue
        if owner != "All" and tasks and not any(task.owner == owner for task in tasks):
            continue
        chosen.append((prospect, tasks))
    for column in PIPELINE_COLUMNS:
        st.markdown(f"**{column}**")
        rows = [(prospect, tasks) for prospect, tasks in chosen if pipeline_column(prospect, tasks) == column]
        if not rows:
            st.caption("None")
            continue
        for prospect, tasks in rows:
            strip, line = progress_line(desk, prospect)
            nxt = next((task for task in tasks if task.status in ("due", "waiting")), None)
            when = format_due(nxt.due_on) if nxt and nxt.due_on else ""
            who = nxt.owner if nxt else ""
            st.markdown(f"{prospect.name} · {prospect.batch}")
            if strip:
                st.caption(strip)
            st.caption(line)
            if who:
                st.caption(f"Next: {who} {when}")


def render_pilot_page(desk: Desk) -> None:
    _phone_style()
    stats = pilot_table(desk, "pilot-1")
    st.subheader("Pilot · pilot-1")
    st.caption("Empty until a pilot-1 batch exists. Nothing here is invented.")
    one, two, three, four = st.columns(4)
    one.metric("Started", stats["started"])
    two.metric("Sent", stats["sent"])
    three.metric("Replies", stats["replies"])
    four.metric("Meetings", stats["meetings"])
    st.markdown("**Reply rate by step**")
    for step, text in stats["by_step"].items():
        st.caption(f"{step}: {text}")
    st.markdown("**By sender**")
    for name, text in stats["by_sender"].items():
        st.caption(f"{name}: {text}")
    st.markdown("**By version**")
    for version, text in stats["by_version"].items():
        st.caption(f"{version}: {text}")
    st.markdown("**By opener**")
    if not stats["by_opener"]:
        st.caption("decide at 40 sends (0 sent, 0 replied)")
    for name, text in stats["by_opener"].items():
        st.caption(f"{name}: {text}")


def render_how_we_work() -> None:
    _phone_style()
    from lead_desk.logic import london_today
    from lead_desk.prospects_view import render_timing_tags

    render_timing_tags(london_today())
    st.markdown(how_we_work_text())


def render_sunday_page(candidates: list[dict] | None = None) -> None:
    _phone_style()
    st.subheader("Sunday draft")
    st.caption("Not scheduled. Nothing is sent. The people table is not read.")
    st.text(sunday_summary(candidates or []))


def _panel(title: str):
    box = st.container(border=True)
    box.subheader(title)
    return box


def _waiting_row(prospect, task) -> None:
    company = prospect.company or "No company"
    due = format_due(task.due_on) if task.due_on else "no date"
    st.markdown(f"**{prospect.name}** · {company}")
    st.caption(f"{task.step} · {task.channel} · Due {due}")


def _coming_row(desk, prospect, task, on, user_name, save, study_index, prepared) -> None:
    company = prospect.company or "No company"
    due = format_due(task.due_on) if task.due_on else "no date"
    st.markdown(f"**{prospect.name}** · {company}")
    st.caption(f"{task.step} · {task.channel} · Due {due}")
    note = handoff_note(desk, prospect, task)
    if note:
        st.info(note)
    _open_or_card(desk, prospect, task, on, user_name, save, study_index, prepared, key=f"g3-up-{task.task_id}")


def _render_card(desk: Desk, prospect, task, user_name: str, on: date, save, study_index=None, prepared=None) -> None:
    st.divider()
    if st.button("Close", key=f"g3-back-{task.task_id}", width="stretch"):
        clear_open_card(st.session_state)
        st.rerun()
    company = prospect.company or "No company"
    st.subheader(f"{prospect.name} · {company} · {task.step} · {task.channel}")
    if task.due_on:
        st.caption(f"Due {format_due(task.due_on)}")
    if desk.is_overdue(task, on):
        st.markdown(":red[Do now]")
    note = handoff_note(desk, prospect, task)
    if note:
        st.info(note)
    strip, line = progress_line(desk, prospect)
    if strip:
        st.caption(strip)
    st.caption(line)
    facts = _facts(prospect, study_index)
    st.markdown(f"**Why:** {_why(facts)}")
    st.caption("Opener: study")
    render_study_panel(facts)
    st.markdown("**History**")
    history = [event for event in desk.events if event.prospect_id == prospect.prospect_id and event.kind in ("sent", "reply", "accept")]
    if not history:
        st.caption("Nothing sent or received yet.")
    for event in history:
        st.caption(f"{event.actor} · {event.kind} · {event.detail}")
    from lead_desk.people_list import person_key_text
    from lead_desk.prepared import card_versions

    live = (prepared or {}).get(person_key_text(prospect.name, prospect.company_id), [])
    versions, fallback = card_versions(desk, task, live)
    if fallback:
        st.caption("No prepared draft yet")
    version_key = f"g3-ver-{task.task_id}"
    if version_key not in st.session_state:
        st.session_state[version_key] = task.version_sent if task.version_sent in versions else (
            "A" if "A" in versions else (next(iter(versions), "A"))
        )
    shown = st.session_state.get(version_key) or "A"
    if shown not in versions and versions:
        shown = next(iter(versions))
    body_key = f"g3-body-{task.task_id}"
    if body_key not in st.session_state:
        current = versions.get(shown) or {}
        if fallback and task.step == "S0":
            st.session_state[body_key] = ""
        else:
            st.session_state[body_key] = current.get("body") if current else (task.draft or task.text_sent or "")
    others = [name for name in versions if name != shown]
    if others and st.button(f"Other version ({others[0]})", key=f"g3-toggle-{task.task_id}", width="stretch"):
        st.session_state[version_key] = others[0]
        st.session_state[body_key] = versions[others[0]].get("body") or ""
        st.rerun()
    draft_body = st.session_state.get(body_key) or ""
    subject = ""
    if shown in versions and versions[shown].get("subject"):
        subject = versions[shown]["subject"]
    lint_fields = {"channel": task.channel, "body": draft_body, "business": prospect.business}
    if task.channel == "email":
        lint_fields["subject"] = subject
    show_lint_badge(lint.lint_draft(lint_fields))
    st.text_area("Draft", key=body_key, height=180)
    if task.owner == founder_name_safe(user_name):
        if st.button("Copy", key=f"g3-copy-{task.task_id}", width="stretch"):
            st.session_state[f"g3-copied-{task.task_id}"] = st.session_state.get(body_key) or ""
        if st.session_state.get(f"g3-copied-{task.task_id}"):
            st.code(st.session_state[f"g3-copied-{task.task_id}"], language=None)
        if task.channel != "email" and prospect.linkedin_url:
            st.link_button("Open LinkedIn", prospect.linkedin_url, width="stretch")
        elif task.channel != "email":
            st.caption("No LinkedIn URL on this card.")
        elif prospect.email and subject:
            st.link_button(
                "Open email",
                _mailto(prospect.email, subject, st.session_state.get(body_key) or ""),
                width="stretch",
            )
        elif not prospect.email:
            st.caption("No email on this prospect.")
        else:
            st.caption("No subject stored for this version.")
        if task.step == "S0" and task.status in ("due", "waiting") and st.button(
            "Accepted", key=f"g3-accept-{task.task_id}", width="stretch"
        ):
            desk.accept(prospect, on=on, by=task.owner)
            save()
            st.rerun()
        if task.step != "Reply" and task.status in ("due", "waiting") and st.button(
            "Sent", key=f"g3-sent-{task.task_id}", width="stretch"
        ):
            desk.mark_sent(
                prospect,
                task.step,
                on=on,
                by=task.owner,
                text=st.session_state.get(body_key) or "",
                version=shown,
            )
            save()
            st.rerun()
        if task.step == "Reply" and task.status in ("due", "waiting"):
            if st.button("Meeting booked", key=f"g3-meet-{task.task_id}", width="stretch"):
                desk.choose_reply(prospect, "meeting booked", on=on, by=founder_name_safe(user_name))
                save()
                st.rerun()
            not_now = st.date_input("Not now until", value=on, key=f"g3-until-{task.task_id}")
            if st.button("Not now", key=f"g3-notnow-{task.task_id}", width="stretch"):
                desk.choose_reply(
                    prospect,
                    "not now",
                    on=on,
                    by=founder_name_safe(user_name),
                    sleep_until=not_now,
                )
                save()
                st.rerun()
            if st.button("Close", key=f"g3-close-{task.task_id}", width="stretch"):
                desk.choose_reply(prospect, "close", on=on, by=founder_name_safe(user_name))
                save()
                st.rerun()
        elif task.step != "Reply":
            with st.expander("Reply"):
                st.caption(REPLY_HINT)
                how = st.selectbox("How it came in", ["DM", "email"], key=f"g3-how-{task.task_id}")
                tone = st.selectbox(
                    "Tone",
                    ["positive", "neutral", "negative", "referral"],
                    key=f"g3-tone-{task.task_id}",
                )
                if st.button("Save reply", key=f"g3-reply-{task.task_id}", width="stretch"):
                    try:
                        desk.reply(
                            prospect,
                            task.step,
                            on=on,
                            by=founder_name_safe(user_name),
                            received_by=task.owner,
                            how=how,
                            tone=tone,
                        )
                    except Exception as exc:
                        from lead_desk.g2_engine import StartRefused

                        if isinstance(exc, StartRefused):
                            st.error(str(exc))
                        else:
                            raise
                    else:
                        save()
                        st.rerun()
        if task.step != "Reply":
            with st.expander("More"):
                reason = st.text_input("Why skip", key=f"g3-why-{task.task_id}")
                if st.button("Skip", key=f"g3-skip-{task.task_id}", width="stretch"):
                    try:
                        desk.skip(
                            prospect,
                            task.step,
                            reason=reason,
                            on=on,
                            by=founder_name_safe(user_name),
                        )
                    except Exception as exc:
                        from lead_desk.g2_engine import StartRefused

                        if isinstance(exc, StartRefused):
                            st.warning(str(exc))
                        else:
                            raise
                    else:
                        save()
                        st.rerun()
                if st.button("Drop", key=f"g3-drop-{task.task_id}", width="stretch"):
                    desk.drop(prospect, on=on, by=founder_name_safe(user_name))
                    save()
                    st.rerun()


def _versions(desk: Desk, task) -> dict:
    found = {}
    for row in desk.drafts:
        if row.get("task_id") != task.task_id or row.get("superseded"):
            continue
        found[row.get("version") or "A"] = row
    return found


def _row(desk, prospect, task, on, user_name, save, study_index, prepared, *, overdue: bool) -> None:
    company = prospect.company or "No company"
    due = format_due(task.due_on) if task.due_on else "no date"
    prefix = "Do now · " if overdue else ""
    st.markdown(f"**{prefix}{prospect.name}** · {company}")
    st.caption(f"{task.step} · {task.channel} · Due {due}")
    facts = _facts(prospect, study_index)
    st.caption(f"Why: {_why(facts)}")
    st.caption("Opener: study")
    note = handoff_note(desk, prospect, task)
    if note:
        st.info(note)
    _open_or_card(desk, prospect, task, on, user_name, save, study_index, prepared, key=f"g3-open-{task.task_id}")


def _open_or_card(desk, prospect, task, on, user_name, save, study_index, prepared, *, key: str) -> None:
    if st.session_state.get("g3_open") == task.task_id:
        _render_card(desk, prospect, task, user_name, on, save, study_index, prepared)
    elif st.button("Open card", key=key, width="stretch"):
        st.session_state.g3_open = task.task_id
        st.rerun()


def _facts(prospect, study_index):
    from lead_desk.study_panel import facts_for_series

    return facts_for_series(study_index, prospect.series_id)


def _why(facts) -> str:
    from lead_desk.study_panel import why_from_study

    return why_from_study(facts)


def render_study_panel(facts: dict) -> None:
    st.markdown("**Study**")
    st.markdown(f"**Name:** {facts['name']}")
    st.markdown(f"**Published:** {facts['published']}")
    st.markdown(f"**Finding:** {facts['finding']}")
    st.markdown(f"**Sample:** {facts['sample']}")
    st.markdown(f"**Respondent type:** {facts['respondent_type']}")
    st.markdown(f"**Markets:** {facts['markets']}")
    st.markdown(f"**Partner:** {facts['partner']}")
    st.markdown(f"**Cuts shown:** {facts['cuts_shown']}")
    st.markdown(f"**Cuts missing:** {facts['cuts_missing']}")
    st.markdown(f"**Fieldwork:** {facts['fieldwork']}")
    if facts.get("url"):
        st.link_button("View report", facts["url"])
    else:
        st.markdown("**View report:** Re-check requested")


def founder_name_safe(user_name: str) -> str:
    from lead_desk.g3_logic import founder_name

    return founder_name(user_name)


def _mailto(address: str, subject: str, body: str) -> str:
    query = urlencode({"subject": subject, "body": body})
    return f"mailto:{address}?{query}"


def _phone_style() -> None:
    st.markdown(
        """
        <style>
        div[data-testid="stButton"] button, div[data-testid="stLinkButton"] a {
            min-height: 3rem;
            font-size: 1.05rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def preview_nudge(desk: Desk, user_name: str, on: date) -> str:
    """Text only. Not scheduled and not sent."""
    return nudge_for(desk, user_name, on, link="")
