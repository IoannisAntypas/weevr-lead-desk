"""Each test gets an empty migrated database."""

from __future__ import annotations

import os

import psycopg
import pytest

from lead_desk.migrate import apply_migrations

TEST_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://lead_desk:lead_desk@127.0.0.1:5432/weevr_lead_desk_test",
)


@pytest.fixture()
def db_url():
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute("GRANT ALL ON SCHEMA public TO lead_desk")
        conn.execute("GRANT ALL ON SCHEMA public TO public")
    apply_migrations(TEST_URL)
    return TEST_URL
