"""Lapsed series can be listed, added from, and restored. Page load starts no one."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import create_engine, text

from lead_desk.actions import AUTO_LAPSE_DAYS, materialize_auto_lapses, restore_entity
from lead_desk.add_person import add_person_to_contact_now
from lead_desk.g2_store import load_g2_desk
from lead_desk.lapsed import lapsed_series
from lead_desk.migrate import split_sql
from lead_desk.people_list import timing_tags_text
from lead_desk.queries import load_desk

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 30)


def test_list_and_search():
    overdue_on = TODAY - timedelta(days=AUTO_LAPSE_DAYS + 20)
    desk = {
        "companies": [
            {"company_id": 1, "name": "Northline"},
            {"company_id": 2, "name": "Harbor"},
        ],
        "series": [
            {"series_id": 1, "company_id": 1, "name": "Consumer Tracker", "next_p": overdue_on.isoformat()},
            {"series_id": 2, "company_id": 2, "name": "Rates Survey", "next_p": overdue_on.isoformat()},
            {"series_id": 3, "company_id": 1, "name": "Still current", "next_p": TODAY.isoformat()},
        ],
        "studies": [
            {"study_id": 1, "series_id": 1, "p_date": "2024-01-01", "key_finding": "Old"},
            {"study_id": 2, "series_id": 1, "p_date": "2025-06-15", "key_finding": "Newer"},
        ],
        "people": [
            {
                "person_id": 7,
                "company_id": 1,
                "series_id": 1,
                "name": "Ada North",
                "title": "Director",
                "contact_group": "A",
                "linkedin_url": "https://linkedin.example/ada",
            }
        ],
        "drops": [
            {"drop_id": 10, "entity_type": "series", "entity_id": 1, "reason": "Lapsed (auto)", "active": True},
            {"drop_id": 11, "entity_type": "series", "entity_id": 2, "reason": "Not relevant", "active": True},
            {"drop_id": 12, "entity_type": "series", "entity_id": 3, "reason": "Lapsed (auto)", "active": False},
        ],
    }
    rows = lapsed_series(desk, TODAY)
    assert [row["series"] for row in rows] == ["Consumer Tracker"]
    row = rows[0]
    assert row["firm"] == "Northline"
    assert row["last_edition"] == date(2025, 6, 15)
    assert row["next_on"] == overdue_on
    assert row["days_overdue"] == (TODAY - overdue_on).days
    assert row["people"][0]["name"] == "Ada North"
    assert row["people"][0]["study"] == "Newer"
    assert lapsed_series(desk, TODAY, "harbor") == []
    assert lapsed_series(desk, TODAY, "consumer")[0]["series_id"] == 1
    assert "180 days" in timing_tags_text(TODAY)
    assert "Lapsed series" in timing_tags_text(TODAY)


def test_add_from_lapsed_starts_only_on_click_and_restore_survives(db_url):
    engine = _engine_with_g2(db_url)
    overdue_on = TODAY - timedelta(days=AUTO_LAPSE_DAYS + 20)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (company_id, name) VALUES (1, 'Northline')"))
        conn.execute(
            text(
                """
                INSERT INTO series (series_id, company_id, name, next_p, status)
                VALUES (1, 1, 'Consumer Tracker', :next_p, 'active')
                """
            ),
            {"next_p": overdue_on},
        )
        conn.execute(
            text(
                """
                INSERT INTO studies (study_id, series_id, p_date, key_finding)
                VALUES (1, 1, '2025-06-15', 'Newer')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO people (
                    person_id, company_id, series_id, name, title, contact_group, linkedin_url
                ) VALUES (7, 1, 1, 'Ada North', 'Director', 'A', 'https://linkedin.example/ada')
                """
            )
        )
        materialize_auto_lapses(conn, TODAY)
    with engine.connect() as conn:
        desk_rows = load_desk(conn)
        listed = lapsed_series(desk_rows, TODAY)
        assert len(listed) == 1
        assert listed[0]["people"][0]["name"] == "Ada North"
        assert conn.execute(text("SELECT count(*) FROM prospects")).scalar() == 0
        g2 = load_g2_desk(conn)
    with engine.begin() as conn:
        add_person_to_contact_now(conn, g2, listed[0]["people"][0], TODAY, "Yiannis")
    with engine.connect() as conn:
        again = load_g2_desk(conn)
        assert len(again.prospects) == 1
        assert again.prospects[0].started_on == TODAY
        s0 = next(task for task in again.tasks if task.step == "S0")
        assert s0.owner == "Gurpreet"
        assert s0.due_on == TODAY
        drop = conn.execute(
            text(
                """
                SELECT drop_id, active FROM drops
                WHERE entity_type = 'series' AND entity_id = 1 AND reason = 'Lapsed (auto)'
                """
            )
        ).mappings().one()
        assert drop["active"] is True
    with engine.begin() as conn:
        restore_entity(conn, {"email": "local@example.com", "name": "Yiannis"}, int(drop["drop_id"]))
        materialize_auto_lapses(conn, TODAY)
    with engine.connect() as conn:
        active = conn.execute(
            text(
                """
                SELECT count(*) FROM drops
                WHERE entity_type = 'series' AND entity_id = 1 AND reason = 'Lapsed (auto)' AND active
                """
            )
        ).scalar()
        ended = conn.execute(
            text(
                """
                SELECT active, restored_by FROM drops
                WHERE entity_type = 'series' AND entity_id = 1 AND reason = 'Lapsed (auto)'
                """
            )
        ).mappings().one()
        assert active == 0
        assert ended["active"] is False
        assert ended["restored_by"] == "Yiannis"
        assert conn.execute(text("SELECT count(*) FROM prospects")).scalar() == 1
        assert lapsed_series(load_desk(conn), TODAY) == []


def _engine_with_g2(url: str):
    engine = create_engine(url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
    return engine
