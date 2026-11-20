"""Pluggable Postgres transports.

psycopg speaks the wire protocol and is the default for local development.
neon-http posts the same SQL to https://<host>/sql. A ``queries`` array runs
as one transaction on the Neon proxy, which is what a laptop can use when
TCP/5432 opens but the handshake never finishes.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Sequence

import psycopg
from psycopg.rows import dict_row

from lead_desk.retry import retry
from lead_desk.urls import http_target, redact, to_libpq

_DOLLAR = re.compile(r"\$\d+")
HttpPost = Callable[[str, dict, dict, float], tuple[int, str]]


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[dict]


@dataclass
class TransportCall:
    """Recorded by tests that mock the HTTP layer."""

    url: str
    headers: dict
    payload: dict


class NeonHttpError(RuntimeError):
    pass


def to_psycopg(sql: str) -> str:
    """Turn ``$1::date`` placeholders into ``%s`` for psycopg. Order is positional."""
    return _DOLLAR.sub("%s", sql)


def parse_http_body(body: str, *, batched: bool) -> list[QueryResult]:
    try:
        payload = json.loads(body) if body else {}
    except json.JSONDecodeError as exc:
        raise NeonHttpError(f"Neon HTTP returned non-JSON: {body[:300]}") from exc
    items = payload.get("results") if batched else [payload]
    if not isinstance(items, list):
        raise NeonHttpError("Neon HTTP response has no results list")
    parsed: list[QueryResult] = []
    for item in items:
        if not isinstance(item, dict):
            raise NeonHttpError("Neon HTTP result was not an object")
        fields = [col.get("name", "") for col in item.get("fields") or []]
        raw_rows = item.get("rows") or []
        rows: list[dict] = []
        for row in raw_rows:
            if isinstance(row, dict):
                rows.append(row)
            elif isinstance(row, list):
                rows.append(dict(zip(fields, row)))
            else:
                raise NeonHttpError("Neon HTTP row was not an object or array")
        parsed.append(QueryResult(fields, rows))
    return parsed


def default_http_post(url: str, headers: dict, payload: dict, timeout: float) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return exc.code, detail


class PsycopgTransport:
    name = "psycopg"

    def __init__(
        self,
        database_url: str,
        *,
        sleeper=None,
        on_wait=None,
        attempts: int = 5,
    ):
        self.database_url = to_libpq(database_url)
        self.sleeper = sleeper
        self.on_wait = on_wait
        self.attempts = attempts

    def run_transaction(
        self,
        statements: Sequence[tuple[str, Sequence]],
        *,
        read_only: bool = False,
    ) -> list[QueryResult]:
        def once():
            conn = psycopg.connect(self.database_url, connect_timeout=10, row_factory=dict_row)
            try:
                with conn.transaction():
                    if read_only:
                        conn.execute("SET TRANSACTION READ ONLY")
                    results: list[QueryResult] = []
                    for sql, params in statements:
                        cursor = conn.execute(to_psycopg(sql), params)
                        if cursor.description:
                            columns = [col.name for col in cursor.description]
                            results.append(QueryResult(columns, list(cursor.fetchall())))
                        else:
                            results.append(QueryResult([], []))
                return results
            finally:
                conn.close()

        kwargs = {"attempts": self.attempts, "retry_on": (psycopg.OperationalError,)}
        if self.sleeper is not None:
            kwargs["sleeper"] = self.sleeper
        if self.on_wait is not None:
            kwargs["on_wait"] = self.on_wait
        return retry(once, **kwargs)


class NeonHttpTransport:
    name = "neon-http"

    def __init__(
        self,
        database_url: str,
        *,
        http_post: HttpPost | None = None,
        sleeper=None,
        on_wait=None,
        attempts: int = 5,
        timeout: float = 90,
    ):
        self.database_url = database_url
        self.http_post = http_post or default_http_post
        self.sleeper = sleeper
        self.on_wait = on_wait
        self.attempts = attempts
        self.timeout = timeout
        self.calls: list[TransportCall] = []

    def run_transaction(
        self,
        statements: Sequence[tuple[str, Sequence]],
        *,
        read_only: bool = False,
    ) -> list[QueryResult]:
        endpoint, direct = http_target(self.database_url)
        if "-pooler." in to_libpq(self.database_url):
            sys.stderr.write(
                "neon-http is using the direct host. Pass DATABASE_URL_UNPOOLED when you can.\n"
            )
        headers = {
            "Content-Type": "application/json",
            "Neon-Connection-String": direct,
            "Neon-Batch-Isolation-Level": "ReadCommitted",
        }
        if read_only:
            headers["Neon-Batch-Read-Only"] = "true"
        payload = {
            "queries": [{"query": sql, "params": list(params)} for sql, params in statements]
        }
        batched = True

        def once():
            status, body = self.http_post(endpoint, headers, payload, self.timeout)
            self.calls.append(TransportCall(endpoint, dict(headers), payload))
            if status == 400:
                message = body
                try:
                    message = json.loads(body).get("message", body)
                except json.JSONDecodeError:
                    pass
                raise NeonHttpError(redact(direct, f"Neon SQL error: {message}"))
            if status >= 500 or status in (408, 429):
                raise NeonHttpError(f"Neon HTTP {status}")
            if status >= 400:
                raise NeonHttpError(redact(direct, f"Neon HTTP {status}: {body[:300]}"))
            return parse_http_body(body, batched=batched)

        # Retry cold-start and gateway errors only. NeonHttpError from a 400
        # is raised inside once() before this wrapper sees a retryable type.
        # 5xx is raised as NeonHttpError too, so retry that subclass only when
        # the message starts with "Neon HTTP".
        def attempt():
            try:
                return once()
            except NeonHttpError as exc:
                if str(exc).startswith("Neon HTTP"):
                    raise
                raise _SqlError(str(exc)) from exc

        kwargs = {"attempts": self.attempts, "retry_on": (NeonHttpError, urllib.error.URLError, TimeoutError, OSError)}
        if self.sleeper is not None:
            kwargs["sleeper"] = self.sleeper
        if self.on_wait is not None:
            kwargs["on_wait"] = self.on_wait
        try:
            return retry(attempt, **kwargs)
        except _SqlError as exc:
            raise NeonHttpError(str(exc)) from exc


class _SqlError(Exception):
    """SQL errors must not be retried. The batch already rolled back."""


def make_transport(name: str, database_url: str, *, http_post: HttpPost | None = None, **kwargs):
    if name == "psycopg":
        return PsycopgTransport(database_url, **kwargs)
    if name == "neon-http":
        return NeonHttpTransport(database_url, http_post=http_post, **kwargs)
    raise ValueError(f"Unknown transport {name!r}. Use psycopg or neon-http.")

