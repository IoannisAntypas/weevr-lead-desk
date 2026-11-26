from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import create_engine

from lead_desk.actions import drop_entity, get_pipeline, log_contact, restore_entity, save_pipeline
from lead_desk.queries import audit_for_series, load_desk
from lead_desk.urls import to_sqlalchemy
from sync.readback import collect_readback
from sync.transport import PsycopgTransport
from sync.plan import build_statements
from sync.sqlite_io import load_radar_sqlite, write_radar_sqlite
from sync.upsert import upsert_radar
from tests.fixtures import USER, base_radar, write_base, write_changed


def _engine(url):
    return create_engine(to_sqlalchemy(url), pool_pre_ping=True)


def _rows(url, sql):
    with psycopg.connect(url, row_factory=dict_row) as conn:
        return conn.execute(sql).fetchall()


def test_upsert_preserves_human_fields(db_url, tmp_path: Path):
    first = write_base(tmp_path / "v1.db")
    summary = upsert_radar(first, db_url, transport="psycopg", sleeper=lambda _s: None)
    assert summary["new"] == 5
    assert summary["updated"] == 0
    assert summary["unchanged"] == 0

    # The sqlite file carries sales columns and a contact_log. Neither is imported.
    assert _rows(url := db_url, "SELECT * FROM pipeline") == []
    assert _rows(url, "SELECT * FROM contact_log") == []
    opportunity = _rows(url, "SELECT radar_status, email_subject FROM opportunities")[0]
    assert opportunity["radar_status"] == "contact now"
    assert opportunity["email_subject"] == "The income cut"

    engine = _engine(db_url)
    with engine.begin() as conn:
        save_pipeline(
            conn,
            USER,
            1,
            "Weevr",
            {
                "stage": "Meeting",
                "owner": "Yiannis Antypas",
                "notes": "Bring the one-pager",
                "contacted_date": date(2026, 11, 1),
                "meeting_date": date(2026, 11, 24),
            },
        )
        log_contact(
            conn,
            USER,
            name="Maya Ellison",
            contact_date=date(2026, 11, 10),
            business="Weevr",
            person_id=1,
            series_id=1,
            company_id=1,
            company="Northline Partners",
            note="Sent the tracker note.",
        )

    second = write_changed(tmp_path / "v2.db")
    again = upsert_radar(second, db_url, transport="psycopg", sleeper=lambda _s: None)
    assert again["new"] == 1  # series 2
    assert again["updated"] == 2  # series 1 and the opportunity
    assert again["unchanged"] == 3  # company, study, person

    series = _rows(
        db_url,
        "SELECT series_id, name, confidence, first_seen_run_id FROM series ORDER BY series_id",
    )
    assert series[0]["name"] == "Consumer Confidence Tracker (renamed)"
    assert series[0]["confidence"] == "Low"
    assert series[1]["series_id"] == 2
    assert series[1]["first_seen_run_id"] == again["run_id"]
    assert series[0]["first_seen_run_id"] != again["run_id"]
    assert _rows(db_url, "SELECT email_subject FROM opportunities")[0]["email_subject"] == "Updated subject"

    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Meeting"
    assert pipeline["owner"] == "Yiannis Antypas"
    assert pipeline["notes"] == "Bring the one-pager"
    assert pipeline["contacted_date"] == date(2026, 11, 1)
    assert pipeline["meeting_date"] == date(2026, 11, 24)
    contacts = _rows(db_url, "SELECT name, note FROM contact_log")
    assert contacts == [{"name": "Maya Ellison", "note": "Sent the tracker note."}]

    third = upsert_radar(second, db_url, transport="psycopg", sleeper=lambda _s: None)
    assert third["new"] == 0
    assert third["updated"] == 0
    assert third["unchanged"] == 6

    payload = collect_readback(PsycopgTransport(db_url, sleeper=lambda _s: None))
    assert payload["pipeline"][0]["series_id"] == 1
    assert payload["pipeline"][0]["stage"] == "Meeting"
    assert payload["pipeline"][0]["notes"] == "Bring the one-pager"
    assert payload["contact_log"][0]["person_id"] == 1
    assert payload["contact_log"][0]["series_id"] == 1


def test_upsert_sql_leaves_opportunity_notes_alone():
    import re

    sql = "\n".join(statement for statement, _params in build_statements({}, "radar.db")).lower()
    assert "draft_notes" in sql
    assert re.search(r"(?<![a-z_])notes\b", sql) is None


def test_upsert_preserves_opportunity_notes(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    with psycopg.connect(db_url) as conn:
        conn.execute("UPDATE opportunities SET notes = 'Keep this note'")
        conn.commit()
    changed = base_radar()
    changed["opportunities"][0]["notes"] = "DO_NOT_COPY"
    changed["opportunities"][0]["email_subject"] = "Updated subject"
    second = tmp_path / "v2.db"
    write_radar_sqlite(second, changed)
    upsert_radar(second, db_url, sleeper=lambda _s: None)
    row = _rows(db_url, "SELECT notes, email_subject FROM opportunities")[0]
    assert row["notes"] == "Keep this note"
    assert row["email_subject"] == "Updated subject"


def test_window_statuses_import(tmp_path: Path):
    for status in ("late: contact quickly", "overdue", "lapsed"):
        data = base_radar()
        data["opportunities"][0]["status"] = status
        path = tmp_path / f"{status.replace(':', '').replace(' ', '-')}.db"
        write_radar_sqlite(path, data)
        loaded = load_radar_sqlite(path)["opportunities"][0]
        assert loaded["radar_status"] == status
        assert loaded["radar_status_known"] is True
    pipeline = base_radar()
    pipeline["opportunities"][0]["status"] = "Contacted"
    path = tmp_path / "pipeline.db"
    write_radar_sqlite(path, pipeline)
    loaded = load_radar_sqlite(path)["opportunities"][0]
    assert loaded["radar_status"] is None
    assert loaded["radar_status_known"] is False


def test_drops_persist_across_resync(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    engine = _engine(db_url)
    with engine.begin() as conn:
        drop_entity(conn, USER, entity_type="series", entity_id=1, reason="Not relevant", note="In-house research")
    upsert_radar(write_changed(tmp_path / "v2.db"), db_url, sleeper=lambda _s: None)
    drops = _rows(db_url, "SELECT entity_type, entity_id, reason, note, active FROM drops")
    assert drops == [
        {
            "entity_type": "series",
            "entity_id": 1,
            "reason": "Not relevant",
            "note": "In-house research",
            "active": True,
        }
    ]
    assert _rows(db_url, "SELECT name FROM series WHERE series_id = 1")[0]["name"].startswith("Consumer")


def test_drop_restore_round_trip(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    engine = _engine(db_url)
    with engine.begin() as conn:
        save_pipeline(conn, USER, 1, "Weevr", {"stage": "Meeting", "notes": "Bring the one-pager"})
        drop_id = drop_entity(conn, USER, entity_type="series", entity_id=1, reason="Wrong contact", note="Left the firm")
    with engine.connect() as conn:
        desk = load_desk(conn)
    active = [row for row in desk["drops"] if row["active"]]
    assert len(active) == 1
    assert active[0]["entity_id"] == 1
    with engine.connect() as conn:
        kept = get_pipeline(conn, 1, "Weevr")
    assert kept["stage"] == "Meeting"
    assert kept["notes"] == "Bring the one-pager"

    with engine.begin() as conn:
        restore_entity(conn, USER, drop_id)
    with engine.connect() as conn:
        desk = load_desk(conn)
        pipeline = get_pipeline(conn, 1, "Weevr")
        history = audit_for_series(conn, 1)
    assert all(not row["active"] for row in desk["drops"])
    assert desk["drops"][0]["restored_by"] == "Yiannis Antypas"
    assert pipeline["stage"] == "Meeting"
    assert pipeline["notes"] == "Bring the one-pager"
    fields = [row["field"] for row in history]
    assert "archived" in fields
    assert "stage" in fields
