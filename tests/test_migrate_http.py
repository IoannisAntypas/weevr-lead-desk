"""Migrations can run through the Neon HTTPS batch, not only psycopg."""

import json

import psycopg

from lead_desk.migrate import apply_migrations
from sync.transport import PsycopgTransport


def test_migrate_via_neon_http(db_url):
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO public")
    calls = []

    def post(url, headers, payload, timeout):
        calls.append(payload)
        assert url.endswith("/sql")
        assert headers.get("Neon-Connection-String")
        statements = [(item["query"], item.get("params") or []) for item in payload["queries"]]
        read_only = headers.get("Neon-Batch-Read-Only") == "true"
        results = PsycopgTransport(db_url, sleeper=lambda _s: None).run_transaction(
            statements, read_only=read_only
        )
        body = {
            "results": [
                {
                    "fields": [{"name": column, "dataTypeID": 25} for column in result.columns],
                    "rows": result.rows,
                    "command": "SELECT",
                }
                for result in results
            ]
        }
        return 200, json.dumps(body, default=str)

    applied = apply_migrations(
        "postgresql://user:secret@ep-abc.eu-west-2.aws.neon.tech/neondb?sslmode=require",
        transport="neon-http",
        http_post=post,
    )
    assert applied == [
        "001_init.sql",
        "002_radar_extras.sql",
        "003_outreach.sql",
        "004_opportunity_notes.sql",
        "005_dm_variants.sql",
        "006_variant_choice.sql",
        "008_hidden_people.sql",
        "009_prepared_drafts.sql",
        "010_person_location.sql",
    ]
    assert calls and all("queries" in payload for payload in calls)
    with psycopg.connect(db_url) as conn:
        names = {row[0] for row in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    assert {"companies", "series", "studies", "people", "person_location", "sources", "log", "meta", "pipeline", "drops", "outreach", "outreach_variant"} <= names