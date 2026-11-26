"""Outreach stage, queue dedupe, and the human fields sync must not touch."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import create_engine

from lead_desk.actions import apply_outreach_touch, get_pipeline, save_linkedin_draft, save_pipeline
from lead_desk.logic import london_today, next_pipeline_stage, step_is_overdue, urgency
from lead_desk.migrate import split_sql
from lead_desk.model import build_model
from lead_desk.queries import load_desk
from lead_desk.queue import (
    COMPACT_RESEARCH_COLUMNS,
    build_queue,
    compact_hook,
    default_open_key,
    dm_display_text,
    draft_blocks,
    is_do_not_send,
    next_step_line,
    primary_action,
    row_label,
)
from lead_desk.actions import audit
from lead_desk.queries import recent_audit
from lead_desk.urls import to_sqlalchemy
from sync.readback import collect_readback
from sync.sqlite_io import write_radar_sqlite
from sync.transport import PsycopgTransport
from sync.upsert import upsert_radar
from tests.fixtures import USER, base_radar, write_base

TODAY = date(2026, 11, 20)
ROOT = Path(__file__).resolve().parents[1]


def _engine(url):
    return create_engine(to_sqlalchemy(url), pool_pre_ping=True)


def _rows(url, sql):
    with psycopg.connect(url, row_factory=dict_row) as conn:
        return conn.execute(sql).fetchall()


def test_pipeline_mapping_never_moves_backwards():
    assert next_pipeline_stage("New", 1) == "Contacted"
    assert next_pipeline_stage("New", 4) == "Replied"
    assert next_pipeline_stage("New", 5) == "Meeting"
    assert next_pipeline_stage("Contacted", 2) is None
    assert next_pipeline_stage("Contacted", 3) is None
    assert next_pipeline_stage("Replied", 1) is None
    assert next_pipeline_stage("Meeting", 1) is None
    assert next_pipeline_stage("Meeting", 4) is None
    assert next_pipeline_stage("Won", 5) is None
    assert next_pipeline_stage("Lost", 5) is None
    assert next_pipeline_stage("Not now", 1) is None
    assert next_pipeline_stage("New", 0) is None


def _person(person_id, name, series_id, group="A", title="Head of Research"):
    return {
        "person_id": person_id,
        "company_id": 1,
        "series_id": series_id,
        "name": name,
        "title": title,
        "role_in_study": "credited author" if group == "A" else "",
        "budget_holder": "Likely",
        "contact_group": group,
        "linkedin_url": "https://linkedin.com/in/example",
        "status": "current",
        "company_name": "Northline",
    }


def _lead(series_id, name, people, note="", next_p="2026-12-01"):
    return {
        "series_id": series_id,
        "company_id": 1,
        "company": "Northline",
        "name": name,
        "archived": False,
        "status": "active",
        "tier": "Tier 1",
        "tier_label": "Tier 1",
        "practice": "Consumer",
        "region": "US",
        "type": "annual",
        "cycle_months": 12,
        "next_p": next_p,
        "next_p_precision": "day",
        "urgency": urgency(next_p, TODAY),
        "people": people,
        "study": {
            "title": "Fall",
            "p_date": "2026-10-15",
            "date_precision": "day",
            "sample_n": 2000,
            "sample_size": "2,000",
            "key_finding": "Higher-income households are carrying spending.",
        },
        "opportunities": {
            "Weevr": {"linkedin_note": note, "person_id": people[0]["person_id"] if people else None},
        },
        "pipeline": {
            "Weevr": {
                "stage": "New",
                "owner": "Gurpreet",
                "notes": None,
                "contacted_date": None,
                "replied_date": None,
                "meeting_date": None,
                "outcome": None,
            }
        },
    }


def test_compact_hook_and_primary_action():
    card = {
        "name": "Jane Doe",
        "firm": "Northline",
        "stage": 0,
        "next_action": None,
        "next_action_at": None,
        "urgency_label": "Overdue",
        "finding": "Higher-income households are carrying spending.",
        "hook_series": "Consumer Tracker",
        "sample_label": "2,000",
        "edition": "Oct 15, 2026",
        "due_label": "Dec 1, 2026",
    }
    hook = compact_hook(card)
    assert hook.startswith("Higher-income households are carrying spending.")
    assert not hook.startswith("Consumer Tracker")
    assert "n=2,000" in hook
    assert "Consumer Tracker, Oct 15, 2026" in hook
    assert "due Dec 1, 2026" in hook
    assert primary_action(0) == ("linkedin_sent", "Mark as Reached out", "LinkedIn sent")
    assert primary_action(2) == ("followed_up", "Mark as Followed up", "Second touch sent")
    assert primary_action(4) == ("meeting", "Mark as Meeting", "Call booked")
    assert primary_action(5) is None
    assert "Overdue" not in row_label(card, TODAY)
    assert default_open_key([{"key": "first"}, {"key": "second"}]) == "first"
    assert default_open_key([]) is None
    assert COMPACT_RESEARCH_COLUMNS.index("Contact stage") < COMPACT_RESEARCH_COLUMNS.index("Pipeline")
    assert COMPACT_RESEARCH_COLUMNS.index("Pipeline") < COMPACT_RESEARCH_COLUMNS.index("Tier")
    assert "Practice" not in COMPACT_RESEARCH_COLUMNS


def test_overdue_follows_the_next_step_date_in_london():
    today = date(2026, 11, 20)
    card = {
        "name": "Jane Doe",
        "firm": "Northline",
        "stage": 1,
        "next_action": "Follow up on LinkedIn",
        "next_action_at": date(2026, 11, 27),
        "urgency_label": "Overdue",
    }
    assert step_is_overdue(date(2026, 11, 27), today) is False
    assert step_is_overdue(today, today) is False
    assert step_is_overdue(date(2026, 11, 19), today) is True
    assert step_is_overdue(None, today) is False
    line = next_step_line(card, today)
    assert line == "Follow up on LinkedIn, Nov 27, 2026"
    assert "Overdue" not in line
    card["next_action_at"] = date(2026, 11, 19)
    assert next_step_line(card, today) == "Follow up on LinkedIn, Nov 19, 2026 · Overdue"
    # 23:30 UTC on 1 Jul 2026 is already 2 Jul in London (BST, UTC+1).
    assert london_today(datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)) == date(2026, 7, 2)


def test_recent_audit_is_newest_first(db_url):
    engine = _engine(db_url)
    with engine.begin() as conn:
        audit(conn, USER, entity_type="outreach", entity_id="1:maya", field="contact_stage", old="0", new="1")
        audit(
            conn,
            USER,
            entity_type="outreach",
            entity_id="1:maya",
            field="next_action",
            old=None,
            new="Follow up on LinkedIn",
        )
    with engine.connect() as conn:
        rows = recent_audit(conn)
    assert [row["field"] for row in rows[:2]] == ["next_action", "contact_stage"]
    assert rows[0]["new_value"] == "Follow up on LinkedIn"
    assert rows[0]["actor_email"] == USER["email"]


def test_dedupe_is_one_card_per_person_and_keeps_human_draft():
    jane_a = _person(1, "Jane Doe", 1)
    jane_b = _person(2, "Jane Doe", 2)
    sam = _person(3, "Sam Lee", 1, group="B", title="Editor")
    model = {
        "today": TODAY,
        "locks": {},
        "outreach": [],
        "leads": [
            _lead(1, "Consumer Tracker", [jane_a, sam], note="Radar note for Jane", next_p="2026-12-01"),
            _lead(2, "Workforce Pulse", [jane_b], note="Other note", next_p="2027-03-01"),
            _lead(3, "No Contact Series", [_person(4, "Partner Pat", 3, group="Context")], note=""),
        ],
    }
    built = build_queue(model, "Weevr")
    names = [card["name"] for card in built["cards"]]
    assert names.count("Jane Doe") == 1
    assert "Sam Lee" in names
    assert "Partner Pat" not in names
    jane = next(card for card in built["cards"] if card["name"] == "Jane Doe")
    assert set(jane["series_ids"]) == {1, 2}
    assert jane["hook_series"] == "Consumer Tracker"
    assert jane["fallback_label"].startswith("Sam Lee")
    assert jane["draft"] == "Radar note for Jane"
    assert jane["draft_source"] == "radar"
    assert [lead["series_id"] for lead in built["needs_contact"]] == [3]

    model["outreach"] = [
        {
            "company_id": 1,
            "name_key": "jane doe",
            "person_name": "Jane Doe",
            "contact_stage": 2,
            "linkedin_draft_edit": "Human version",
            "next_action": "Send a note",
            "next_action_at": date(2026, 11, 22),
            "snooze_until": None,
            "li_sent_at": None,
            "last_touch_at": None,
        }
    ]
    model["leads"][0]["opportunities"]["Weevr"]["linkedin_note"] = "Newer radar note"
    again = build_queue(model, "Weevr")
    jane = next(card for card in again["cards"] if card["name"] == "Jane Doe")
    assert jane["draft"] == "Human version"
    assert jane["draft_source"] == "edit"
    assert jane["stage"] == 2

    model["outreach"][0]["linkedin_draft_edit"] = None
    model["leads"][0]["opportunities"]["Weevr"]["linkedin_note"] = ""
    model["leads"][1]["opportunities"]["Weevr"]["linkedin_note"] = ""
    empty = build_queue(model, "Weevr")
    jane = next(card for card in empty["cards"] if card["name"] == "Jane Doe")
    assert jane["draft"] == ""
    assert jane["draft_source"] == "none"


def test_dm_study_comes_from_the_drafted_opportunity():
    """Two series, one drafted opp. The study on the draft is not the other series."""
    on_draft = _person(193, "Ada North", 69)
    on_other = _person(194, "Ada North", 70)
    other = _lead(70, "Business Resilience Survey", [on_other], note="No draft here", next_p="2026-11-25")
    other["study"] = {
        "study_id": 2,
        "p_date": "2026-11-01",
        "date_precision": "day",
        "sample_n": 550,
        "key_finding": "Resilience budgets are frozen.",
    }
    drafted = _lead(69, "AI Impact Survey", [on_draft], note="Fear opener.\n\nThe rest of the note.", next_p="2027-04-01")
    drafted["studies"] = [
        {
            "study_id": 1,
            "p_date": "2025-01-01",
            "date_precision": "day",
            "sample_n": 100,
            "key_finding": "Old edition finding.",
        },
        {
            "study_id": 9,
            "p_date": "2026-09-01",
            "date_precision": "day",
            "sample_n": 950,
            "key_finding": "AI budgets moved into one survey.",
        },
    ]
    drafted["study"] = drafted["studies"][0]
    drafted["opportunities"]["Weevr"].update(
        {
            "opp_id": 98,
            "dm_a": "Fear opener.\n\nThe rest of the note.",
            "dm_b": "Question opener.\n\nThe rest of the note.",
            "linkedin_note": "Fear opener.\n\nThe rest of the note.",
        }
    )
    model = {"today": TODAY, "locks": {}, "outreach": [], "leads": [other, drafted]}
    card = next(item for item in build_queue(model, "Weevr")["cards"] if item["name"] == "Ada North")
    assert card["hook_series"] == "Business Resilience Survey"
    assert set(card["series_ids"]) == {69, 70}
    blocks = draft_blocks(card)
    assert len(blocks) == 1
    block = blocks[0]
    assert block["opp_id"] == 98
    assert block["series_id"] == 69
    assert "AI Impact Survey" in block["study_line"]
    assert "n=950" in block["study_line"]
    assert "AI budgets moved into one survey." in block["study_line"]
    assert "550" not in block["study_line"]
    assert "Resilience" not in block["study_line"]
    assert "Old edition" not in block["study_line"]
    assert block["dm_a"] == "Fear opener.\n\nThe rest of the note."
    assert block["linkedin_note"] == block["dm_a"]
    assert card["draft"] == block["dm_a"]
    assert "No draft here" not in card["draft"]

    other["opportunities"]["Weevr"].update({"opp_id": 70, "dm_a": "Other fear.", "dm_b": "Other question."})
    both = draft_blocks(next(item for item in build_queue(model, "Weevr")["cards"] if item["name"] == "Ada North"))
    by_opp = {item["opp_id"]: item["study_line"] for item in both}
    assert set(by_opp) == {98, 70}
    assert "n=950" in by_opp[98] and "n=550" not in by_opp[98]
    assert "n=550" in by_opp[70] and "n=950" not in by_opp[70]


def test_dm_text_keeps_paragraphs_past_a_short_message():
    paragraphs = "\n\n".join(["Opener sentence about the survey."] + ["Word " * 80] * 3)
    assert 1000 < len(paragraphs) < 1500
    assert dm_display_text(paragraphs) == paragraphs
    longer = paragraphs + ("\n\n" + ("tail " * 80))
    assert len(longer) > 1500
    assert dm_display_text(longer) == longer
    assert "\n\n" in dm_display_text(longer)
    six_breaks = "\n".join(f"Paragraph {index}." for index in range(1, 8))
    assert six_breaks.count("\n") == 6
    assert dm_display_text(six_breaks) == six_breaks


def test_do_not_send_matches_either_phrase():
    assert is_do_not_send("Duplicate person, do not send")
    assert is_do_not_send("Please DO NOT SEND")
    assert is_do_not_send("Flagged do-not-send")
    assert is_do_not_send("DO-NOT-SEND")
    assert not is_do_not_send("check sample before sending")
    assert not is_do_not_send("send the chart")
    assert not is_do_not_send("")
    assert not is_do_not_send(None)
    drafted = _lead(69, "AI Impact Survey", [_person(193, "Ada North", 69)], next_p="2027-04-01")
    drafted["opportunities"]["Weevr"].update(
        {
            "opp_id": 30,
            "dm_a": "Statement.\n\nMore.",
            "dm_b": "Question?\n\nMore.",
            "draft_notes": "Duplicate person, do not send",
        }
    )
    caution = _lead(71, "Sample Check", [_person(195, "Bea North", 71)], next_p="2027-05-01")
    caution["opportunities"]["Weevr"].update(
        {
            "opp_id": 82,
            "dm_a": "Statement.",
            "dm_b": "Question?",
            "draft_notes": "check sample before sending",
        }
    )
    model = {"today": TODAY, "locks": {}, "outreach": [], "leads": [drafted, caution]}
    cards = {card["name"]: card for card in build_queue(model, "Weevr")["cards"]}
    blocked = cards["Ada North"]
    assert blocked["do_not_send"] is True
    assert row_label(blocked, TODAY).startswith("Do not send")
    assert draft_blocks(blocked)[0]["draft_notes"] == "Duplicate person, do not send"
    noted = cards["Bea North"]
    assert noted["do_not_send"] is False
    assert not row_label(noted, TODAY).startswith("Do not send")
    assert draft_blocks(noted)[0]["draft_notes"] == "check sample before sending"


def _touch(conn, touch, **extra):
    apply_outreach_touch(
        conn,
        USER,
        touch,
        company_id=1,
        person_name="Maya Ellison",
        chosen_contact_id=1,
        fallback_contact_id=None,
        series_ids=[1],
        hook_series_id=1,
        company_name="Northline Partners",
        business="Weevr",
        today=TODAY,
        **extra,
    )


def test_stage_change_writes_contact_log_and_audit_and_advances(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    engine = _engine(db_url)
    with engine.begin() as conn:
        _touch(conn, "linkedin_sent")
    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
        desk = load_desk(conn)
    assert pipeline["stage"] == "Contacted"
    assert pipeline["contacted_date"] == TODAY
    contacts = _rows(db_url, "SELECT name, note, logged_by, contact_date FROM contact_log")
    assert contacts == [
        {
            "name": "Maya Ellison",
            "note": "Marked LinkedIn sent",
            "logged_by": "Yiannis Antypas",
            "contact_date": TODAY,
        }
    ]
    audit = _rows(
        db_url,
        """
        SELECT field, old_value, new_value, actor_email
        FROM audit_log
        WHERE entity_type = 'outreach' AND field = 'contact_stage'
        """,
    )
    assert audit == [{"field": "contact_stage", "old_value": "0", "new_value": "1", "actor_email": USER["email"]}]
    model = build_model(desk, TODAY)
    assert model["leads"][0]["contact_stages"]["Weevr"] == 1
    assert model["people"][0]["contact_stage"] == 1

    with engine.begin() as conn:
        _touch(conn, "replied")
    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Replied"
    assert pipeline["replied_date"] == TODAY
    assert _rows(db_url, "SELECT contact_stage FROM outreach")[0]["contact_stage"] == 4


def test_pipeline_auto_advance_does_not_move_backwards(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    engine = _engine(db_url)
    with engine.begin() as conn:
        save_pipeline(conn, USER, 1, "Weevr", {"stage": "Meeting", "meeting_date": date(2026, 11, 24)})
        _touch(conn, "linkedin_sent")
    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Meeting"
    assert pipeline["meeting_date"] == date(2026, 11, 24)
    assert _rows(db_url, "SELECT contact_stage FROM outreach")[0]["contact_stage"] == 1

    with engine.begin() as conn:
        save_pipeline(conn, USER, 1, "Weevr", {"stage": "Won"})
        _touch(conn, "meeting")
    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Won"
    assert _rows(db_url, "SELECT contact_stage FROM outreach")[0]["contact_stage"] == 5


def test_upsert_preserves_outreach_fields(db_url, tmp_path: Path):
    upsert_radar(write_base(tmp_path / "v1.db"), db_url, sleeper=lambda _s: None)
    engine = _engine(db_url)
    with engine.begin() as conn:
        _touch(conn, "linkedin_sent")
        save_linkedin_draft(
            conn,
            USER,
            company_id=1,
            person_name="Maya Ellison",
            chosen_contact_id=1,
            fallback_contact_id=None,
            hook_series_id=1,
            draft="Human version",
        )
    changed = base_radar()
    changed["series"][0]["name"] = "Consumer Confidence Tracker (renamed)"
    changed["opportunities"][0]["linkedin_note"] = "Radar rewrite"
    changed["opportunities"][0]["email_subject"] = "Updated subject"
    second = tmp_path / "v2.db"
    write_radar_sqlite(second, changed)
    upsert_radar(second, db_url, sleeper=lambda _s: None)
    row = _rows(
        db_url,
        """
        SELECT contact_stage, next_action, linkedin_draft_edit, li_sent_at IS NOT NULL AS sent
        FROM outreach
        """,
    )[0]
    assert row["contact_stage"] == 1
    assert row["next_action"] == "Follow up on LinkedIn"
    assert row["linkedin_draft_edit"] == "Human version"
    assert row["sent"] is True
    assert _rows(db_url, "SELECT linkedin_note, email_subject FROM opportunities")[0] == {
        "linkedin_note": "Radar rewrite",
        "email_subject": "Updated subject",
    }
    payload = collect_readback(PsycopgTransport(db_url, sleeper=lambda _s: None))
    exported = payload["outreach"][0]
    assert exported["contact_stage"] == 1
    assert exported["next_action"] == "Follow up on LinkedIn"
    assert exported["next_action_at"] == "2026-11-27"
    assert exported["person_name"] == "Maya Ellison"
    assert exported["linkedin_draft_edit"] == "Human version"


def test_outreach_migration_is_idempotent(db_url):
    statements = split_sql((ROOT / "migrations" / "003_outreach.sql").read_text())
    assert statements
    with psycopg.connect(db_url, autocommit=True) as conn:
        for _ in range(2):
            for statement in statements:
                conn.execute(statement)
        row = conn.execute(
            """
            SELECT contact_stage, next_action, snooze_until, linkedin_draft_edit
            FROM outreach
            """
        ).fetchall()
    assert row == []
