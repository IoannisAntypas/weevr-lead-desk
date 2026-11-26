"""A/B draft import, locked assignment, and result counts."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from lead_desk.queries import recent_audit
from lead_desk.urls import to_sqlalchemy
from lead_desk.variants import (
    choose_variant,
    detect_variant_sent,
    draft_was_sent,
    mark_variant_sent,
    planned_assignments,
    summarize_results,
    version_order,
)
from sqlalchemy import create_engine, text
from sync.drafts import fallback_statements, load_drafts_csv, newest_drafts_csv
from sync.plan import build_statements
from sync.readback import collect_readback
from sync.sqlite_io import load_radar_sqlite, write_radar_sqlite
from sync.transport import PsycopgTransport
from sync.upsert import upsert_radar
from tests.fixtures import USER, base_radar, write_base


def _card(name, group, series_id, opp_id=None, company_id=1):
    return {
        "company_id": company_id,
        "name_key": name.casefold(),
        "name": name,
        "contact_group": group,
        "weevr_drafts": [
            {"series_id": series_id, "opp_id": opp_id or series_id, "series": f"Series {series_id}", "dm_a": "A", "dm_b": "B"}
        ],
    }


def test_assignment_alternates_inside_each_group_and_locks():
    cards = [
        _card("Ada", "A", 1),
        _card("Bea", "B", 2),
        _card("Cam", "A", 3),
        _card("Dee", "A", 4),
    ]
    first = planned_assignments(cards, {})
    letters = {(row["name_key"], row["series_id"]): row["variant_assigned"] for row in first}
    assert letters[("ada", 1)] == "A"
    assert letters[("cam", 3)] == "B"
    assert letters[("dee", 4)] == "A"
    assert letters[("bea", 2)] == "A"
    locked = {("ada", 1): "B"}
    again = planned_assignments(cards, { (1, "ada", 1): "B" })
    assert all(row["name_key"] != "ada" for row in again)
    assert locked[("ada", 1)] == "B"


def test_variant_sent_detects_edits():
    assert detect_variant_sent("Statement opener", "Statement opener", "Question opener", "A") == "A"
    assert detect_variant_sent("Question opener", "Statement opener", "Question opener", "A") == "B"
    assert detect_variant_sent("My own words", "Statement opener", "Question opener", "A") == "edited"
    assert detect_variant_sent("Same", "Same", "Same", "B") == "B"
    assert detect_variant_sent("Same", "Same", "Same", "A", "B") == "B"
    assert version_order("A") == ("A", "B")
    assert version_order("B") == ("B", "A")
    assert version_order(None) == ("A", "B")


def test_results_count_replies_yes_and_negative():
    rows = [
        {"variant": "A", "sent": True, "reply_outcome": "yes", "contact_group": "A"},
        {"variant": "A", "sent": True, "reply_outcome": "negative", "contact_group": "A"},
        {"variant": "B", "sent": True, "reply_outcome": "none", "contact_group": "B"},
        {"variant": "A", "sent": False, "reply_outcome": "none", "contact_group": "A"},
    ]
    summary = summarize_results(rows)
    pooled = {row["variant"]: row for row in summary["pooled"]}
    assert pooled["A"]["sent"] == 2
    assert pooled["A"]["replies"] == 2
    assert pooled["A"]["yes"] == 1
    assert pooled["A"]["negative"] == 1
    assert pooled["A"]["reply_rate"] == 100
    assert pooled["B"]["sent"] == 1
    assert pooled["B"]["replies"] == 0
    assert pooled["B"]["reply_rate"] == 0
    assert pooled["All"]["sent"] == 3
    assert pooled["All"]["yes"] == 1
    groups = {item["group"]: item for item in summary["by_group"]}
    assert set(groups) == {"A", "B"}
    assert {row["variant"]: row["sent"] for row in groups["B"]["rows"]}["B"] == 1


def test_one_send_does_not_count_every_series():
    marked = {"variant_sent": "A", "draft_text_sent": "Statement opener"}
    other = {"variant_sent": None, "draft_text_sent": ""}
    assert draft_was_sent(marked, "2026-11-26", 2) is True
    assert draft_was_sent(other, "2026-11-26", 2) is False
    assert draft_was_sent(other, "2026-11-26", 1) is True


def test_upsert_sql_never_mentions_outreach_variant():
    sql = "\n".join(statement for statement, _params in build_statements({}, "radar.db")).lower()
    assert "outreach_variant" not in sql
    joined = "\n".join(statement for statement, _params in fallback_statements([{"opp_id": 1, "dm_a": "A", "dm_b": "B"}], None))
    assert "outreach_variant" not in joined.lower()
    assert "notes" not in joined.lower()


def test_missing_draft_columns_and_missing_file(tmp_path: Path):
    write_radar_sqlite(tmp_path / "old.db", base_radar())
    loaded = load_radar_sqlite(tmp_path / "old.db")["opportunities"][0]
    assert loaded["dm_a"] is None
    assert loaded["dm_a_known"] is False
    assert loaded["dm_b_known"] is False
    assert loaded["draft_notes"] is None
    assert loaded["draft_notes_known"] is False
    week, path = newest_drafts_csv(tmp_path / "missing-weekly")
    assert path is None
    assert load_drafts_csv(path) == []
    partial = tmp_path / "2026-11-23" / "drafts.csv"
    partial.parent.mkdir()
    partial.write_text("opp_id,email_subject\n7,Hello\n", encoding="utf-8")
    rows = load_drafts_csv(partial)
    assert rows == [{"opp_id": 7, "dm_a": None, "dm_b": None}]


def test_radar_dm_columns_import_and_csv_fills_only_blanks(db_url, tmp_path: Path):
    with_columns = tmp_path / "with.db"
    write_radar_sqlite(with_columns, base_radar())
    with sqlite3.connect(with_columns) as conn:
        conn.execute("ALTER TABLE opportunities ADD COLUMN dm_a TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN dm_b TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN draft_notes TEXT")
        conn.execute(
            "UPDATE opportunities SET dm_a = ?, dm_b = ?, linkedin_note = ?, draft_notes = ?",
            (
                "Statement from radar",
                "Question from radar",
                "Statement from radar",
                "check sample before sending",
            ),
        )
    loaded = load_radar_sqlite(with_columns)["opportunities"][0]
    assert loaded["dm_a"] == "Statement from radar"
    assert loaded["dm_b_known"] is True
    assert loaded["draft_notes"] == "check sample before sending"
    assert loaded["draft_notes_known"] is True
    assert "variant_sent" not in loaded
    assert "reply_outcome" not in loaded
    upsert_radar(with_columns, db_url, sleeper=lambda _s: None)
    with psycopg.connect(db_url) as conn:
        conn.execute(
            """
            INSERT INTO outreach_variant (
                company_id, name_key, series_id, opp_id, variant_assigned, variant_sent, reply_outcome
            )
            VALUES (1, 'maya ellison', 1, 1, 'A', 'B', 'yes')
            """
        )
        conn.commit()
    changed = base_radar()
    changed_path = tmp_path / "changed.db"
    write_radar_sqlite(changed_path, changed)
    with sqlite3.connect(changed_path) as conn:
        conn.execute("ALTER TABLE opportunities ADD COLUMN dm_a TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN dm_b TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN variant_sent TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN reply_outcome TEXT")
        conn.execute("ALTER TABLE opportunities ADD COLUMN draft_notes TEXT")
        conn.execute(
            """
            UPDATE opportunities SET
                dm_a = 'New statement',
                dm_b = 'New question',
                linkedin_note = 'New statement',
                draft_notes = 'Duplicate person, do not send',
                variant_sent = 'edited',
                reply_outcome = 'negative'
            """
        )
    week = tmp_path / "weekly" / "2026-11-23"
    week.mkdir(parents=True)
    (week / "drafts.csv").write_text(
        "opp_id,dm_a,dm_b\n1,CSV fear,CSV question\n",
        encoding="utf-8",
    )
    upsert_radar(changed_path, db_url, sleeper=lambda _s: None, drafts_path=tmp_path / "weekly")
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        opportunity = conn.execute(
            "SELECT dm_a, dm_b, linkedin_note, draft_notes, notes FROM opportunities"
        ).fetchone()
        variant = conn.execute(
            "SELECT variant_assigned, variant_sent, reply_outcome FROM outreach_variant"
        ).fetchone()
    assert opportunity["dm_a"] == "New statement"
    assert opportunity["dm_b"] == "New question"
    assert opportunity["draft_notes"] == "Duplicate person, do not send"
    assert variant["variant_assigned"] == "A"
    assert variant["variant_sent"] == "B"
    assert variant["reply_outcome"] == "yes"
    payload = collect_readback(PsycopgTransport(db_url, sleeper=lambda _s: None))
    exported = payload["outreach_variant"][0]
    assert exported["opp_id"] == 1
    assert exported["series_id"] == 1
    assert exported["business"] == "Weevr"
    assert exported["variant_sent"] == "B"
    assert exported["reply_outcome"] == "yes"
    assert "sent_at" in exported
    assert "opp_id" not in (payload["outreach"][0] if payload["outreach"] else {})


def test_csv_fallback_when_radar_has_no_dm_columns(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "old.db"), db_url, sleeper=lambda _s: None)
    week = tmp_path / "weekly" / "2026-11-23"
    week.mkdir(parents=True)
    (week / "drafts.csv").write_text(
        "opp_id,dm_a,dm_b\n1,Fallback fear,Fallback question\n",
        encoding="utf-8",
    )
    older = tmp_path / "weekly" / "2026-11-16"
    older.mkdir()
    (older / "drafts.csv").write_text("opp_id,dm_a,dm_b\n1,Old fear,Old question\n", encoding="utf-8")
    upsert_radar(tmp_path / "old.db", db_url, sleeper=lambda _s: None, drafts_path=tmp_path / "weekly")
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        row = conn.execute("SELECT dm_a, dm_b, linkedin_note, draft_week::text AS draft_week FROM opportunities").fetchone()
    assert row["dm_a"] == "Fallback fear"
    assert row["dm_b"] == "Fallback question"
    assert row["draft_week"] == "2026-11-23"
    (week / "drafts.csv").write_text(
        "opp_id,dm_a,dm_b\n1,Changed fear,Changed question\n",
        encoding="utf-8",
    )
    with psycopg.connect(db_url) as conn:
        conn.execute(
            """
            INSERT INTO outreach_variant (
                company_id, name_key, series_id, opp_id, variant_assigned, reply_outcome, draft_text_sent
            )
            VALUES (1, 'maya ellison', 1, 1, 'B', 'negative', 'Exact text sent')
            """
        )
        conn.commit()
    upsert_radar(tmp_path / "old.db", db_url, sleeper=lambda _s: None, drafts_path=tmp_path / "weekly")
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        opportunity = conn.execute("SELECT dm_a, dm_b FROM opportunities").fetchone()
        variant = conn.execute(
            "SELECT variant_assigned, reply_outcome, draft_text_sent FROM outreach_variant"
        ).fetchone()
    assert opportunity["dm_a"] == "Fallback fear"
    assert variant["variant_assigned"] == "B"
    assert variant["reply_outcome"] == "negative"
    assert variant["draft_text_sent"] == "Exact text sent"


def test_switch_keeps_the_assignment_and_mark_sent_uses_the_choice(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "choice.db"), db_url, sleeper=lambda _s: None)
    engine = create_engine(to_sqlalchemy(db_url))
    with engine.begin() as conn:
        choose_variant(
            conn,
            USER,
            company_id=1,
            name_key="maya ellison",
            series_id=1,
            opp_id=1,
            choice="B",
            assigned="A",
        )
        row = conn.execute(
            text(
                "SELECT variant_assigned, variant_choice FROM outreach_variant"
            )
        ).mappings().first()
    assert row["variant_assigned"] == "A"
    assert row["variant_choice"] == "B"
    with engine.connect() as conn:
        logged = [item for item in recent_audit(conn) if item["field"] == "variant_choice"]
    assert logged[0]["old_value"] == "A"
    assert logged[0]["new_value"] == "B"
    assert logged[0]["actor_email"] == USER["email"]
    assert logged[0]["changed_at"]
    with engine.begin() as conn:
        mark_variant_sent(
            conn,
            USER,
            company_id=1,
            name_key="maya ellison",
            person_name="Maya Ellison",
            series_id=1,
            opp_id=1,
            text_sent="Question opener\n\nSecond line",
            dm_a="Statement opener\n\nSecond line",
            dm_b="Question opener\n\nSecond line",
            assigned="A",
            business="Weevr",
            hook_series_id=1,
            chosen_contact_id=1,
            company_name="Northline Partners",
            selected="B",
        )
        saved = conn.execute(
            text(
                """
                SELECT v.variant_assigned, v.variant_choice, v.variant_sent, v.draft_text_sent,
                       o.li_sent_at
                FROM outreach_variant v
                JOIN outreach o ON o.company_id = v.company_id AND o.name_key = v.name_key
                """
            )
        ).mappings().first()
    assert saved["variant_assigned"] == "A"
    assert saved["variant_choice"] == "B"
    assert saved["variant_sent"] == "B"
    assert saved["draft_text_sent"] == "Question opener\n\nSecond line"
    assert saved["li_sent_at"] is not None
