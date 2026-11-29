"""Tags and sort for the read-only people list. Nobody is started."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import create_engine, text

from lead_desk.logic import LONDON
from lead_desk.migrate import split_sql
from lead_desk.people_list import add_calendar_months, contact_people, last_study_words, next_study_tag
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 29)
EXACT_60 = date(2027, 1, 28)
DAY_BEFORE_60 = date(2027, 1, 27)
EXACT_5_MONTHS = date(2027, 4, 29)
DAY_AFTER_5_MONTHS = date(2027, 4, 30)


def test_window_on_29_nov_2026_matches_the_calendar():
    assert TODAY + __import__("datetime").timedelta(days=60) == EXACT_60
    assert add_calendar_months(TODAY, 5) == EXACT_5_MONTHS
    assert next_study_tag(EXACT_60, TODAY) == "Contact now"
    assert next_study_tag(EXACT_5_MONTHS, TODAY) == "Contact now"
    assert next_study_tag(DAY_BEFORE_60, TODAY) == "Too soon"
    assert next_study_tag(DAY_AFTER_5_MONTHS, TODAY) == "Later"
    assert next_study_tag(date(2026, 11, 28), TODAY) == "Date passed"
    assert next_study_tag(TODAY, TODAY) == "Too soon"
    assert next_study_tag(None, TODAY) == "No date"


def test_short_months_clamp_the_five_month_edge():
    assert add_calendar_months(date(2026, 1, 31), 5) == date(2026, 6, 30)
    assert next_study_tag(date(2026, 6, 30), date(2026, 1, 31)) == "Contact now"
    assert next_study_tag(date(2026, 7, 1), date(2026, 1, 31)) == "Later"


def test_last_study_is_plain_words():
    assert last_study_words(date(2026, 7, 29), TODAY) == "4 months ago"
    assert last_study_words(date(2026, 11, 28), TODAY) == "1 day ago"
    assert last_study_words(TODAY, TODAY) == "today"
    assert last_study_words(date(2025, 11, 29), TODAY) == "1 year ago"


def test_a_then_b_then_everyone_else_and_one_row_per_person():
    rows = contact_people(
        _desk(
            series=[
                _series(1, "Sooner", EXACT_60, "active"),
                _series(2, "Later series", date(2027, 3, 1), "active"),
                _series(3, "Context series", EXACT_60, "active"),
            ],
            people=[
                _person(1, "Bea", 1, "B", title="Editor"),
                _person(2, "Ann", 2, "A", title="Director"),
                _person(3, "Ann", 1, "A", title="Director"),
                _person(4, "Cara", 3, "Context", title="Advisor"),
            ],
            studies=[
                _study(1, 1, date(2026, 7, 1)),
                _study(2, 2, date(2026, 10, 1)),
                _study(3, 3, date(2026, 8, 1)),
            ],
        ),
        TODAY,
    )
    assert [row["name"] for row in rows] == ["Ann", "Bea", "Cara"]
    ann = rows[0]
    assert ann["series"] == "Sooner"
    assert ann["series_id"] == 1
    assert ann["role"] == "A"
    assert ann["next_study"] == "Contact now"
    assert ann["ranked"] is True
    assert rows[1]["role"] == "B"
    assert rows[1]["ranked"] is True
    assert rows[2]["role"] == "Context"
    assert rows[2]["ranked"] is False
    assert rows[2]["next_study"] == "Contact now"


def test_same_date_puts_the_more_recent_last_study_first():
    rows = contact_people(
        _desk(
            series=[
                _series(1, "Older edition", EXACT_60, "active"),
                _series(2, "Newer edition", EXACT_60, "active"),
            ],
            people=[
                _person(1, "Older", 1, "A"),
                _person(2, "Newer", 2, "A"),
            ],
            studies=[
                _study(1, 1, date(2026, 5, 1)),
                _study(2, 2, date(2026, 10, 1)),
            ],
        ),
        TODAY,
    )
    assert [row["name"] for row in rows] == ["Newer", "Older"]
    assert rows[0]["last_study"] == "1 month ago"


def test_blocked_series_is_not_the_contact_now_series():
    rows = contact_people(
        _desk(
            series=[
                _series(1, "Too small", EXACT_60, "below threshold"),
                _series(2, "Dropped tracker", EXACT_60, "active"),
                _series(3, "Lapsed tracker", EXACT_60, "active"),
                _series(4, "Usable later", date(2027, 6, 1), "active"),
                _series(5, "Usable now", EXACT_5_MONTHS, "active"),
            ],
            people=[
                _person(1, "Small", 1, "A"),
                _person(2, "Small", 4, "B"),
                _person(3, "Gone", 2, "A"),
                _person(4, "Lapsed", 3, "A"),
                _person(5, "Kept", 5, "A"),
            ],
            studies=[_study(1, 5, date(2026, 9, 29))],
            drops=[
                {"entity_type": "series", "entity_id": 2, "reason": "Not relevant", "active": True},
                {"entity_type": "series", "entity_id": 3, "reason": "Lapsed (auto)", "active": True},
            ],
        ),
        TODAY,
    )
    by_name = {row["name"]: row for row in rows}
    assert by_name["Small"]["series"] == "Usable later"
    assert by_name["Small"]["next_study"] == "Later"
    assert by_name["Small"]["ranked"] is False
    assert by_name["Gone"]["next_study"] == "Dropped"
    assert by_name["Gone"]["ranked"] is False
    assert by_name["Lapsed"]["next_study"] == "Lapsed"
    assert by_name["Lapsed"]["ranked"] is False
    assert by_name["Kept"]["next_study"] == "Contact now"
    assert by_name["Kept"]["ranked"] is True
    assert [row["name"] for row in rows if row["ranked"]] == ["Kept"]


def test_former_and_moved_stay_visible_and_unranked():
    rows = contact_people(
        _desk(
            series=[_series(1, "Tracker", EXACT_60, "active")],
            people=[
                _person(1, "Ada", 1, "A", status="former"),
                _person(2, "Mo", 1, "B", status="moved"),
            ],
        ),
        TODAY,
    )
    assert {row["name"] for row in rows} == {"Ada", "Mo"}
    assert all(row["ranked"] is False for row in rows)
    assert all(row["next_study"] == "Contact now" for row in rows)


def test_found_uses_the_earliest_sync_run():
    rows = contact_people(
        _desk(
            series=[_series(1, "Tracker", EXACT_60, "active"), _series(2, "Other", EXACT_60, "active")],
            people=[
                _person(1, "Ada", 1, "A", first_seen_run_id=2),
                _person(2, "Ada", 2, "A", first_seen_run_id=1),
            ],
            runs=[
                {"run_id": 1, "started_at": datetime(2026, 3, 2, 9, 0, tzinfo=LONDON)},
                {"run_id": 2, "started_at": datetime(2026, 8, 1, 9, 0, tzinfo=LONDON)},
            ],
        ),
        TODAY,
    )
    assert len(rows) == 1
    assert rows[0]["found"] == "Mar 2, 2026"


def test_rendering_the_list_does_not_write_g2_tables(db_url):
    from streamlit.testing.v1 import AppTest

    from lead_desk.model import build_model
    from lead_desk.queries import load_desk

    engine = create_engine(db_url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
        conn.execute(
            text(
                """
                INSERT INTO companies (company_id, name) VALUES (1, 'Northline')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO series (series_id, company_id, name, next_p, status)
                VALUES (1, 1, 'Tracker', '2027-02-01', 'active')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO studies (study_id, series_id, p_date) VALUES (1, 1, '2026-07-29')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO people (person_id, company_id, series_id, name, contact_group, first_seen_run_id)
                VALUES (1, 1, 1, 'Ada North', 'A', 1)
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO sync_runs (run_id, started_at, finished_at)
                VALUES (1, '2026-03-02T09:00:00Z', '2026-03-02T09:05:00Z')
                """
            )
        )
    before = _g2_counts(engine)
    with engine.connect() as conn:
        model = build_model(load_desk(conn), TODAY)
    rows = model["contact_people"]
    assert rows and rows[0]["name"] == "Ada North"
    assert "def start" not in (ROOT / "lead_desk" / "people_list.py").read_text(encoding="utf-8")
    assert ".start(" not in (ROOT / "lead_desk" / "views.py").read_text(encoding="utf-8").split("def render_contact_people")[1].split("def render_people")[0]

    def page(shown):
        import streamlit as st

        from lead_desk.views import render_contact_people

        render_contact_people(shown)

    app = AppTest.from_function(page, args=(rows,)).run()
    assert not app.exception
    shown = " ".join(item.value for item in app.caption)
    assert "These people are not started on the outreach sequence." in shown
    assert "1 person." in shown
    assert _g2_counts(engine) == before


def _g2_counts(engine) -> dict:
    names = ("prospects", "tasks", "drafts", "events", "contact_history", "connections")
    found = {}
    with engine.connect() as conn:
        for name in names:
            found[name] = conn.execute(text(f"SELECT count(*) FROM {name}")).scalar()
    return found


def _desk(*, series, people, studies=None, drops=None, runs=None):
    return {
        "companies": [{"company_id": 1, "name": "Northline"}],
        "series": series,
        "studies": studies or [],
        "people": people,
        "drops": drops or [],
        "runs": runs
        or [{"run_id": 1, "started_at": datetime(2026, 3, 2, 9, 0, tzinfo=LONDON)}],
    }


def _series(series_id, name, next_on, status):
    return {
        "series_id": series_id,
        "company_id": 1,
        "name": name,
        "next_p": next_on.isoformat(),
        "status": status,
    }


def _person(person_id, name, series_id, group, title="Researcher", status="current", first_seen_run_id=1):
    return {
        "person_id": person_id,
        "company_id": 1,
        "series_id": series_id,
        "name": name,
        "title": title,
        "contact_group": group,
        "status": status,
        "first_seen_run_id": first_seen_run_id,
    }


def _study(study_id, series_id, published):
    return {"study_id": study_id, "series_id": series_id, "p_date": published.isoformat()}
