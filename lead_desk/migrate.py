"""Apply migrations/*.sql with psycopg on the unpooled URL."""

from __future__ import annotations

import sys
from pathlib import Path

import psycopg

from lead_desk.retry import retry
from lead_desk.urls import migration_database_url, redact, to_libpq

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "migrations"
LOCK_KEY = 824611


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


def apply_migrations(database_url: str, migrations_dir: Path | None = None) -> list[str]:
    folder = migrations_dir or MIGRATIONS
    url = to_libpq(database_url)
    applied: list[str] = []

    def connect():
        return psycopg.connect(url, connect_timeout=10)

    conn = retry(connect, retry_on=(psycopg.OperationalError,))
    try:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            have = {row[0] for row in conn.execute("SELECT filename FROM schema_migrations").fetchall()}
            for path in sorted(folder.glob("*.sql")):
                if path.name in have:
                    continue
                for statement in split_sql(path.read_text()):
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (filename) VALUES (%s)",
                    (path.name,),
                )
                applied.append(path.name)
        conn.commit()
    finally:
        conn.close()
    return applied


def main(argv: list[str] | None = None) -> int:
    del argv
    url = migration_database_url()
    if not url:
        sys.stderr.write(
            "Set DATABASE_URL_UNPOOLED (preferred) or DATABASE_URL before running migrations.\n"
        )
        return 1
    try:
        applied = apply_migrations(url)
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
