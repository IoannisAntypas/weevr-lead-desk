"""G3 screens and persistence. The store test uses the local test database only."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from sqlalchemy import create_engine, text

from lead_desk.g2_engine import Desk, Prospect, StartRefused
from lead_desk.g2_store import load_g2_desk, save_g2_desk
from lead_desk.g3_logic import coming_up, do_today, handoff_note, other_founder, pipeline_column, waiting_on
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


def test_how_we_work_page_shows_the_same_explanation():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(ROOT / "scripts" / "g3_preview.py"))
    app.query_params["page"] = "How we work"
    app.run()
    assert not app.exception
    shown = " ".join(item.value for item in list(app.markdown) + list(app.subheader))
    assert "How Contact now is chosen" in shown
    assert "It is not applied yet." in shown
    assert "Open Today and work through Do today" in shown


def test_contact_now_explanation_matches_what_the_app_does():
    from lead_desk.g3_view import contact_now_explanation

    text = contact_now_explanation()
    assert "already been started on the outreach sequence" in text
    assert "due today or earlier" in text
    assert "does not yet pick new people" in text
    assert "339 people" in text
    assert "0 to 60 days" in text
    assert "61 to 120 days" in text
    assert "within 6 months" in text
    assert "sample-size threshold" in text
    assert "Dropped series are not shown." in text
    assert "60 days to 5 calendar months away has been proposed" in text
    assert "It is not applied yet." in text


def test_how_we_work_file_is_shown_as_stored():
    text = how_we_work_text()
    assert text == (ROOT / "how_we_work.md").read_text(encoding="utf-8")
    assert "candour email" not in text
    assert "after they accept" not in text
    assert "Not accepted by day 5" not in text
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
    assert "How Contact now is chosen" in " ".join(item.value for item in app.subheader)
    assert "It is not applied yet." in text


def test_same_day_sends_name_s1_not_s0():
    from lead_desk.g3_logic import handoff_note

    desk, prospect = _started()
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="test note", version="A")
    desk.mark_sent(prospect, "S1", on=D, by="Gurpreet", text="test dm", version="B")
    note = handoff_note(desk, prospect, desk.task(prospect, "S2"))
    assert "sent S1" in note
    assert "sent S0" not in note
    last = desk.progress(prospect)["last"]
    assert last["step"] == "S1"
    assert last["channel"] == "DM"
    assert desk.task(prospect, "S0").time_sent < desk.task(prospect, "S1").time_sent


def test_reply_event_keeps_the_tapped_card_and_a_new_id(db_url):
    engine = create_engine(db_url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
        desk, prospect = _started()
        save_g2_desk(conn, desk)
    with engine.connect() as conn:
        loaded = load_g2_desk(conn)
    person = loaded.prospects[0]
    s0 = loaded.task(person, "S0")
    s1 = loaded.task(person, "S1")
    before = loaded._next_id
    reply = loaded.reply(person, "S1", on=D, by="Gurpreet", received_by="Gurpreet", how="DM", tone="neutral")
    reply_event = next(event for event in loaded.events if event.kind == "reply" and not getattr(event, "stored", False))
    assert reply_event.task_id == s1.task_id
    assert reply.task_id != s0.task_id
    assert reply.task_id >= before
    with engine.begin() as conn:
        save_g2_desk(conn, loaded)
    with engine.connect() as conn:
        again = load_g2_desk(conn)
    saved = again.prospects[0]
    saved_reply = next(event for event in again.events if event.kind == "reply")
    assert saved_reply.task_id == again.task(saved, "S1").task_id
    assert again.task(saved, "Reply").task_id != again.task(saved, "S0").task_id
    assert any(row["body"] == "Test study only. 10% of the fixture group said yes." for row in again.drafts)


def test_reply_counts_only_the_tapped_step():
    from lead_desk.g3_logic import pilot_table

    desk, prospect = _started()
    prospect.batch = "pilot-1"
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="test note", version="A")
    desk.mark_sent(prospect, "S1", on=D, by="Gurpreet", text="test dm", version="A")
    desk.reply(prospect, "S1", on=D, by="Gurpreet", received_by="Gurpreet", how="DM", tone="positive")
    stats = pilot_table(desk, "pilot-1")
    assert "0 replied" in stats["by_step"]["S0"] or stats["by_step"]["S0"].endswith("0 replied)")
    assert "1 replied" in stats["by_step"]["S1"]
    assert "study" in stats["by_opener"]


def test_closed_person_blocks_a_different_row():
    desk = Desk()
    closed = Prospect(
        name="G2 Closed Row",
        batch="g2-test",
        person_id=42,
        status="closed",
        closed_on="2026-11-20",
    )
    closed.prospect_id = 9
    desk.prospects.append(closed)
    fresh = Prospect(name="G2 Other Row", batch="g2-test", person_id="42")
    with pytest.raises(StartRefused, match="closed"):
        desk.start(fresh, on=D, by="Gurpreet")
    other = Prospect(name="G2 Different Person", batch="g2-test", person_id=43)
    desk.start(other, on=D, by="Gurpreet")
    assert other.status == "active"


def _asleep(until: date):
    desk = Desk()
    prospect = Prospect(
        name="G2 Sleep Fixture",
        batch="g2-test",
        person_id=None,
        study="Test study only.",
    )
    desk.start(prospect, on=D, by="Gurpreet")
    desk.reply(prospect, "S0", on=D, by="Yiannis", received_by="Yiannis", how="email", tone="neutral")
    desk.choose_reply(prospect, "not now", on=D, by="Yiannis", sleep_until=until)
    return desk, prospect


def test_missed_s0_blocks_later_steps_until_it_is_sent():
    desk = Desk()
    prospect = Prospect(name="G2 Missed Fixture", batch="g2-test", person_id=None, company="Fixture Co")
    desk.start(prospect, on=D, by="Gurpreet")
    arrived = D + timedelta(days=4)
    desk.advance(arrived, by="Gurpreet")
    assert [task.step for _p, task in do_today(desk, "Gurpreet", arrived)] == ["S0"]
    assert [task.step for _p, task in waiting_on(desk, "Yiannis", arrived)] == ["S0"]
    assert pipeline_column(prospect, desk.tasks_for(prospect)) == "S0"
    assert desk.task(prospect, "S2").status == "waiting"
    assert desk.task(prospect, "S2").due_on == arrived
    assert desk.is_overdue(desk.task(prospect, "S0"), arrived) is True
    desk.mark_sent(prospect, "S0", on=arrived, by="Gurpreet", text="test note", version="A")
    s1 = desk.task(prospect, "S1")
    assert s1.status == "waiting"
    assert s1.due_on == arrived + timedelta(days=1)
    assert desk.task(prospect, "S2").status == "waiting"


def test_sent_s0_keeps_a_future_s2_date_and_moves_a_passed_one():
    kept = Desk()
    early = Prospect(name="G2 Future Step", batch="g2-test", person_id=None)
    kept.start(early, on=D, by="Gurpreet")
    kept.skip(early, "S1", reason="test skip", on=D, by="Gurpreet")
    kept.mark_sent(early, "S0", on=D, by="Gurpreet", text="test note", version="A")
    assert kept.task(early, "S2").due_on == D + timedelta(days=4)
    assert kept.task(early, "S2").status == "waiting"

    moved = Desk()
    late = Prospect(name="G2 Passed Step", batch="g2-test", person_id=None)
    moved.start(late, on=D, by="Gurpreet")
    moved.advance(D + timedelta(days=5), by="Gurpreet")
    assert moved.task(late, "S1").status == "waiting"
    assert moved.task(late, "S3").status == "waiting"
    assert pipeline_column(late, moved.tasks_for(late)) == "S0"
    moved.mark_sent(late, "S0", on=D + timedelta(days=5), by="Gurpreet", text="test note", version="A")
    assert moved.task(late, "S1").due_on == D + timedelta(days=6)
    assert moved.task(late, "S1").status == "waiting"
    dates = [task.due_on for task in moved.current_sequence(late) if task.due_on and task.status in ("due", "waiting")]
    assert len(dates) == len(set(dates))


def test_s1_is_due_the_day_after_s0_without_accepted():
    desk = Desk()
    prospect = Prospect(name="G2 Accept Fixture", batch="g2-test", person_id=None)
    desk.start(prospect, on=D, by="Gurpreet")
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="test note", version="A")
    assert desk.task(prospect, "S1").status == "waiting"
    assert desk.task(prospect, "S1").due_on == D + timedelta(days=1)
    desk.advance(D, by="Gurpreet")
    assert desk.task(prospect, "S1").status == "waiting"
    desk.advance(D + timedelta(days=1), by="Gurpreet")
    assert desk.task(prospect, "S1").status == "due"


def test_s2_is_due_two_days_after_the_message_and_a_reply_stops_it():
    sunday = date(2026, 11, 29)
    desk = Desk()
    prospect = Prospect(name="G2 Two Day Fixture", batch="g2-test", person_id=None)
    desk.start(prospect, on=sunday, by="Gurpreet")
    desk.mark_sent(prospect, "S0", on=sunday, by="Gurpreet", text="invite", version="A")
    desk.mark_sent(prospect, "S1", on=sunday, by="Gurpreet", text="message", version="A")
    s2 = desk.task(prospect, "S2")
    assert s2.due_on == date(2026, 12, 1)
    desk.advance(date(2026, 11, 30), by="Yiannis")
    assert s2.status == "waiting"
    assert do_today(desk, "Yiannis", date(2026, 11, 30)) == []
    desk.advance(date(2026, 12, 1), by="Yiannis")
    assert s2.status == "due"
    assert [task.step for _p, task in do_today(desk, "Yiannis", date(2026, 12, 1))] == ["S2"]

    stopped = Desk()
    quiet = Prospect(name="G2 Reply Stops S2", batch="g2-test", person_id=None)
    stopped.start(quiet, on=sunday, by="Gurpreet")
    stopped.mark_sent(quiet, "S0", on=sunday, by="Gurpreet", text="invite", version="A")
    stopped.mark_sent(quiet, "S1", on=sunday, by="Gurpreet", text="message", version="A")
    stopped.reply(quiet, "S1", on=date(2026, 11, 30), by="Yiannis", received_by="Yiannis", how="email", tone="neutral")
    stopped.advance(date(2026, 12, 1), by="Yiannis")
    assert stopped.task(quiet, "S2").status == "cancelled"
    assert do_today(stopped, "Yiannis", date(2026, 12, 1)) == []


def test_opening_the_day_twice_does_not_repeat_a_wake():
    desk, prospect = _asleep(D)
    assert desk.advance(D, by="Gurpreet") is True
    assert len([event for event in desk.events if event.kind == "wake"]) == 1
    assert desk.advance(D, by="Gurpreet") is False
    assert len([event for event in desk.events if event.kind == "wake"]) == 1
    assert prospect.status == "active"


def test_future_not_now_stays_asleep_until_advance():
    desk, prospect = _asleep(D + timedelta(days=10))
    before = [task.task_id for task in desk.tasks]
    assert desk.advance(D + timedelta(days=9), by="Yiannis") is False
    assert prospect.status == "not now"
    assert prospect.sleep_until == D + timedelta(days=10)
    assert [task.task_id for task in desk.tasks] == before
    assert do_today(desk, "Gurpreet", D + timedelta(days=9)) == []


def test_finished_reply_does_not_block_save_reply_after_wake(db_url):
    engine = create_engine(db_url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
        desk, prospect = _asleep(D + timedelta(days=10))
        save_g2_desk(conn, desk)
    with engine.connect() as conn:
        loaded = load_g2_desk(conn)
    person = next(item for item in loaded.prospects if item.name == "G2 Sleep Fixture")
    old_reply = loaded.task(person, "Reply")
    old_reply_id = old_reply.task_id
    assert loaded.advance(D + timedelta(days=9), by="Gurpreet") is False
    assert person.status == "not now"
    assert loaded.advance(D + timedelta(days=10), by="Gurpreet") is True
    assert person.status == "active"
    assert person.kind == "warm"
    assert person.sleep_until is None
    assert loaded.task(person, "S0").status == "due"
    assert "W1" not in {task.step for task in loaded.tasks_for(person)}
    assert old_reply.status == "done"
    with engine.begin() as conn:
        save_g2_desk(conn, loaded)
    with engine.connect() as conn:
        again = load_g2_desk(conn)
    woken = next(item for item in again.prospects if item.name == "G2 Sleep Fixture")
    assert woken.status == "active"
    kept = again.task(woken, "Reply")
    assert kept.task_id == old_reply_id
    assert kept.status == "done"
    new_reply = again.reply(
        woken, "S0", on=D + timedelta(days=10), by="Gurpreet", received_by="Gurpreet", how="DM", tone="neutral"
    )
    assert new_reply.task_id != old_reply_id
    assert new_reply.status == "due"
    reply_event = next(event for event in again.events if event.kind == "reply" and not getattr(event, "stored", False))
    tapped = max(
        (task for task in again.tasks_for(woken) if task.step == "S0"),
        key=lambda task: task.task_id or 0,
    )
    assert reply_event.task_id == tapped.task_id
    assert reply_event.task_id != old_reply_id
    with pytest.raises(StartRefused, match="already has a Reply card"):
        again.reply(woken, "S0", on=D + timedelta(days=10), by="Gurpreet", received_by="Gurpreet", how="DM", tone="neutral")
    again.choose_reply(woken, "meeting booked", on=D + timedelta(days=10), by="Gurpreet")
    replies = [task for task in again.tasks_for(woken) if task.step == "Reply"]
    assert len(replies) == 2
    assert next(task for task in replies if task.task_id == old_reply_id).status == "done"
    assert next(task for task in replies if task.task_id == new_reply.task_id).status == "done"
    assert woken.status == "meeting"


def test_not_now_and_close_act_on_the_new_reply():
    for outcome, status in (("not now", "not now"), ("close", "closed")):
        desk, prospect = _asleep(D + timedelta(days=3))
        old = desk.task(prospect, "Reply")
        assert desk.advance(D + timedelta(days=3), by="Yiannis") is True
        new = desk.reply(
            prospect, "S0", on=D + timedelta(days=3), by="Yiannis", received_by="Yiannis", how="email", tone="neutral"
        )
        if outcome == "not now":
            desk.choose_reply(
                prospect, outcome, on=D + timedelta(days=3), by="Yiannis", sleep_until=D + timedelta(days=20)
            )
            assert prospect.sleep_until == D + timedelta(days=20)
        else:
            desk.choose_reply(prospect, outcome, on=D + timedelta(days=3), by="Yiannis")
        assert old.status == "done"
        assert new.status == "done"
        assert prospect.status == status
        with pytest.raises(StartRefused, match="no open Reply"):
            desk.choose_reply(prospect, "close", on=D + timedelta(days=3), by="Yiannis")


def test_nudge_and_sunday_summary_do_not_need_a_schedule():
    assert nudge_line(to_send=3, replies=1, overdue=1, link="https://example.test/today") == (
        "Today: 3 to send, 1 reply, 1 overdue https://example.test/today"
    )
    summary = sunday_summary([])
    assert summary.count("\n") == 4
    assert "Not sent." in summary
    assert "people table" not in summary.casefold() or "No people-table" in summary
