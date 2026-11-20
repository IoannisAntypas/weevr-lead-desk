"""Pooled SQLAlchemy engine for the Streamlit app.

Migrations use the unpooled URL. This module uses DATABASE_URL, with
pool_pre_ping and a short retry while Neon wakes from scale-to-zero.
"""

from __future__ import annotations

import streamlit as st
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from lead_desk.migrate import apply_migrations
from lead_desk.retry import retry
from lead_desk.urls import migration_database_url, pooled_database_url, to_sqlalchemy

_ENGINES: dict[str, object] = {}
_MIGRATED = {"done": False}


def connect_engine(url: str, on_wait=None):
    def once():
        engine = create_engine(
            to_sqlalchemy(url),
            pool_pre_ping=True,
            pool_recycle=300,
            pool_size=5,
            max_overflow=2,
            connect_args={"connect_timeout": 10},
        )
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return engine

    return retry(once, on_wait=on_wait, retry_on=(OperationalError,))


def ensure_migrated() -> None:
    if _MIGRATED["done"]:
        return
    url = migration_database_url()
    if not url:
        return
    apply_migrations(url)
    _MIGRATED["done"] = True


def recycle_engine() -> None:
    """Drop pooled connections so the next page reads the commit just made."""
    url = pooled_database_url()
    engine = _ENGINES.pop(url, None) if url else None
    if engine is not None:
        engine.dispose()


def get_engine():
    url = pooled_database_url()
    if not url:
        st.error("Set DATABASE_URL in secrets. The app uses the pooled Neon connection.")
        st.stop()
    if url in _ENGINES:
        return _ENGINES[url]
    notice = st.empty()

    def on_wait(attempt, delay, exc):
        notice.info(f"Waking the database… retrying in {int(delay)} seconds.")

    try:
        with st.spinner("Waking the database…"):
            ensure_migrated()
            engine = connect_engine(url, on_wait=on_wait)
    except Exception:
        notice.empty()
        st.error("The database did not respond. It may still be waking up. Wait a moment and try again.")
        if st.button("Try again"):
            st.rerun()
        st.stop()
    notice.empty()
    _ENGINES[url] = engine
    return engine
