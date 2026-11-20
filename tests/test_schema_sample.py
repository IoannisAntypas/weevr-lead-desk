"""A real radar.db shape: official schema, synthetic sample, human edits survive."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import create_engine

from lead_desk.actions import drop_entity, get_pipeline, log_contact, save_pipeline
from lead_desk.seed import load_sample
from lead_desk.urls import to_sqlalchemy
from sync.sqlite_io import write_schema_sqlite
from sync.upsert import upsert_radar

USER = {"email": "yiannis@weevr.io", "name": "Yiannis", "role": "admin"}
SCHEMA = Path(__file__).resolve().parents[1] / "sync" / "radar_schema.sql"


def _with_sales_columns(data: dict) -> dict:
    """The sample has no opportunities. Add one so human columns on that table are proven ignored."""
    copied = {key: list(value) if isinstance(value, list) else value for key, value in data.items()}
    copied["opportunities"] = [
        {
            "opp_id": 1,
            "series_id": 1,
            "business": "Weevr",
            "window_start": "2026-11-01",
            "window_end": "2026-12-15",
            "person_id": data["people"][0]["person_id"],
            "status": "contact now",
            "owner": "DO_NOT_COPY",
            "contacted_date": "2026-01-01",
            "outcome": "DO_NOT_COPY",
            "notes": "DO_NOT_COPY",
            "email_subject": "The regional cut",
            "email_body": "Hello, the regional cut is still missing.",
            "linkedin_note": "The regional cut is the one to publish.",
        }
    ]
    copied["contact_log"] = [
        {
            "contact_id": 1,
            "name": "DO_NOT_COPY",
            "company": "Acme Advisory",
            "date": "2026-11-01",
            "business": "Weevr",
            "source": "radar.db",
        }
    ]
    return copied


def test_schema_sample_preserves_human_fields(db_url, tmp_path: Path):
    data = _with_sales_columns(load_sample())
    first = tmp_path / "radar.db"
    write_schema_sqlite(first, data, SCHEMA)
    # The file really is the Study Radar schema, including the late-added columns.
    with sqlite3.connect(first) as conn:
        series_cols = [row[1] for row in conn.execute("PRAGMA table_info(series)")]
        study_cols = [row[1] for row in conn.execute("PRAGMA table_info(studies)")]
        people_cols = [row[1] for row in conn.execute("PRAGMA table_info(people)")]
    for column in ("last_p_precision", "next_p_precision", "repeatable", "tier", "new_in_2026"):
        assert column in series_cols
    for column in ("cuts_shown", "cuts_missing", "questionnaire", "date_precision", "sample_n", "sample_qualifier", "sample_unit", "sample_note"):
        assert column in study_cols
    for column in ("contact_group", "budget_holder", "status"):
        assert column in people_cols

    summary = upsert_radar(first, db_url, sleeper=lambda _s: None)
    assert summary["new"] > 0
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        stored = conn.execute(
            """
            SELECT last_p_precision, next_p_precision, repeatable, tier, new_in_2026
            FROM series WHERE series_id = 1
            """
        ).fetchone()
        study = conn.execute(
            """
            SELECT cuts_shown, cuts_missing, questionnaire, date_precision, sample_n, sample_qualifier, sample_unit, sample_note
            FROM studies WHERE series_id = 1 ORDER BY study_id LIMIT 1
            """
        ).fetchone()
        person = conn.execute(
            "SELECT contact_group, budget_holder, status FROM people ORDER BY person_id LIMIT 1"
        ).fetchone()
        assert conn.execute("SELECT count(*) AS n FROM contact_log").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM pipeline").fetchone()["n"] == 0
        draft = conn.execute("SELECT email_subject, radar_status FROM opportunities").fetchone()
    assert stored["last_p_precision"] == "day"
    assert stored["tier"] == "Tier 1"
    assert stored["new_in_2026"] == "yes"
    assert study["sample_n"] is not None
    assert study["sample_qualifier"]
    assert person["contact_group"] in {"A", "B", "C", "D", "Context"}
    assert draft["email_subject"] == "The regional cut"
    assert draft["radar_status"] == "contact now"

    engine = create_engine(to_sqlalchemy(db_url), pool_pre_ping=True)
    with engine.begin() as conn:
        save_pipeline(
            conn,
            USER,
            1,
            "Weevr",
            {
                "stage": "Meeting",
                "owner": "Yiannis",
                "notes": "Bring the one-pager",
                "contacted_date": date(2026, 11, 12),
            },
        )
        log_contact(
            conn,
            USER,
            name="Sample Person 1",
            contact_date=date(2026, 11, 10),
            business="Weevr",
            person_id=data["people"][0]["person_id"],
            series_id=1,
            company_id=1,
            company="Acme Advisory",
            note="Sent the outlook note.",
        )
        drop_entity(conn, USER, entity_type="series", entity_id=4, reason="Not relevant", note="In-house team")

    changed = _with_sales_columns(load_sample())
    changed["series"][0]["name"] = "Acme Advisory CEO Outlook (renamed)"
    changed["opportunities"][0]["email_subject"] = "Updated subject"
    changed["opportunities"][0]["owner"] = "Someone Else"
    second = tmp_path / "radar-v2.db"
    write_schema_sqlite(second, changed, SCHEMA)
    again = upsert_radar(second, db_url, sleeper=lambda _s: None)
    assert again["updated"] >= 1

    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Meeting"
    assert pipeline["owner"] == "Yiannis"
    assert pipeline["notes"] == "Bring the one-pager"
    assert pipeline["contacted_date"] == date(2026, 11, 12)
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        assert conn.execute("SELECT name FROM series WHERE series_id = 1").fetchone()["name"].endswith("(renamed)")
        assert conn.execute("SELECT email_subject FROM opportunities").fetchone()["email_subject"] == "Updated subject"
        contact = conn.execute("SELECT name, note FROM contact_log").fetchone()
        drop = conn.execute(
            "SELECT entity_id, reason, note, active FROM drops WHERE entity_type = 'series'"
        ).fetchone()
    assert contact == {"name": "Sample Person 1", "note": "Sent the outlook note."}
    assert drop["entity_id"] == 4
    assert drop["reason"] == "Not relevant"
    assert drop["note"] == "In-house team"
    assert drop["active"] is True
