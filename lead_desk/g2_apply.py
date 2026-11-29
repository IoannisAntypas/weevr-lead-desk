"""Dry-run review of the unapplied G2 migration.

This module never opens a database connection. Calling it with apply=True
still refuses to connect.
"""

from __future__ import annotations

import re
from pathlib import Path

from lead_desk.migrate import split_sql

ROOT = Path(__file__).resolve().parents[1]
SQL_PATH = ROOT / "migrations" / "007_g2_new_tables.sql"
V2_DEV_BRANCH = "br-polished-thunder-zae5b7dq"
NEW_TABLES = (
    "prospects",
    "tasks",
    "drafts",
    "events",
    "contact_history",
    "connections",
)
EXISTING_TABLES = (
    "companies",
    "series",
    "studies",
    "people",
    "opportunities",
    "sync_runs",
    "pipeline",
    "contact_log",
    "drops",
    "audit_log",
    "sources",
    "log",
    "meta",
    "outreach",
    "outreach_variant",
    "schema_migrations",
)
_WRITE = re.compile(r"\b(DROP|TRUNCATE|INSERT|UPDATE|DELETE)\b", re.IGNORECASE)


class ApplyRefused(RuntimeError):
    """The G2 SQL must not be applied."""


def load_sql() -> str:
    return SQL_PATH.read_text(encoding="utf-8")


def check_sql(sql: str) -> list[str]:
    """Return statement kinds. Raise if the file writes an existing table."""
    created = []
    for statement in split_sql(sql):
        if _WRITE.search(statement):
            raise ApplyRefused("refusing: SQL contains a write keyword")
        for table in EXISTING_TABLES:
            if re.search(rf"\b(ALTER TABLE|DROP TABLE|INSERT INTO|DELETE FROM|UPDATE)\s+{table}\b", statement, re.I):
                raise ApplyRefused(f"refusing: SQL touches existing table {table}")
        head = statement.lstrip()
        if re.match(r"CREATE TABLE\s+(\w+)", head, re.I):
            name = re.match(r"CREATE TABLE\s+(\w+)", head, re.I).group(1)
            if name not in NEW_TABLES:
                raise ApplyRefused(f"refusing: unexpected table {name}")
            created.append(name)
            continue
        if re.match(r"CREATE UNIQUE INDEX\s+\w+\s+ON\s+prospects\b", head, re.I):
            continue
        if re.match(r"ALTER TABLE\s+(tasks|drafts)\s+ADD CONSTRAINT\s+\w+\s+FOREIGN KEY\b", head, re.I):
            continue
        raise ApplyRefused("refusing: statement is not a new-table create or its own foreign key")
    if created != list(NEW_TABLES):
        raise ApplyRefused(f"refusing: tables are {created}")
    return created


def review_g2_sql(
    *,
    branch: str | None = None,
    existing_tables: list[str] | None = None,
    apply: bool = False,
) -> str:
    """Return the SQL. apply defaults to false and never connects."""
    sql = load_sql()
    check_sql(sql)
    if not apply:
        return sql
    if branch != V2_DEV_BRANCH:
        raise ApplyRefused("refusing: target is not Neon branch v2-dev / br-polished-thunder-zae5b7dq")
    present = sorted(set(existing_tables or []) & set(NEW_TABLES))
    if present:
        raise ApplyRefused(f"refusing: new tables already exist: {present}")
    raise ApplyRefused("refusing to connect or apply SQL")
