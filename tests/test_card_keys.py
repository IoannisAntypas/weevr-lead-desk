"""A task that would render in two sections must not reuse a widget key."""

from datetime import date, timedelta

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g3_logic import contact_panels
from lead_desk.g3_view import visible_panels

ON = date(2026, 11, 30)


def _reply_due_this_week():
    desk = Desk()
    prospect = Prospect(name="Ada North", batch="", company="Northline", company_id=1, person_id=1, series_id=1)
    desk.start(prospect, on=ON, by="Gurpreet")
    desk.reply(
        prospect,
        "S0",
        on=ON,
        by="Gurpreet",
        received_by="Gurpreet",
        how="DM",
        tone="positive",
    )
    reply = desk.task(prospect, "Reply")
    reply.due_on = ON + timedelta(days=3)
    return desk, prospect, reply


def test_a_reply_due_this_week_is_listed_once():
    desk, _prospect, reply = _reply_due_this_week()
    raw = contact_panels(desk, "Gurpreet", ON)
    assert any(task.task_id == reply.task_id for _prospect, task in raw["replies"])
    assert any(task.task_id == reply.task_id for _prospect, task in raw["coming_up"])
    shown = visible_panels(raw)
    places = [
        name
        for name in ("do_now", "do_today", "coming_up", "replies", "waiting")
        if any(task.task_id == reply.task_id for _prospect, task in shown[name])
    ]
    assert places == ["replies"]


def test_today_page_renders_two_tasks_for_one_prospect_without_a_duplicate_key():
    from streamlit.testing.v1 import AppTest

    def page():
        import streamlit as st
        from datetime import date, timedelta

        from lead_desk.g2_engine import Desk, Prospect
        from lead_desk.g3_view import render_today_page

        on = date(2026, 11, 30)
        desk = Desk()
        prospect = Prospect(name="Ada North", batch="", company="Northline", company_id=1, person_id=1, series_id=1)
        desk.start(prospect, on=on - timedelta(days=2), by="Gurpreet")
        desk.reply(
            prospect,
            "S0",
            on=on,
            by="Gurpreet",
            received_by="Gurpreet",
            how="DM",
            tone="positive",
        )
        reply = desk.task(prospect, "Reply")
        reply.due_on = on + timedelta(days=3)
        st.session_state.g3_open = reply.task_id

        def save():
            return None

        render_today_page(desk, "Gurpreet", on, save)

    app = AppTest.from_function(page).run()
    assert not app.exception
