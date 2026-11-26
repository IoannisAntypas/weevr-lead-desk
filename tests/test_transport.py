"""The same upsert SQL runs through psycopg and the Neon HTTP batch."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from sqlalchemy import create_engine

from lead_desk.actions import get_pipeline, log_contact, save_pipeline
from lead_desk.migrate import apply_migrations
from lead_desk.urls import http_target, to_sqlalchemy
from sync.readback import collect_readback
from sync.transport import NeonHttpTransport, PsycopgTransport, parse_http_body
from sync.upsert import upsert_radar
from tests.conftest import TEST_URL
from tests.fixtures import USER, write_base, write_changed


def _reset():
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO public")
    apply_migrations(TEST_URL)


def _snapshot(url: str) -> dict:
    with psycopg.connect(url, row_factory=dict_row) as conn:
        series = conn.execute(
            "SELECT series_id, name, confidence, first_seen_run_id FROM series ORDER BY series_id"
        ).fetchall()
        opportunities = conn.execute(
            "SELECT opp_id, radar_status, email_subject FROM opportunities ORDER BY opp_id"
        ).fetchall()
        pipeline = conn.execute(
            "SELECT series_id, business, stage, owner, notes, contacted_date::text AS contacted_date FROM pipeline ORDER BY series_id"
        ).fetchall()
        contacts = conn.execute(
            "SELECT name, note, contact_date::text AS contact_date FROM contact_log ORDER BY contact_id"
        ).fetchall()
        runs = conn.execute(
            "SELECT new_count, updated_count, unchanged_count FROM sync_runs ORDER BY run_id"
        ).fetchall()
    return {
        "series": series,
        "opportunities": opportunities,
        "pipeline": pipeline,
        "contacts": contacts,
        "runs": runs,
    }


def _scenario(url: str, transport, tmp_path: Path) -> dict:
    upsert_radar(write_base(tmp_path / "v1.db"), url, transport=transport, sleeper=lambda _s: None)
    engine = create_engine(to_sqlalchemy(url), pool_pre_ping=True)
    with engine.begin() as conn:
        save_pipeline(
            conn,
            USER,
            1,
            "Weevr",
            {
                "stage": "Replied",
                "owner": "Riley Chen",
                "notes": "Asked for the regional cut",
                "contacted_date": date(2026, 11, 2),
            },
        )
        log_contact(
            conn,
            USER,
            name="Maya Ellison",
            contact_date="2026-11-02",
            business="Weevr",
            person_id=1,
            series_id=1,
            company_id=1,
            company="Northline Partners",
        )
    upsert_radar(write_changed(tmp_path / "v2.db"), url, transport=transport, sleeper=lambda _s: None)
    with engine.connect() as conn:
        pipeline = get_pipeline(conn, 1, "Weevr")
    assert pipeline["stage"] == "Replied"
    assert pipeline["owner"] == "Riley Chen"
    assert pipeline["notes"] == "Asked for the regional cut"
    assert pipeline["contacted_date"] == date(2026, 11, 2)
    return _snapshot(url)


class ExecutingHttp:
    """Stand-in for https://<host>/sql. One POST is one transaction on local Postgres."""

    def __init__(self, database_url: str, *, forbid_human: bool = False):
        self.database_url = database_url
        self.forbid_human = forbid_human
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "headers": headers, "payload": payload, "timeout": timeout})
        assert url.startswith("https://") and url.endswith("/sql")
        assert headers["Neon-Connection-String"]
        assert "queries" in payload
        statements = [(item["query"], item.get("params") or []) for item in payload["queries"]]
        if self.forbid_human:
            joined = "\n".join(sql.lower() for sql, _ in statements)
            for banned in ("pipeline", "contact_log", "drops", "audit_log"):
                assert banned not in joined
        read_only = headers.get("Neon-Batch-Read-Only") == "true"
        results = PsycopgTransport(self.database_url, sleeper=lambda _s: None).run_transaction(
            statements, read_only=read_only
        )
        body = {
            "results": [
                {
                    "command": "SELECT",
                    "fields": [{"name": column, "dataTypeID": 25} for column in result.columns],
                    "rowCount": len(result.rows),
                    "rows": result.rows,
                }
                for result in results
            ]
        }
        return 200, json.dumps(body, default=str)


def test_both_transports_match(db_url, tmp_path: Path):
    _reset()
    psycopg_snap = _scenario(db_url, "psycopg", tmp_path / "pg")
    _reset()
    http = ExecutingHttp(db_url, forbid_human=True)
    client = NeonHttpTransport(
        "postgresql://lead_desk:secret@ep-abc-pooler.eu-west-2.aws.neon.tech/neondb?sslmode=require",
        http_post=http,
        sleeper=lambda _s: None,
    )
    http_snap = _scenario(db_url, client, tmp_path / "http")
    assert http_snap == psycopg_snap
    # Two upserts, each one HTTPS POST, even though the URL we were given was pooled.
    assert len(http.calls) == 2
    assert http.calls[0]["url"] == "https://ep-abc.eu-west-2.aws.neon.tech/sql"
    assert "-pooler" not in http.calls[0]["headers"]["Neon-Connection-String"]
    assert "sslmode=require" in http.calls[0]["headers"]["Neon-Connection-String"]
    # Readback is also one batch, and it can see the human rows the upsert left alone.
    read_http = ExecutingHttp(db_url)
    read_client = NeonHttpTransport(db_url, http_post=read_http, sleeper=lambda _s: None)
    via_http = collect_readback(read_client)
    via_pg = collect_readback(PsycopgTransport(db_url, sleeper=lambda _s: None))
    assert via_http["pipeline"] == via_pg["pipeline"]
    assert via_http["contact_log"] == via_pg["contact_log"]
    assert len(read_http.calls) == 1
    assert len(read_http.calls[0]["payload"]["queries"]) == 5
    assert via_http["outreach"] == via_pg["outreach"]
    assert via_http["outreach_variant"] == via_pg["outreach_variant"]
    assert read_http.calls[0]["headers"]["Neon-Batch-Read-Only"] == "true"


def test_pooler_host_rewritten():
    endpoint, direct = http_target(
        "postgresql://user:secret@ep-abc-pooler.eu-west-2.aws.neon.tech/neondb?sslmode=require"
    )
    assert endpoint == "https://ep-abc.eu-west-2.aws.neon.tech/sql"
    assert direct.startswith("postgresql://user:secret@ep-abc.eu-west-2.aws.neon.tech/")
    assert "-pooler" not in direct


def test_neon_http_retries_then_parses():
    calls = {"n": 0}

    def post(url, headers, payload, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            return 503, "unavailable"
        return 200, json.dumps(
            {
                "results": [
                    {
                        "fields": [{"name": "ok", "dataTypeID": 23}],
                        "rows": [{"ok": 1}],
                        "rowCount": 1,
                        "command": "SELECT",
                    }
                ]
            }
        )

    client = NeonHttpTransport(
        "postgresql://u:p@ep-abc.eu-west-2.aws.neon.tech/db",
        http_post=post,
        sleeper=lambda _s: None,
    )
    results = client.run_transaction([("SELECT 1", [])])
    assert calls["n"] == 3
    assert results[0].rows == [{"ok": 1}]


def test_neon_http_does_not_retry_sql_errors():
    calls = {"n": 0}

    def post(url, headers, payload, timeout):
        calls["n"] += 1
        return 400, json.dumps({"message": "syntax error at or near NOPE"})

    client = NeonHttpTransport(
        "postgresql://u:p@ep-abc.eu-west-2.aws.neon.tech/db",
        http_post=post,
        sleeper=lambda _s: None,
    )
    try:
        client.run_transaction([("NOPE", [])])
        raised = False
    except Exception as exc:
        raised = True
        assert "syntax error" in str(exc)
    assert raised
    assert calls["n"] == 1


def test_parse_array_rows():
    body = json.dumps(
        {
            "fields": [{"name": "id", "dataTypeID": 23}, {"name": "name", "dataTypeID": 25}],
            "rows": [[1, "Maya"]],
            "command": "SELECT",
        }
    )
    parsed = parse_http_body(body, batched=False)
    assert parsed[0].rows == [{"id": 1, "name": "Maya"}]
