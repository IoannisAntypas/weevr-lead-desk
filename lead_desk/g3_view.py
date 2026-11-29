"""G3 screens. One column, large buttons. The desk never sends."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import urlencode

import streamlit as st

from lead_desk.g2_engine import Desk
from lead_desk.g3_logic import (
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


def render_today_page(desk: Desk, user_name: str, on: date, save) -> None:
    _phone_style()
    if st.button("How we work", key="g3-how-link", width="stretch"):
        st.session_state.pending_nav = "How we work"
        st.rerun()
    found = counts(desk, user_name, on)
    other = other_founder(user_name) or "the other founder"
    one, two, three, four = st.columns(4)
    one.metric("Due", found["due"])
    two.metric("Overdue", found["overdue"])
    three.metric("Replies", found["replies"])
    four.metric(f"Waiting on {other}", found["waiting"])
    st.subheader("Do today")
    today = do_today(desk, user_name, on)
    if not today:
        st.caption("Nothing due.")
    for prospect, task in today:
        _row(desk, prospect, task, on, user_name, save, overdue=desk.is_overdue(task, on))
    st.subheader("Replies")
    mine = replies(desk, user_name)
    if not mine:
        st.caption("No reply cards.")
    for prospect, task in mine:
        _row(desk, prospect, task, on, user_name, save, overdue=False)
    st.subheader(f"Waiting on {other}")
    theirs = waiting_on(desk, user_name, on)
    if not theirs:
        st.caption("Nothing waiting.")
    for prospect, task in theirs:
        st.caption(f"{prospect.name} · {task.step} · {task.owner} · due {format_due(task.due_on)}")
    with st.expander("Coming up", expanded=False):
        upcoming = coming_up(desk, user_name, on)
        if not upcoming:
            st.caption("Nothing in the next 7 days.")
        for prospect, task in upcoming:
            note = handoff_note(desk, prospect, task)
            label = f"{prospect.name} · {task.step} · {task.channel} · {format_due(task.due_on)}"
            st.markdown(label)
            if note:
                st.info(note)
            if st.button("Open", key=f"g3-up-{task.task_id}", width="stretch"):
                st.session_state.g3_open = task.task_id
                st.rerun()
    _open_card(desk, user_name, on, save)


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


def render_how_we_work() -> None:
    _phone_style()
    st.markdown(how_we_work_text())


def render_sunday_page(candidates: list[dict] | None = None) -> None:
    _phone_style()
    st.subheader("Sunday draft")
    st.caption("Not scheduled. Nothing is sent. The people table is not read.")
    st.text(sunday_summary(candidates or []))


def _open_card(desk: Desk, user_name: str, on: date, save) -> None:
    task_id = st.session_state.get("g3_open")
    if task_id is None:
        return
    found = None
    for prospect in desk.prospects:
        for task in desk.tasks_for(prospect):
            if task.task_id == task_id:
                found = (prospect, task)
    if found is None:
        return
    prospect, task = found
    st.divider()
    st.subheader(f"{prospect.name} · {task.step} · {task.channel}")
    if desk.is_overdue(task, on):
        st.markdown(":red[Overdue]")
    note = handoff_note(desk, prospect, task)
    if note:
        st.info(note)
    strip, line = progress_line(desk, prospect)
    if strip:
        st.caption(strip)
    st.caption(line)
    st.markdown(f"**Why:** {why_line(prospect)}")
    st.caption(f"Opener: {opener_used(prospect)}")
    st.markdown("**Study**")
    st.write(prospect.study or "No study recorded.")
    known = st.text_input("Known", value=prospect.known or "", key=f"g3-known-{prospect.prospect_id}")
    together = st.text_input("Together", value=prospect.together or "", key=f"g3-together-{prospect.prospect_id}")
    trigger = st.text_input("Trigger", value=prospect.trigger or "", key=f"g3-trigger-{prospect.prospect_id}")
    if st.button("Save opener", key=f"g3-save-opener-{prospect.prospect_id}", width="stretch"):
        prospect.known = known
        prospect.together = together
        prospect.trigger = trigger
        save()
        st.rerun()
    st.markdown("**History**")
    history = [event for event in desk.events if event.prospect_id == prospect.prospect_id and event.kind in ("sent", "reply", "accept")]
    if not history:
        st.caption("Nothing sent or received yet.")
    for event in history:
        st.caption(f"{event.actor} · {event.kind} · {event.detail}")
    body_key = f"g3-body-{task.task_id}"
    if body_key not in st.session_state:
        st.session_state[body_key] = task.draft or task.text_sent or (prospect.study or "")
    show_other = st.session_state.get(f"g3-other-{task.task_id}", False)
    if st.button("Other version", key=f"g3-toggle-{task.task_id}", width="stretch"):
        st.session_state[f"g3-other-{task.task_id}"] = not show_other
        st.rerun()
    draft_body = st.session_state.get(body_key) or ""
    if show_other:
        st.caption("Other version is the same study draft until a second version is stored.")
    result = lint.lint_draft(
        {
            "channel": task.channel,
            "body": draft_body,
            "subject": "Study note" if task.channel == "email" else None,
            "business": prospect.business,
        }
    )
    show_lint_badge(result)
    st.text_area("Draft", key=body_key, height=180)
    if task.owner == founder_name_safe(user_name):
        if st.button("Copy", key=f"g3-copy-{task.task_id}", width="stretch"):
            st.session_state[f"g3-copied-{task.task_id}"] = st.session_state.get(body_key) or ""
        if st.session_state.get(f"g3-copied-{task.task_id}"):
            st.code(st.session_state[f"g3-copied-{task.task_id}"], language=None)
        if prospect.linkedin_url and task.channel != "email":
            st.link_button("Open LinkedIn", prospect.linkedin_url, width="stretch")
        elif task.channel == "email":
            st.link_button("Open email", _mailto(prospect.email, task.step, st.session_state.get(body_key) or ""), width="stretch")
        else:
            st.caption("No LinkedIn URL on this test card.")
        if task.step == "S0" and st.button("Accepted", key=f"g3-accept-{task.task_id}", width="stretch"):
            desk.accept(prospect, on=on, by=task.owner)
            save()
            st.rerun()
        if task.status in ("due", "waiting") and st.button("Sent", key=f"g3-sent-{task.task_id}", width="stretch"):
            desk.mark_sent(
                prospect,
                task.step,
                on=on,
                by=task.owner,
                text=st.session_state.get(body_key) or "",
                version="A",
            )
            save()
            st.rerun()
        with st.expander("Reply"):
            how = st.selectbox("How it came in", ["DM", "email"], key=f"g3-how-{task.task_id}")
            tone = st.selectbox(
                "Tone",
                ["positive", "neutral", "negative", "referral"],
                key=f"g3-tone-{task.task_id}",
            )
            if st.button("Save reply", key=f"g3-reply-{task.task_id}", width="stretch"):
                desk.reply(
                    prospect,
                    task.step,
                    on=on,
                    by=task.owner,
                    received_by=task.owner,
                    how=how,
                    tone=tone,
                )
                save()
                st.rerun()
        with st.expander("More"):
            reason = st.text_input("Why skip", key=f"g3-why-{task.task_id}")
            if st.button("Skip", key=f"g3-skip-{task.task_id}", width="stretch"):
                if not reason.strip():
                    st.warning("Say why before skipping.")
                else:
                    task.status = "skipped"
                    task.reason_skipped = reason.strip()
                    save()
                    st.rerun()
            if st.button("Drop", key=f"g3-drop-{task.task_id}", width="stretch"):
                prospect.status = "dropped"
                for item in desk.tasks_for(prospect):
                    if item.status in ("due", "waiting"):
                        item.status = "cancelled"
                save()
                st.rerun()


def _row(desk, prospect, task, on, user_name, save, *, overdue: bool) -> None:
    label = f"{prospect.name} · {task.step} · {task.channel}"
    if overdue:
        st.markdown(f":red[{label}]")
    else:
        st.markdown(label)
    st.caption(why_line(prospect))
    note = handoff_note(desk, prospect, task)
    if note:
        st.info(note)
    strip, line = progress_line(desk, prospect)
    if strip:
        st.caption(strip)
    st.caption(line)
    if st.button("Open card", key=f"g3-open-{task.task_id}", width="stretch"):
        st.session_state.g3_open = task.task_id
        st.rerun()


def founder_name_safe(user_name: str) -> str:
    from lead_desk.g3_logic import founder_name

    return founder_name(user_name)


def _mailto(address: str, step: str, body: str) -> str:
    query = urlencode({"subject": step, "body": body})
    return f"mailto:{address}?{query}" if address else f"mailto:?{query}"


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
