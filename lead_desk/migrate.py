"""Apply migrations/*.sql with psycopg or Neon's HTTPS SQL endpoint."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lead_desk.urls import migration_database_url, redact
from sync.transport import make_transport

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
LOCK_KEY = 824611
UNAPPLIED_MARK = "-- UNAPPLIED"


def migration_paths(folder: Path) -> list[Path]:
    """SQL files the runner may apply.

    A file whose first lines contain ``-- UNAPPLIED`` is reviewed in git and
    is not applied, and is not recorded in schema_migrations.
    """
    ready = []
    for path in sorted(folder.glob("*.sql")):
        head = path.read_text(encoding="utf-8").splitlines()[:12]
        if any(line.strip() == UNAPPLIED_MARK for line in head):
            continue
        ready.append(path)
    return ready


def split_sql(sql: str) -> list[str]:
    """Split a migration file on semicolons. Statements contain no embedded semicolons."""
    parts: list[str] = []
    buf: list[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            statement = "\n".join(buf).strip().rstrip(";").strip()
            buf = []
            if statement:
                parts.append(statement)
    tail = "\n".join(buf).strip().rstrip(";").strip()
    if tail:
        parts.append(tail)
    return parts


def apply_migrations(
    database_url: str,
    migrations_dir: Path | None = None,
    *,
    transport: str = "psycopg",
    http_post=None,
) -> list[str]:
    """Apply pending SQL files in one transaction.

    ``transport`` is ``psycopg`` or ``neon-http``. The HTTPS transport is what
    you use from a machine that cannot complete a Postgres handshake.
    """
    folder = migrations_dir or MIGRATIONS
    client = make_transport(transport, database_url, http_post=http_post)
    client.run_transaction(
        [
            (
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """,
                [],
            )
        ]
    )
    found = client.run_transaction(
        [("SELECT filename FROM schema_migrations", [])],
        read_only=True,
    )
    have = {row["filename"] for row in found[0].rows}
    pending = [path for path in migration_paths(folder) if path.name not in have]
    if not pending:
        return []
    statements: list[tuple[str, list]] = [("SELECT pg_advisory_xact_lock($1::bigint)", [LOCK_KEY])]
    for path in pending:
        for statement in split_sql(path.read_text()):
            statements.append((statement, []))
        statements.append(
            ("INSERT INTO schema_migrations (filename) VALUES ($1::text)", [path.name])
        )
    client.run_transaction(statements)
    return [path.name for path in pending]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply migrations/*.sql to Postgres.")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--transport", choices=["psycopg", "neon-http"], default="psycopg")
    args = parser.parse_args(argv)
    url = args.database_url or migration_database_url()
    if not url:
        sys.stderr.write(
            "Set DATABASE_URL_UNPOOLED (preferred) or DATABASE_URL before running migrations.\n"
        )
        return 1
    try:
        applied = apply_migrations(url, transport=args.transport)
    except Exception as exc:
        sys.stderr.write(redact(url, f"Migration failed: {exc}\n"))
        return 1
    if applied:
        sys.stdout.write("Applied: " + ", ".join(applied) + "\n")
    else:
        sys.stdout.write("Migrations already applied.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
