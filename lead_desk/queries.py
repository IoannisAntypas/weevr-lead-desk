"""Read models for the desk. Sync never calls these to write."""

from __future__ import annotations

from sqlalchemy import text

from lead_desk.location import stamp_locations


def fetch_all(conn, sql: str, params: dict | None = None) -> list[dict]:
    result = conn.execute(text(sql), params or {})
    return [dict(row) for row in result.mappings()]


def load_desk(conn) -> dict:
    desk = {
        "companies": fetch_all(conn, "SELECT * FROM companies ORDER BY name"),
        "series": fetch_all(conn, "SELECT * FROM series ORDER BY name"),
        "studies": fetch_all(conn, "SELECT * FROM studies ORDER BY p_date, study_id"),
        "people": fetch_all(
            conn,
            """
            SELECT p.*, c.name AS company_name
            FROM people p
            JOIN companies c ON c.company_id = p.company_id
            ORDER BY p.name, p.person_id
            """,
        ),
        "person_location": fetch_all(
            conn,
            """
            SELECT person_id, location_bucket, country, location_text, source_url, evidence, checked_at
            FROM person_location
            ORDER BY person_id
            """,
        ),
        "opportunities": fetch_all(conn, "SELECT * FROM opportunities ORDER BY opp_id"),
        "pipeline": fetch_all(conn, "SELECT * FROM pipeline"),
        "contact_log": fetch_all(conn, "SELECT * FROM contact_log ORDER BY contact_date, contact_id"),
        "drops": fetch_all(conn, "SELECT * FROM drops ORDER BY dropped_at, drop_id"),
        "outreach": fetch_all(conn, "SELECT * FROM outreach ORDER BY company_id, name_key"),
        "variants": fetch_all(
            conn,
            """
            SELECT company_id, name_key, series_id, opp_id, variant_assigned, variant_choice,
                   variant_sent, draft_text_sent, reply_outcome, reply_at, link_sent_at,
                   updated_by, updated_at
            FROM outreach_variant
            ORDER BY company_id, name_key, series_id
            """,
        ),
        "runs": fetch_all(
            conn,
            """
            SELECT run_id, started_at, finished_at, source, new_count, updated_count, unchanged_count, detail
            FROM sync_runs
            ORDER BY run_id DESC
            """,
        ),
    }
    desk["locations"] = stamp_locations(desk)
    return desk


def audit_for_series(conn, series_id: int) -> list[dict]:
    return fetch_all(
        conn,
        """
        SELECT changed_at, actor_name, actor_email, field, old_value, new_value, entity_type
        FROM audit_log
        WHERE series_id = :series_id
        ORDER BY changed_at DESC, audit_id DESC
        """,
        {"series_id": series_id},
    )


def recent_audit(conn, limit: int = 300) -> list[dict]:
    """Audit rows, newest first. Times are London wall time, as text."""
    return fetch_all(
        conn,
        """
        SELECT
            to_char(changed_at AT TIME ZONE 'Europe/London', 'YYYY-MM-DD HH24:MI:SS') AS changed_at,
            actor_name,
            actor_email,
            entity_type,
            entity_id,
            field,
            old_value,
            new_value
        FROM audit_log
        ORDER BY audit_log.changed_at DESC, audit_id DESC
        LIMIT :limit
        """,
        {"limit": limit},
    )


def latest_run_id(runs: list[dict]) -> int | None:
    finished = [row["run_id"] for row in runs if row.get("finished_at")]
    if not finished:
        return None
    return max(finished)
