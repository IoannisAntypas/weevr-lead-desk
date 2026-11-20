"""Connection-string helpers. No Streamlit import, so scripts can use this."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse


def to_libpq(url: str) -> str:
    """A URL psycopg and Neon both accept (postgresql://, not the SQLAlchemy driver)."""
    url = url.strip()
    if url.startswith("postgresql+psycopg://"):
        url = "postgresql://" + url[len("postgresql+psycopg://") :]
    elif url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    return url


def to_sqlalchemy(url: str) -> str:
    url = to_libpq(url)
    return "postgresql+psycopg://" + url[len("postgresql://") :]


def http_target(database_url: str) -> tuple[str, str]:
    """HTTPS SQL endpoint and the direct connection string to send in the header.

    The SQL-over-HTTPS route is served on the compute host. A pooled URL
    (host contains ``-pooler``) is rewritten to the direct host.
    """
    libpq = to_libpq(database_url)
    parsed = urlparse(libpq)
    host = parsed.hostname or ""
    netloc = parsed.netloc
    if "-pooler." in host:
        host = host.replace("-pooler.", ".", 1)
        netloc = parsed.netloc.replace("-pooler.", ".", 1)
    direct = urlunparse(parsed._replace(scheme="postgresql", netloc=netloc))
    if not host:
        raise ValueError("Database URL has no host")
    return f"https://{host}/sql", direct


def _secrets_file() -> dict:
    path = Path(".streamlit/secrets.toml")
    if not path.is_file():
        return {}
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover
        return {}
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return data if isinstance(data, dict) else {}


def lookup_setting(names: list[str]) -> str | None:
    """Env, then Streamlit secrets, then .streamlit/secrets.toml."""
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    try:
        import streamlit as st

        secrets = st.secrets
        for name in names:
            if name in secrets and secrets[name]:
                return str(secrets[name])
    except Exception:
        pass
    data = _secrets_file()
    for name in names:
        value = data.get(name)
        if value:
            return str(value)
    return None


def pooled_database_url() -> str | None:
    return lookup_setting(["DATABASE_URL", "database_url"])


def unpooled_database_url() -> str | None:
    return lookup_setting(["DATABASE_URL_UNPOOLED", "database_url_unpooled"])


def migration_database_url() -> str | None:
    """Migrations always prefer the direct (unpooled) connection."""
    return unpooled_database_url() or pooled_database_url()


def sync_database_url(transport: str) -> str | None:
    """neon-http prefers the direct URL. psycopg uses whichever is set, pooled first."""
    if transport == "neon-http":
        return unpooled_database_url() or pooled_database_url()
    return pooled_database_url() or unpooled_database_url()


def redact(url: str | None, message: str) -> str:
    text = message
    if url:
        text = text.replace(url, "postgresql://***")
        libpq = to_libpq(url)
        text = text.replace(libpq, "postgresql://***")
    return text
