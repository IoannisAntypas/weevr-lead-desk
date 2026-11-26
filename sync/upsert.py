"""Upsert a Study Radar SQLite file into Postgres in one transaction."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lead_desk.urls import redact, sync_database_url
from sync.drafts import fallback_statements, load_drafts_csv, newest_drafts_csv
from sync.plan import build_statements
from sync.sqlite_io import load_radar_sqlite
from sync.transport import make_transport


def upsert_radar(
    sqlite_path: str | Path,
    database_url: str,
    *,
    transport: str | object = "psycopg",
    http_post=None,
    sleeper=None,
    on_wait=None,
    attempts: int = 5,
    source: str | None = None,
    drafts_path: str | Path | None = None,
) -> dict:
    """Insert new radar rows and update radar-owned columns.

    Human-owned fields (pipeline, contact log, drops, audit) are not in the
    statement list. Dropped rows stay archived because this function never
    writes the drops table. Rows inserted by this run have first_seen_run_id
    equal to the new sync_runs.run_id, which is what "new this run" means.
    """
    data = load_radar_sqlite(sqlite_path)
    statements = build_statements(data, source=source or str(sqlite_path))
    if isinstance(transport, str):
        client = make_transport(
            transport,
            database_url,
            http_post=http_post,
            sleeper=sleeper,
            on_wait=on_wait,
            attempts=attempts,
        )
    else:
        client = transport
    results = client.run_transaction(statements)
    if not results or not results[-1].rows:
        raise RuntimeError("Upsert finished without a sync run row")
    row = results[-1].rows[0]
    detail = row.get("detail")
    if isinstance(detail, str):
        detail = json.loads(detail)
    week, csv_path = newest_drafts_csv(drafts_path)
    draft_rows = load_drafts_csv(csv_path)
    draft_sql = fallback_statements(draft_rows, week)
    if draft_sql:
        client.run_transaction(draft_sql)
    return {
        "run_id": row["run_id"],
        "new": row["new_count"],
        "updated": row["updated_count"],
        "unchanged": row["unchanged_count"],
        "tables": detail,
        "drafts": len(draft_sql),
    }


def _cli_wait(attempt: int, delay: float, exc: BaseException) -> None:
    sys.stderr.write(f"Waking the database… retrying in {delay:.0f}s (attempt {attempt}).\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upsert radar.db into Postgres. Does not touch human-owned fields.")
    parser.add_argument("sqlite_path", help="Path to a Study Radar SQLite file")
    parser.add_argument("--database-url", default=None, help="Overrides DATABASE_URL / DATABASE_URL_UNPOOLED")
    parser.add_argument("--transport", choices=["psycopg", "neon-http"], default="psycopg")
    parser.add_argument(
        "--drafts",
        default=None,
        help="Weekly folder or drafts.csv. Fills dm_a and dm_b only where radar.db left both empty.",
    )
    args = parser.parse_args(argv)
    url = args.database_url or sync_database_url(args.transport)
    if not url:
        sys.stderr.write("Set DATABASE_URL, or pass --database-url. neon-http prefers DATABASE_URL_UNPOOLED.\n")
        return 1
    try:
        summary = upsert_radar(
            args.sqlite_path,
            url,
            transport=args.transport,
            on_wait=_cli_wait,
            drafts_path=args.drafts,
        )
    except Exception as exc:
        sys.stderr.write(redact(url, f"{exc}\n"))
        return 1
    json.dump(summary, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
