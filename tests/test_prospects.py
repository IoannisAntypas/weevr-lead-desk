"""Add and hide are explicit. Opening the list starts no one."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, text

from lead_desk.add_person import add_person_to_contact_now
from lead_desk.g2_engine import Desk
from lead_desk.g2_store import load_g2_desk
from lead_desk.hidden import hidden_keys, hide_person, unhide_person
from lead_desk.migrate import split_sql
from lead_desk.people_list import contact_people, next_study_tag, timing_tags_text, timing_window
from lead_desk.prospects_view import prospects_for_list

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 29)


def test_prospects_and_hidden_do_not_render_exports(monkeypatch):
    import lead_desk.ui as ui

    calls = []
    monkeypatch.setattr(ui, "render_exports", lambda model: calls.append("exports"))
    monkeypatch.setattr(ui, "render_prospects", lambda *args, **kwargs: calls.append("prospects"))
    monkeypatch.setattr(ui, "render_hidden_archive", lambda *args, **kwargs: calls.append("hidden"))
    ui._show_view("Prospects", {}, None, None, "Yiannis", lambda: None)
    ui._show_view("Hidden", {}, None, None, "Yiannis", lambda: None)
    assert calls == ["prospects", "hidden"]
    assert "exports" not in calls


def test_timing_text_uses_the_live_window():
    start, end = timing_window(TODAY)
    assert start == date(2027, 1, 28)
    assert end == date(2027, 4, 29)
    text = timing_tags_text(TODAY)
    assert "Jan 28, 2027" in text
    assert "Apr 29, 2027" in text
    assert "never block Add to Contact now" in text
    assert "listed alphabetically below" in text
    assert "Contact now series that can be ranked" in text
    assert "series.next_p" in text
    assert "studies.p_date" in text
    assert next_study_tag(start, TODAY) == "Contact now"
    assert next_study_tag(end, TODAY) == "Contact now"
    assert next_study_tag(start - __import__("datetime").timedelta(days=1), TODAY) == "Too soon"
    assert next_study_tag(end + __import__("datetime").timedelta(days=1), TODAY) == "Later"


def test_add_creates_the_prospect_and_s0_only_when_called(db_url):
    engine = _engine_with_g2(db_url)
    _insert_ada(engine)
    with engine.connect() as conn:
        from lead_desk.queries import load_desk

        row = contact_people(load_desk(conn), TODAY)[0]
        before = _count(conn, "prospects")
        assert before == 0
        desk = load_g2_desk(conn)
    assert prospects_for_list([row], desk, set()) == [row]
    with engine.begin() as conn:
        add_person_to_contact_now(conn, desk, row, TODAY, "Yiannis")
    with engine.connect() as conn:
        again = load_g2_desk(conn)
    assert len(again.prospects) == 1
    prospect = again.prospects[0]
    assert prospect.name == "Ada North"
    assert prospect.started_on == TODAY
    assert prospect.person_id == 1
    s0 = next(task for task in again.tasks if task.step == "S0")
    assert s0.owner == "Gurpreet"
    assert s0.status == "due"
    assert s0.due_on == TODAY
    assert prospects_for_list([row], again, set()) == []


def test_loading_the_list_starts_no_one(db_url):
    engine = _engine_with_g2(db_url)
    _insert_ada(engine)
    with engine.connect() as conn:
        from lead_desk.queries import load_desk

        rows = contact_people(load_desk(conn), TODAY)
        desk = load_g2_desk(conn)
        prospects_for_list(rows, desk, set())
        assert _count(conn, "prospects") == 0
        assert _count(conn, "tasks") == 0
        assert _count(conn, "events") == 0


def test_hide_and_unhide(db_url):
    engine = create_engine(db_url)
    row = {"person_key": "1|ada north", "person_id": 1, "name": "Ada North", "company": "Northline"}
    with engine.begin() as conn:
        hide_person(conn, row, "Yiannis")
    with engine.connect() as conn:
        assert hidden_keys(conn) == {"1|ada north"}
        assert prospects_for_list([{"person_key": "1|ada north", "person_id": 1, "person_ids": [1]}], Desk(), hidden_keys(conn)) == []
    with engine.begin() as conn:
        unhide_person(conn, "1|ada north")
    with engine.connect() as conn:
        assert hidden_keys(conn) == set()
    sql = (ROOT / "migrations" / "008_hidden_people.sql").read_text(encoding="utf-8")
    upper = sql.upper()
    assert "DROP " not in upper
    assert "DELETE " not in upper
    assert "CREATE TABLE IF NOT EXISTS HIDDEN_PEOPLE" in upper


def _engine_with_g2(url: str):
    engine = create_engine(url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
    return engine


def _insert_ada(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (company_id, name) VALUES (1, 'Northline')"))
        conn.execute(
            text(
                """
                INSERT INTO series (series_id, company_id, name, next_p, status)
                VALUES (1, 1, 'Tracker', '2027-02-01', 'active')
                """
            )
        )
        conn.execute(text("INSERT INTO studies (study_id, series_id, p_date, key_finding) VALUES (1, 1, '2026-07-29', 'Spending held up.')"))
        conn.execute(
            text(
                """
                INSERT INTO people (person_id, company_id, series_id, name, title, contact_group, status)
                VALUES (1, 1, 1, 'Ada North', 'Director', 'A', 'current')
                """
            )
        )


def _count(conn, table: str) -> int:
    return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
