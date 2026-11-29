"""Local preview of the G3 screens with a test prospect. Nothing is sent."""

from datetime import date, timedelta

import streamlit as st

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g3_view import (
    render_how_we_work,
    render_pilot_page,
    render_pipeline_page,
    render_sunday_page,
    render_today_page,
)

D = date(2026, 12, 1)


def fixture_desk() -> Desk:
    desk = Desk()
    prospect = Prospect(
        name="G2 Test Prospect",
        batch="g2-test",
        person_id=None,
        study="Test study only. Not a real prospect.",
        linkedin_url="",
    )
    desk.start(prospect, on=D, by="Gurpreet")
    desk.accept(prospect, on=D, by="Gurpreet")
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="Test connection note.", version="A")
    desk.mark_sent(prospect, "S1", on=D + timedelta(days=1), by="Gurpreet", text="Test DM from the study.", version="A")
    return desk


def main() -> None:
    st.set_page_config(page_title="G3 preview", layout="wide")
    if "desk" not in st.session_state:
        st.session_state.desk = fixture_desk()
    desk = st.session_state.desk
    who = st.query_params.get("who", "Yiannis")
    page = st.query_params.get("page", "Today")
    st.caption(f"Preview {who} · {page}")
    on = D + timedelta(days=1)

    def save() -> None:
        st.session_state.desk = desk

    if page == "Today":
        render_today_page(desk, who, on, save)
    elif page == "Card":
        task = next(item for item in desk.tasks if item.step == "S2")
        st.session_state.g3_open = task.task_id
        render_today_page(desk, "Yiannis", on, save)
    elif page == "Pipeline":
        render_pipeline_page(desk, who)
    elif page == "How we work":
        render_how_we_work()
    else:
        st.subheader("More")
        st.button("Research", width="stretch")
        st.button("People", width="stretch")
        st.button("Archive", width="stretch")
        st.button("Exports", width="stretch")
        st.button("Audit", width="stretch")
        st.button("Data quality", width="stretch")
        render_sunday_page([])


main()
