"""The synthetic sample survives a second sync with its human edits intact."""

from lead_desk.model import build_model
from lead_desk.queries import load_desk
from lead_desk.seed import load_sample, seed_database
from lead_desk.urls import to_sqlalchemy
from sqlalchemy import create_engine

from sync.upsert import upsert_radar
from sync.sqlite_io import write_radar_sqlite
from lead_desk.seed import radar_subset


def test_sample_seed_keeps_human_work(db_url, tmp_path):
    data = load_sample()
    summary = seed_database(db_url, data)
    assert summary["second"]["new"] > 0
    assert summary["second"]["updated"] >= 1

    engine = create_engine(to_sqlalchemy(db_url), pool_pre_ping=True)
    with engine.connect() as conn:
        model = build_model(load_desk(conn))
    by_id = {lead["series_id"]: lead for lead in model["leads"]}
    assert by_id[12]["new_this_run"] is True
    assert by_id[1]["new_this_run"] is False
    assert by_id[1]["pipeline"]["Weevr"]["stage"] == "Meeting"
    assert by_id[1]["pipeline"]["Weevr"]["notes"].startswith("Ask for the regional cut")
    assert by_id[15]["archived"] is True
    owen = next(person for person in model["people"] if person["name"] == "Owen Clarke")
    assert owen["lock_until"] is not None
    assert owen["flag"] is True
    assert by_id[8]["contacts"]["Weevr"] is None

    full = radar_subset(data, {row["series_id"] for row in data["series"]})
    path = tmp_path / "again.db"
    write_radar_sqlite(path, full)
    upsert_radar(path, db_url, sleeper=lambda _s: None)
    with engine.connect() as conn:
        again = build_model(load_desk(conn))
    again_by_id = {lead["series_id"]: lead for lead in again["leads"]}
    assert again_by_id[15]["archived"] is True
    assert again_by_id[1]["pipeline"]["Weevr"]["stage"] == "Meeting"
    assert again_by_id[1]["pipeline"]["Weevr"]["notes"].startswith("Ask for the regional cut")
