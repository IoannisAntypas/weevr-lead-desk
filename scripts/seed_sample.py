#!/usr/bin/env python3
"""Migrate if needed, then load data/sample-data.json into Postgres."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lead_desk.migrate import apply_migrations
from lead_desk.seed import seed_database
from lead_desk.urls import migration_database_url, redact


def main() -> int:
    url = migration_database_url()
    if not url:
        sys.stderr.write("Set DATABASE_URL_UNPOOLED or DATABASE_URL.\n")
        return 1
    try:
        apply_migrations(url)
        summary = seed_database(url, demo=True)
    except Exception as exc:
        sys.stderr.write(redact(url, f"{exc}\n"))
        return 1
    second = summary["second"]
    sys.stdout.write(
        f"Seeded. Latest run {second['run_id']}: {second['new']} new, {second['updated']} updated, {second['unchanged']} unchanged.\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
