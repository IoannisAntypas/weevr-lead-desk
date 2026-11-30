"""Study panel, prepared drafts, panels, and close. Inspect starts no one."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, text

from lead_desk.add_person import add_person_to_contact_now
from lead_desk.g2_engine import Desk
from lead_desk.g2_store import load_g2_desk
from lead_desk.g3_logic import contact_panels
from lead_desk.g3_view import REPLIES_EMPTY, clear_open_card
from lead_desk.migrate import split_sql
from lead_desk.people_list import contact_people, person_key_text
from lead_desk.prepared import card_versions
from lead_desk.queries import load_desk
from lead_desk.study_panel import RECHECK, study_facts

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 30)


def test_study_panel_reads_live_fields_and_blanks():
    facts = study_facts(
        {
            "title": "Fall report",
            "p_date": "2026-07-29",
            "key_finding": "Spending held up.",
            "sample_n": 2000,
            "sample_size": "2,000",
            "respondent_type": "consumers",
            "markets": "US",
            "partner": "None",
            "cuts_shown": "age",
            "cuts_missing": "",
            "fieldwork_dates": "June 2026",
            "url": "",
        },
        "https://northline.example/tracker",
    )
    assert facts["name"] == "Fall report"
    assert facts["finding"] == "Spending held up."
    assert facts["partner"] == "No partner listed"
    assert facts["cuts_missing"] == RECHECK
    assert facts["url"] == "https://northline.example/tracker"
    assert facts["sample"] == "2,000"
    empty = study_facts({}, None)
    assert empty["finding"] == RECHECK
    assert empty["published"] == RECHECK
    assert empty["url"] == ""


def test_missing_partner_is_listed_and_matching_sample_shows_once():
    for partner in (None, "", "None", "NONE", " none "):
        assert study_facts({"partner": partner}, None)["partner"] == "No partner listed"
    assert study_facts({"partner": "Acme"}, None)["partner"] == "Acme"
    assert study_facts({"markets": ""}, None)["markets"] == RECHECK
    assert study_facts({"sample_n": 1200, "sample_size": "1,200"}, None)["sample"] == "1,200"
    assert study_facts({"sample_n": 1200, "sample_size": "800"}, None)["sample"] == "1200 · 800"


def test_inspect_starts_no_one(db_url):
    engine = _engine_with_g2(db_url)
    _insert_ada(engine)
    with engine.connect() as conn:
        row = contact_people(load_desk(conn), TODAY)[0]
        before = conn.execute(text("SELECT count(*) FROM prospects")).scalar()
    study_facts({"title": row["series"], "key_finding": row["study"]}, None)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM prospects")).scalar() == before == 0


def test_close_clears_open_state():
    state = {"g3_open": 4}
    clear_open_card(state)
    assert state["g3_open"] is None


def test_panel_counts_split_overdue_and_today():
    from datetime import timedelta

    from lead_desk.g2_engine import Prospect

    desk = Desk()
    prospect = Prospect(name="Ada", batch="", person_id=1, company_id=1, company="Northline")
    desk.start(prospect, on=TODAY - timedelta(days=1), by="Yiannis")
    panels = contact_panels(desk, "Gurpreet", TODAY)
    assert len(panels["do_now"]) == 1
    assert panels["do_now"][0][1].step == "S0"
    assert panels["do_today"] == []
    assert panels["replies"] == []
    assert REPLIES_EMPTY.startswith("Replies show up here")


def test_prepared_drafts_on_add_and_live_on_render(db_url):
    engine = _engine_with_g2(db_url)
    _insert_ada(engine)
    key = person_key_text("Ada North", 1)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO prepared_drafts (person_key, series_id, step, version, subject, body, written_by)
                VALUES
                    (:key, 1, 'S1', 'A', NULL, 'Version A of the first message.', 'Gurpreet'),
                    (:key, 1, 'S1', 'B', NULL, 'Version B of the first message.', 'Gurpreet')
                """
            ),
            {"key": key},
        )
        row = contact_people(load_desk(conn), TODAY)[0]
        desk = load_g2_desk(conn)
        add_person_to_contact_now(conn, desk, row, TODAY, "Yiannis")
    with engine.connect() as conn:
        saved = load_g2_desk(conn)
    prospect = saved.prospects[0]
    s0 = next(task for task in saved.tasks if task.step == "S0")
    s1 = next(task for task in saved.tasks if task.step == "S1")
    s0_versions, s0_fallback = card_versions(saved, s0, [])
    assert s0_fallback is True
    assert s0_versions == {}
    assert s0.draft == ""
    s1_versions, s1_fallback = card_versions(saved, s1, [])
    assert s1_fallback is False
    assert s1_versions["A"]["body"] == "Version A of the first message."
    assert s1_versions["B"]["body"] == "Version B of the first message."
    s2 = next(task for task in saved.tasks if task.step == "S2")
    before_live, before_flag = card_versions(saved, s2, [])
    assert before_flag is True
    assert "Spending held up." in (before_live.get("A") or {}).get("body", "") or s2.draft
    live = [
        {
            "person_key": key,
            "step": "S2",
            "version": "A",
            "subject": "Hello",
            "body": "Prepared after add.",
            "active": True,
        }
    ]
    after, flag = card_versions(saved, s2, live)
    assert flag is False
    assert after["A"]["body"] == "Prepared after add."
    assert prospect.started_on == TODAY
    sql = (ROOT / "migrations" / "009_prepared_drafts.sql").read_text(encoding="utf-8")
    upper = sql.upper()
    assert "CREATE TABLE IF NOT EXISTS PREPARED_DRAFTS" in upper
    assert "DROP " not in upper
    assert "DELETE " not in upper
    assert "ALTER " not in upper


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
                INSERT INTO series (series_id, company_id, name, next_p, status, landing_url)
                VALUES (1, 1, 'Tracker', '2027-02-01', 'active', 'https://northline.example/tracker')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO studies (study_id, series_id, p_date, key_finding, title)
                VALUES (1, 1, '2026-07-29', 'Spending held up.', 'Fall report')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO people (person_id, company_id, series_id, name, title, contact_group, status)
                VALUES (1, 1, 1, 'Ada North', 'Director', 'A', 'current')
                """
            )
        )
