"""Load data/sample-data.json with two sync runs, then the human seed."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import psycopg
from sqlalchemy import create_engine

from lead_desk.actions import drop_entity, log_contact, save_pipeline
from lead_desk.urls import to_libpq, to_sqlalchemy
from sync.sqlite_io import write_radar_sqlite, write_schema_sqlite
from sync.upsert import upsert_radar

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample-data.json"


def load_sample(path: Path | None = None) -> dict:
    return json.loads((path or SAMPLE).read_text())


def radar_subset(data: dict, series_ids: set[int], overrides: dict | None = None) -> dict:
    overrides = overrides or {}
    series = []
    for row in data["series"]:
        if row["series_id"] not in series_ids:
            continue
        copied = dict(row)
        extra = overrides.get(str(row["series_id"])) or {}
        copied.update(extra)
        series.append(copied)
    company_ids = {row["company_id"] for row in series}
    return {
        "companies": [row for row in data["companies"] if row["company_id"] in company_ids],
        "series": series,
        "studies": [row for row in data["studies"] if row["series_id"] in series_ids],
        "people": [row for row in data["people"] if row.get("series_id") in series_ids],
        "opportunities": [row for row in data["opportunities"] if row["series_id"] in series_ids],
    }


def _already_seeded(url: str) -> bool:
    with psycopg.connect(to_libpq(url)) as conn:
        row = conn.execute("SELECT count(*) FROM sync_runs").fetchone()
    return bool(row and row[0])


def _demo_human(database_url: str, data: dict) -> None:
    """A few saved edits so a local desk is not an empty pipeline."""
    person = next(
        (
            row
            for row in data["people"]
            if row.get("series_id") == 14 and row.get("contact_group") == "A"
        ),
        None,
    )
    company = next((row for row in data["companies"] if person and row["company_id"] == person["company_id"]), None)
    yiannis = {"email": "yiannis@weevr.io", "name": "Yiannis", "role": "admin"}
    gurpreet = {"email": "gurpreet@weevr.io", "name": "Gurpreet", "role": "member"}
    engine = create_engine(to_sqlalchemy(database_url), pool_pre_ping=True)
    with engine.begin() as conn:
        save_pipeline(
            conn,
            yiannis,
            1,
            "Weevr",
            {
                "stage": "Meeting",
                "owner": "Yiannis",
                "notes": "Ask for the regional cut before the next edition.",
                "contacted_date": "2026-11-12",
                "meeting_date": "2026-11-24",
            },
        )
        save_pipeline(
            conn,
            gurpreet,
            14,
            "Weevr",
            {
                "stage": "Contacted",
                "owner": "Gurpreet",
                "notes": "Sent the pulse note.",
                "contacted_date": "2026-11-10",
            },
        )
        if person and company:
            log_contact(
                conn,
                gurpreet,
                name=person["name"],
                contact_date="2026-11-10",
                business="Weevr",
                person_id=person["person_id"],
                series_id=14,
                company_id=company["company_id"],
                company=company["name"],
                note="Sent the pulse note.",
            )
        drop_entity(
            conn,
            gurpreet,
            entity_type="series",
            entity_id=4,
            reason="Not relevant",
            note="They run this research in-house.",
        )


def seed_database(database_url: str, data: dict | None = None, *, force: bool = False, demo: bool = False) -> dict:
    data = data or load_sample()
    if not force and _already_seeded(database_url):
        raise RuntimeError("This database already has a sync run. Refusing to seed it again.")
    if "seed" not in data:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.db"
            write_schema_sqlite(path, data)
            summary = upsert_radar(path, database_url, sleeper=lambda _s: None, source="sample-data.json")
        if demo:
            _demo_human(database_url, data)
        return {"first": summary, "second": summary}
    seed = data["seed"]
    first_ids = set(seed["first_run_series_ids"])
    all_ids = {row["series_id"] for row in data["series"]}
    first = radar_subset(data, first_ids, seed.get("first_run_series_overrides"))
    second = radar_subset(data, all_ids)
    with tempfile.TemporaryDirectory() as tmp:
        first_path = Path(tmp) / "first.db"
        second_path = Path(tmp) / "second.db"
        write_radar_sqlite(first_path, first)
        write_radar_sqlite(second_path, second)
        first_summary = upsert_radar(
            first_path, database_url, sleeper=lambda _s: None, source="sample-data.json (first run)"
        )
        second_summary = upsert_radar(
            second_path, database_url, sleeper=lambda _s: None, source="sample-data.json (second run)"
        )
    engine = create_engine(to_sqlalchemy(database_url), pool_pre_ping=True)
    with engine.begin() as conn:
        for row in seed.get("human", {}).get("pipeline") or []:
            user = {"email": "seed@weevr.example", "name": row.get("owner") or "Seed", "role": "sales"}
            save_pipeline(conn, user, row["series_id"], row.get("business") or "Weevr", row)
        for row in seed.get("human", {}).get("contact_log") or []:
            user = {"email": "seed@weevr.example", "name": row.get("logged_by") or "Seed", "role": "sales"}
            log_contact(conn, user, **{key: row[key] for key in row if key != "logged_by"})
        for row in seed.get("human", {}).get("drops") or []:
            user = {"email": "seed@weevr.example", "name": row.get("dropped_by") or "Seed", "role": "sales"}
            drop_entity(
                conn,
                user,
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                reason=row["reason"],
                note=row.get("note"),
            )
    return {"first": first_summary, "second": second_summary}
