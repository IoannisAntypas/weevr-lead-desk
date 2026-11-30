"""Person location: migration, sync, labels, cards, and filters."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from sqlalchemy import create_engine, text
from streamlit.testing.v1 import AppTest

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g2_store import load_g2_desk
from lead_desk.g3_view import card_location, pipeline_choice, render_pipeline_page, render_today_page
from lead_desk.location import bucket_matches, filter_by_location, join_locations, location_label, selected_buckets
from lead_desk.migrate import split_sql
from lead_desk.model import build_model, filter_leads
from lead_desk.people_list import contact_people
from lead_desk.prospects_view import filter_prospects, prospect_caption
from lead_desk.queries import load_desk
from lead_desk.queue import filter_cards, row_label
from lead_desk.views import _contact_line
from sync.plan import build_statements
from sync.sqlite_io import load_radar_sqlite, write_radar_sqlite
from sync.transport import NeonHttpTransport
from sync.upsert import upsert_radar
from tests.fixtures import USER, base_radar, write_base
from tests.test_transport import ExecutingHttp

ROOT = Path(__file__).resolve().parents[1]
ON = date(2026, 11, 30)
CHECKED = "2026-11-30 20:39:46 GMT"


def _row(bucket, country=None, text=None):
    return {"location_bucket": bucket, "country": country, "location_text": text}


def test_location_labels_for_each_bucket_and_a_missing_row():
    assert location_label(_row("US", "United States", "Dallas")) == "US · Dallas"
    assert location_label(_row("UK", "United Kingdom", "London")) == "UK · London"
    assert location_label(_row("EU", "Germany", "Berlin")) == "EU · Berlin"
    assert location_label(_row("Other", "Canada", "Toronto")) == "Other · Toronto"
    assert location_label(_row("Unclear")) == "Unclear"
    assert location_label(None) == ""
    assert location_label({}) == ""
    # The place already names the bucket, so it is not repeated.
    assert location_label(_row("US", "United States", "San Francisco Bay Area (US)")) == "San Francisco Bay Area (US)"
    assert location_label(_row("US", "United States")) == "US"
    assert location_label(_row("EU", "Germany")) == "EU · Germany"
    assert _contact_line(
        {"name": "Ada", "title": "Director", "location": _row("UK", "United Kingdom", "London")}
    ) == "Ada · Director · Unclassified · UK · London"
    assert _contact_line({"name": "Ada", "title": "Director"}) == "Ada · Director · Unclassified"


def test_series_location_puts_the_filtered_bucket_first():
    people = [
        {"location": _row("US", "United States", "Dallas")},
        {"location": _row("EU", "Germany", "Berlin")},
    ]
    assert join_locations(people, "EU") == "EU · Berlin; US · Dallas"
    assert join_locations(people, "All") == "US · Dallas; EU · Berlin"
    assert join_locations([{}], "Unclear") == ""


def test_bucket_filter_accepts_one_bucket_several_buckets_unclear_and_all():
    rows = [
        {"name": "Ann", "location_bucket": "US"},
        {"name": "Bea", "location_bucket": "UK"},
        {"name": "Cid", "location_bucket": "EU"},
        {"name": "Dee", "location_bucket": "Other"},
        {"name": "Eve", "location_bucket": "Unclear"},
        {"name": "Fay", "location_bucket": None},
    ]
    assert selected_buckets("All") is None
    assert selected_buckets([]) is None
    assert [row["name"] for row in filter_by_location(rows, "All")] == ["Ann", "Bea", "Cid", "Dee", "Eve", "Fay"]
    assert [row["name"] for row in filter_by_location(rows, "US")] == ["Ann"]
    assert [row["name"] for row in filter_by_location(rows, ["US", "UK"])] == ["Ann", "Bea"]
    assert [row["name"] for row in filter_by_location(rows, "Unclear")] == ["Eve"]
    assert bucket_matches(None, "Unclear") is False
    assert bucket_matches(None, "All") is True
    prospects = [
        {"name": "Ann", "company": "North", "role": "A", "next_study": "Contact now", "location_bucket": "US"},
        {"name": "Bea", "company": "North", "role": "B", "next_study": "Later", "location_bucket": "UK"},
        {"name": "Eve", "company": "South", "role": "A", "next_study": "Contact now", "location_bucket": "Unclear"},
    ]
    assert [row["name"] for row in filter_prospects(prospects, location=["UK", "Unclear"])] == ["Bea", "Eve"]
    assert [row["name"] for row in filter_prospects(prospects, location="All", role="A")] == ["Ann", "Eve"]
    leads = [
        {"people": [{"location": _row("US")}], "company": "A", "name": "One", "practice": "", "tier_label": "Tier 1", "region": "US", "status_label": "Active", "urgency": {"days": 1}, "contacts": {}, "study": {}},
        {"people": [{"location": _row("EU", "Germany", "Berlin")}], "company": "B", "name": "Two", "practice": "", "tier_label": "Tier 1", "region": "Europe", "status_label": "Active", "urgency": {"days": 2}, "contacts": {}, "study": {}},
        {"people": [{}], "company": "C", "name": "Three", "practice": "", "tier_label": "Tier 1", "region": "UK", "status_label": "Active", "urgency": {"days": 3}, "contacts": {}, "study": {}},
    ]
    assert [lead["name"] for lead in filter_leads(leads, location=["US", "EU"])] == ["One", "Two"]
    assert [lead["name"] for lead in filter_leads(leads, location="All")] == ["One", "Two", "Three"]
    cards = [
        {"name": "Ann", "location_bucket": "US", "firm": "North", "tier_label": "Tier 1", "stage": 0, "owner": ""},
        {"name": "Eve", "location_bucket": "Unclear", "firm": "North", "tier_label": "Tier 1", "stage": 0, "owner": ""},
    ]
    assert [card["name"] for card in filter_cards(cards, location="Unclear")] == ["Eve"]
    assert [card["name"] for card in filter_cards(cards, location="All")] == ["Ann", "Eve"]


def test_prospect_caption_and_card_location_follow_the_live_map():
    row = {
        "role": "A",
        "series": "Tracker",
        "next_study": "Contact now",
        "last_study": "4 months ago",
        "location_label": "UK · London",
    }
    assert prospect_caption(row) == "A · Tracker · Contact now · UK · London · Last study 4 months ago"
    assert prospect_caption({"role": "A", "series": "Tracker", "next_study": "Later", "last_study": ""}) == (
        "A · Tracker · Later · Last study not recorded"
    )
    ada = Prospect(name="Ada", batch="", person_id=1, company="Northline")
    missing = Prospect(name="Fay", batch="", person_id=9, company="Northline")
    locations = {1: _row("UK", "United Kingdom", "London")}
    assert card_location(ada, locations) == "UK · London"
    assert card_location(missing, locations) == ""
    assert card_location(ada, None) == ""


def test_pipeline_page_shows_each_bucket_and_filters():
    desk = Desk()
    specs = [
        (1, "Ann", _row("US", "United States", "Dallas"), "US · Dallas"),
        (2, "Bea", _row("UK", "United Kingdom", "London"), "UK · London"),
        (3, "Cid", _row("EU", "Germany", "Berlin"), "EU · Berlin"),
        (4, "Dee", _row("Other", "Canada", "Toronto"), "Other · Toronto"),
        (5, "Eve", _row("Unclear"), "Unclear"),
        (6, "Gus", _row("US", "United States", "San Francisco Bay Area (US)"), "San Francisco Bay Area (US)"),
        (7, "Fay", None, ""),
    ]
    locations = {}
    for person_id, name, row, _label in specs:
        desk.start(
            Prospect(name=name, batch="pilot", person_id=person_id, company="Northline", company_id=1),
            on=ON,
            by="Yiannis",
        )
        if row:
            locations[person_id] = row
    shown = pipeline_choice(desk, location="All", locations=locations)
    assert {prospect.name for prospect, _tasks in shown} == {"Ann", "Bea", "Cid", "Dee", "Eve", "Gus", "Fay"}
    uk_us = pipeline_choice(desk, location=["UK", "US"], locations=locations)
    assert {prospect.name for prospect, _tasks in uk_us} == {"Ann", "Bea", "Gus"}
    unclear = pipeline_choice(desk, location="Unclear", locations=locations)
    assert [prospect.name for prospect, _tasks in unclear] == ["Eve"]

    def page():
        from datetime import date

        from lead_desk.g2_engine import Desk, Prospect
        from lead_desk.g3_view import render_pipeline_page

        on = date(2026, 11, 30)
        built = Desk()
        places = {}
        people = [
            (1, "Ann", {"location_bucket": "US", "country": "United States", "location_text": "Dallas"}),
            (2, "Bea", {"location_bucket": "UK", "country": "United Kingdom", "location_text": "London"}),
            (3, "Cid", {"location_bucket": "EU", "country": "Germany", "location_text": "Berlin"}),
            (4, "Dee", {"location_bucket": "Other", "country": "Canada", "location_text": "Toronto"}),
            (5, "Eve", {"location_bucket": "Unclear", "country": None, "location_text": None}),
            (6, "Gus", {"location_bucket": "US", "country": "United States", "location_text": "San Francisco Bay Area (US)"}),
            (7, "Fay", None),
        ]
        for person_id, name, row in people:
            built.start(
                Prospect(name=name, batch="pilot", person_id=person_id, company="Northline", company_id=1),
                on=on,
                by="Yiannis",
            )
            if row:
                places[person_id] = row
        render_pipeline_page(built, "Yiannis", places)

    app = AppTest.from_function(page).run(timeout=30)
    assert not app.exception
    captions = [item.value for item in app.caption]
    for _person_id, _name, _place, label in specs:
        if label:
            assert label in captions
    assert captions.count("Unclear") == 1
    markdown = " ".join(item.value for item in app.markdown)
    assert "Fay" in markdown
    location = next(box for box in app.selectbox if box.label == "Location")
    app = location.set_value("UK").run(timeout=30)
    assert not app.exception
    text = " ".join(item.value for item in app.markdown)
    assert "Bea" in text
    assert "Ann" not in text
    assert "Fay" not in text
    assert "UK · London" in [item.value for item in app.caption]


def test_today_card_shows_the_live_location():
    desk = Desk()
    prospect = Prospect(name="Ada North", batch="", company="Northline", company_id=1, person_id=1, series_id=1)
    desk.start(prospect, on=ON, by="Gurpreet")
    task = desk.task(prospect, "S0")
    locations = {1: _row("UK", "United Kingdom", "London")}

    def page():
        import streamlit as st
        from datetime import date

        from lead_desk.g2_engine import Desk, Prospect
        from lead_desk.g3_view import render_today_page

        on = date(2026, 11, 30)
        built = Desk()
        person = Prospect(name="Ada North", batch="", company="Northline", company_id=1, person_id=1, series_id=1)
        built.start(person, on=on, by="Gurpreet")
        st.session_state.g3_open = built.task(person, "S0").task_id
        render_today_page(
            built,
            "Gurpreet",
            on,
            lambda: None,
            locations={1: {"location_bucket": "UK", "country": "United Kingdom", "location_text": "London"}},
        )

    app = AppTest.from_function(page).run(timeout=30)
    assert not app.exception
    captions = [item.value for item in app.caption]
    assert any(item.startswith("UK · London · S0") for item in captions)
    assert "UK · London" in captions
    label = row_label(
        {"name": "Ada North", "firm": "Northline", "stage": 0, "location_label": "UK · London", "next_action": "Reach out"},
        ON,
    )
    assert "UK · London" in label


def test_migration_is_additive_and_checks_the_bucket(db_url):
    sql = (ROOT / "migrations" / "010_person_location.sql").read_text(encoding="utf-8")
    upper = sql.upper()
    assert "CREATE TABLE IF NOT EXISTS PERSON_LOCATION" in upper
    assert "DROP " not in upper
    assert "DELETE " not in upper
    assert "TRUNCATE" not in upper
    with psycopg.connect(db_url, row_factory=dict_row) as conn:
        indexes = [row["indexname"] for row in conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'person_location'"
        ).fetchall()]
    assert "person_location_pkey" in indexes
    assert "person_location_bucket_idx" in indexes
    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(db_url) as conn:
            conn.execute("INSERT INTO companies (company_id, name) VALUES (1, 'Northline')")
            conn.execute("INSERT INTO people (person_id, company_id, name) VALUES (1, 1, 'Ada')")
            conn.execute(
                """
                INSERT INTO person_location (person_id, location_bucket, checked_at)
                VALUES (1, 'Mars', '2026-11-30 20:39:46+00')
                """
            )


def test_loaded_people_and_existing_cards_read_location_live(db_url):
    engine = _engine_with_g2(db_url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (company_id, name) VALUES (1, 'Northline')"))
        conn.execute(text("INSERT INTO series (series_id, company_id, name, status) VALUES (1, 1, 'Tracker', 'active')"))
        conn.execute(text("INSERT INTO people (person_id, company_id, series_id, name, title, contact_group) VALUES (1, 1, 1, 'Ada North', 'Director', 'A')"))
        conn.execute(text("INSERT INTO people (person_id, company_id, series_id, name, title, contact_group) VALUES (2, 1, 1, 'Bea South', 'Editor', 'B')"))
        conn.execute(
            text(
                """
                INSERT INTO person_location (person_id, location_bucket, country, location_text, checked_at)
                VALUES
                    (1, 'US', 'United States', 'Dallas', '2026-11-30 20:39:46+00'),
                    (2, 'Unclear', NULL, NULL, '2026-11-30 20:39:46+00')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO prospects (person_id, series_id, company_id, name, company, kind, status)
                VALUES (1, 1, 1, 'Ada North', 'Northline', 'cold', 'active')
                """
            )
        )
    with engine.connect() as conn:
        desk = load_desk(conn)
        rows = {row["name"]: row for row in contact_people(desk, ON)}
        model = build_model(desk, ON)
        g2 = load_g2_desk(conn)
    assert rows["Ada North"]["location_label"] == "US · Dallas"
    assert rows["Bea South"]["location_label"] == "Unclear"
    assert model["locations"][1]["location_bucket"] == "US"
    ada = next(prospect for prospect in g2.prospects if prospect.name == "Ada North")
    assert card_location(ada, model["locations"]) == "US · Dallas"
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE person_location
                SET location_bucket = 'UK', country = 'United Kingdom', location_text = 'London'
                WHERE person_id = 1
                """
            )
        )
    with engine.connect() as conn:
        again = build_model(load_desk(conn), ON)
        g2 = load_g2_desk(conn)
    ada = next(prospect for prospect in g2.prospects if prospect.name == "Ada North")
    assert card_location(ada, again["locations"]) == "UK · London"
    assert ada.person_id == 1


def test_upsert_person_location_is_idempotent_and_skips_a_missing_table(db_url, tmp_path: Path):
    bare = write_base(tmp_path / "bare.db")
    assert load_radar_sqlite(bare)["person_location"] == []
    first = upsert_radar(bare, db_url, sleeper=lambda _s: None)
    assert first["tables"]["person_location"] == {"new": 0, "updated": 0, "unchanged": 0}
    assert _location_rows(db_url) == []

    data = base_radar()
    data["people"].append({**data["people"][0], "person_id": 2, "name": "Bea South"})
    data["person_location"] = [
        {
            "person_id": 1,
            "location_bucket": "US",
            "country": "United States",
            "location_text": "Dallas",
            "source_url": "https://northline.example/ada",
            "evidence": "Lives in Dallas",
            "checked_at": CHECKED,
        },
        {
            "person_id": 2,
            "location_bucket": "Unclear",
            "country": None,
            "location_text": None,
            "source_url": None,
            "evidence": None,
            "checked_at": CHECKED,
        },
    ]
    path = tmp_path / "with.db"
    write_radar_sqlite(path, data)
    loaded = load_radar_sqlite(path)["person_location"]
    assert loaded[0]["checked_at"] == CHECKED
    assert loaded[0]["location_text"] == "Dallas"
    summary = upsert_radar(path, db_url, sleeper=lambda _s: None)
    assert summary["tables"]["person_location"]["new"] == 2
    stored = _location_rows(db_url)
    assert stored[0]["location_bucket"] == "US"
    assert stored[0]["location_text"] == "Dallas"
    assert stored[0]["country"] == "United States"
    assert stored[1]["location_bucket"] == "Unclear"
    assert stored[1]["country"] is None
    assert stored[1]["location_text"] is None
    assert stored[0]["checked_at"].isoformat().startswith("2026-11-30T20:39:46")

    engine = create_engine(db_url)
    with engine.begin() as conn:
        from lead_desk.actions import save_pipeline

        save_pipeline(conn, USER, 1, "Weevr", {"stage": "Meeting", "notes": "Keep this note"})

    again = upsert_radar(path, db_url, sleeper=lambda _s: None)
    assert again["tables"]["person_location"] == {"new": 0, "updated": 0, "unchanged": 2}
    assert _location_rows(db_url)[0]["first_seen_run_id"] == summary["run_id"]

    data["person_location"][0]["location_text"] = "Austin"
    changed = tmp_path / "changed.db"
    write_radar_sqlite(changed, data)
    updated = upsert_radar(changed, db_url, sleeper=lambda _s: None)
    assert updated["tables"]["person_location"]["updated"] == 1
    assert _location_rows(db_url)[0]["location_text"] == "Austin"
    assert _location_rows(db_url)[0]["first_seen_run_id"] == summary["run_id"]

    data["person_location"] = [data["person_location"][1]]
    shrunk = tmp_path / "shrunk.db"
    write_radar_sqlite(shrunk, data)
    upsert_radar(shrunk, db_url, sleeper=lambda _s: None)
    assert [row["person_id"] for row in _location_rows(db_url)] == [1, 2]

    with engine.connect() as conn:
        from lead_desk.actions import get_pipeline

        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Meeting"
    assert pipeline["notes"] == "Keep this note"
    sql = "\n".join(statement for statement, _params in build_statements({}, "radar.db")).lower()
    assert "delete from person_location" not in sql
    assert "pipeline" not in sql


def test_upsert_person_location_via_neon_http(db_url, tmp_path: Path):
    data = base_radar()
    data["person_location"] = [
        {
            "person_id": 1,
            "location_bucket": "EU",
            "country": "Germany",
            "location_text": "Berlin",
            "source_url": "https://northline.example/ada",
            "evidence": "Based in Berlin",
            "checked_at": CHECKED,
        }
    ]
    path = tmp_path / "radar.db"
    write_radar_sqlite(path, data)
    http = ExecutingHttp(db_url, forbid_human=True)
    client = NeonHttpTransport(
        "postgresql://lead_desk:secret@ep-abc-pooler.eu-west-2.aws.neon.tech/neondb?sslmode=require",
        http_post=http,
        sleeper=lambda _s: None,
    )
    summary = upsert_radar(path, db_url, transport=client, sleeper=lambda _s: None)
    assert summary["tables"]["person_location"]["new"] == 1
    assert len(http.calls) == 1
    row = _location_rows(db_url)[0]
    assert row["location_bucket"] == "EU"
    assert row["location_text"] == "Berlin"
    again = upsert_radar(path, db_url, transport=client, sleeper=lambda _s: None)
    assert again["tables"]["person_location"]["unchanged"] == 1
    assert again["tables"]["person_location"]["updated"] == 0


def _location_rows(url: str) -> list[dict]:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT person_id, location_bucket, country, location_text, source_url, evidence,
                   checked_at, first_seen_run_id
            FROM person_location
            ORDER BY person_id
            """
        ).fetchall()


def _engine_with_g2(url: str):
    engine = create_engine(url)
    sql = (ROOT / "migrations" / "007_g2_new_tables.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in split_sql(sql):
            conn.execute(text(statement))
    return engine
