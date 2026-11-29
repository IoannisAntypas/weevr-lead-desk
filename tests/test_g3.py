"""G3 screens and persistence. The store test uses the local test database only."""

from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g2_store import load_g2_desk, save_g2_desk
from lead_desk.g3_logic import coming_up, do_today, handoff_note, other_founder
from lead_desk.g3_nudge import nudge_line, sunday_summary
from lead_desk.g3_view import how_we_work_text
from lead_desk.migrate import split_sql

D = date(2026, 12, 1)
ROOT = Path(__file__).resolve().parents[1]


def _started():
    desk = Desk()
    prospect = Prospect(
        name="G2 Test Prospect",
        batch="g2-test",
        person_id=None,
        study="Test study only. 10% of the fixture group said yes.",
    )
    desk.start(prospect, on=D, by="Gurpreet")
    desk.accept(prospect, on=D, by="Gurpreet")
    return desk, prospect


def test_yiannis_does_not_see_gurpreet_cards_and_sees_the_handoff():
    desk, prospect = _started()
    assert do_today(desk, "Yiannis", D) == []
    assert [task.step for _prospect, task in do_today(desk, "Gurpreet", D)] == ["S0"]
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="test note", version="A")
    desk.mark_sent(prospect, "S1", on=D + timedelta(days=1), by="Gurpreet", text="test dm", version="A")
    yiannis_today = do_today(desk, "Yiannis", D + timedelta(days=1))
    assert yiannis_today == []
    upcoming = coming_up(desk, "Yiannis", D + timedelta(days=1))
    assert [task.step for _prospect, task in upcoming] == ["S2"]
    note = handoff_note(desk, prospect, upcoming[0][1])
    assert note.startswith("Gurpreet sent S1 to G2 Test Prospect.")
    assert "Your S2 is due" in note
    assert other_founder("Yiannis") == "Gurpreet"
    assert do_today(desk, "Gurpreet", D + timedelta(days=1)) == []


def test_saved_sent_is_visible_to_the_other_founder(db_url):
    engine = create_engine(db_url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
        desk, prospect = _started()
        desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="test note", version="A")
        desk.mark_sent(prospect, "S1", on=D + timedelta(days=1), by="Gurpreet", text="test dm", version="A")
        save_g2_desk(conn, desk)
    with engine.connect() as conn:
        again = load_g2_desk(conn)
    loaded = next(item for item in again.prospects if item.name == "G2 Test Prospect")
    upcoming = coming_up(again, "Yiannis", D + timedelta(days=1))
    assert [task.step for _prospect, task in upcoming] == ["S2"]
    assert "Gurpreet sent S1" in handoff_note(again, loaded, upcoming[0][1])
    assert do_today(again, "Yiannis", D + timedelta(days=1)) == []
    assert loaded.person_id is None


def test_how_we_work_file_is_shown_as_stored():
    text = how_we_work_text()
    assert text == (ROOT / "how_we_work.md").read_text(encoding="utf-8")
    assert "candour email" not in text
    assert "written from the study we collected" in text
    assert "W3" not in text
    assert text.strip().endswith("4. Agree next week's 10 prospects.")


def test_today_screen_renders_the_handoff_for_yiannis():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(ROOT / "scripts" / "g3_preview.py")).run()
    assert not app.exception
    text = " ".join(item.value for item in list(app.markdown) + list(app.info))
    assert "G2 Test Prospect" in text
    assert "Gurpreet sent S1 to G2 Test Prospect." in text


def test_nudge_and_sunday_summary_do_not_need_a_schedule():
    assert nudge_line(to_send=3, replies=1, overdue=1, link="https://example.test/today") == (
        "Today: 3 to send, 1 reply, 1 overdue https://example.test/today"
    )
    summary = sunday_summary([])
    assert summary.count("\n") == 4
    assert "Not sent." in summary
    assert "people table" not in summary.casefold() or "No people-table" in summary
