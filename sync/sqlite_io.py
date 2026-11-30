"""Read and write a Study Radar SQLite file. The file is opened read-only on sync."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

WINDOW_STATUSES = {
    "scheduled",
    "coming up",
    "contact now",
    "missed",
    "late: contact quickly",
    "overdue",
    "lapsed",
}

# Column order matches migrations/001_init.sql, without sync bookkeeping.
COMPANY_COLS = ["company_id", "name", "tier", "segment", "hq_country", "census_date"]
SERIES_COLS = [
    "series_id",
    "company_id",
    "name",
    "practice",
    "region",
    "type",
    "cycle_months",
    "last_p",
    "last_p_precision",
    "next_p",
    "next_p_precision",
    "confidence",
    "status",
    "landing_url",
    "repeatable",
    "tier",
    "new_in_2026",
]
STUDY_COLS = [
    "study_id",
    "series_id",
    "title",
    "p_date",
    "date_precision",
    "sample_size",
    "sample_n",
    "sample_qualifier",
    "sample_unit",
    "sample_note",
    "respondent_type",
    "markets",
    "fieldwork_dates",
    "partner",
    "key_finding",
    "cuts_shown",
    "cuts_missing",
    "questionnaire",
    "url",
    "gated",
]
PEOPLE_COLS = [
    "person_id",
    "company_id",
    "series_id",
    "name",
    "title",
    "role_in_study",
    "budget_holder",
    "contact_group",
    "source_url",
    "linkedin_url",
    "last_checked",
    "status",
]
# Human columns that exist on radar.db opportunities and must not be copied.
OPPORTUNITY_HUMAN = ("owner", "contacted_date", "outcome", "notes")
OPPORTUNITY_COLS = [
    "opp_id",
    "series_id",
    "person_id",
    "business",
    "window_start",
    "window_end",
    "radar_status",
    "email_subject",
    "email_body",
    "linkedin_note",
]

SOURCE_COLS = ["source_id", "company_id", "url", "type", "practice", "region", "works", "last_read"]
LOG_COLS = ["log_id", "date", "company", "url", "message"]
META_COLS = ["key", "value"]
LOCATION_COLS = [
    "person_id",
    "location_bucket",
    "country",
    "location_text",
    "source_url",
    "evidence",
    "checked_at",
]

DATE_COLS = {
    "census_date",
    "last_p",
    "next_p",
    "p_date",
    "last_checked",
    "window_start",
    "window_end",
}
INT_COLS = {
    "company_id",
    "series_id",
    "study_id",
    "person_id",
    "opp_id",
    "cycle_months",
    "sample_n",
}

SQLITE_SCHEMA = """
CREATE TABLE companies (
    company_id INTEGER PRIMARY KEY,
    name TEXT,
    tier TEXT,
    segment TEXT,
    hq_country TEXT,
    census_date TEXT
);
CREATE TABLE series (
    series_id INTEGER PRIMARY KEY,
    company_id INTEGER,
    name TEXT,
    practice TEXT,
    region TEXT,
    type TEXT,
    cycle_months INTEGER,
    last_p TEXT,
    last_p_precision TEXT,
    next_p TEXT,
    next_p_precision TEXT,
    confidence TEXT,
    status TEXT,
    landing_url TEXT,
    repeatable TEXT,
    tier TEXT,
    new_in_2026 TEXT
);
CREATE TABLE studies (
    study_id INTEGER PRIMARY KEY,
    series_id INTEGER,
    title TEXT,
    p_date TEXT,
    date_precision TEXT,
    sample_size TEXT,
    sample_n INTEGER,
    sample_qualifier TEXT,
    sample_unit TEXT,
    sample_note TEXT,
    respondent_type TEXT,
    markets TEXT,
    fieldwork_dates TEXT,
    partner TEXT,
    key_finding TEXT,
    cuts_shown TEXT,
    cuts_missing TEXT,
    questionnaire TEXT,
    url TEXT,
    gated TEXT
);
CREATE TABLE people (
    person_id INTEGER PRIMARY KEY,
    company_id INTEGER,
    series_id INTEGER,
    name TEXT,
    title TEXT,
    role_in_study TEXT,
    budget_holder TEXT,
    contact_group TEXT,
    source_url TEXT,
    linkedin_url TEXT,
    last_checked TEXT,
    status TEXT
);
CREATE TABLE opportunities (
    opp_id INTEGER PRIMARY KEY,
    series_id INTEGER,
    person_id INTEGER,
    business TEXT,
    window_start TEXT,
    window_end TEXT,
    status TEXT,
    owner TEXT,
    contacted_date TEXT,
    outcome TEXT,
    notes TEXT,
    email_subject TEXT,
    email_body TEXT,
    linkedin_note TEXT
);
CREATE TABLE contact_log (
    contact_id INTEGER PRIMARY KEY,
    name TEXT,
    company TEXT,
    date TEXT,
    business TEXT,
    source TEXT
);
"""


def clean_text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def clean_int(value) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def clean_date(value) -> str | None:
    """ISO date string, which both transports can send as a text parameter."""
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    return text[:10]


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row[0] for row in rows}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _map_row(row: sqlite3.Row, columns: list[str], wanted: list[str]) -> dict:
    present = set(columns)
    mapped = {}
    for name in wanted:
        if name not in present:
            mapped[name] = None
            continue
        raw = row[name]
        if name in DATE_COLS:
            mapped[name] = clean_date(raw)
        elif name in INT_COLS:
            mapped[name] = clean_int(raw)
        else:
            mapped[name] = clean_text(raw)
    return mapped


def _map_opportunity(row: sqlite3.Row, columns: list[str]) -> dict:
    present = set(columns)
    mapped = {}
    for name in OPPORTUNITY_COLS:
        if name == "radar_status":
            continue
        source = name if name in present else None
        raw = row[source] if source else None
        if name in DATE_COLS:
            mapped[name] = clean_date(raw)
        elif name in INT_COLS:
            mapped[name] = clean_int(raw)
        else:
            mapped[name] = clean_text(raw)
    if "radar_status" in present:
        mapped["radar_status"] = clean_text(row["radar_status"])
        mapped["radar_status_known"] = True
    elif "status" in present:
        status = clean_text(row["status"])
        if status is None or status.lower() in WINDOW_STATUSES:
            mapped["radar_status"] = status
            mapped["radar_status_known"] = True
        else:
            # A pipeline word in the old status column is human-owned. Leave it.
            mapped["radar_status"] = None
            mapped["radar_status_known"] = False
    else:
        mapped["radar_status"] = None
        mapped["radar_status_known"] = False
    for draft_column in ("dm_a", "dm_b", "draft_notes"):
        if draft_column in present:
            mapped[draft_column] = clean_text(row[draft_column])
            mapped[f"{draft_column}_known"] = True
        else:
            mapped[draft_column] = None
            mapped[f"{draft_column}_known"] = False
    # variant_sent and reply_outcome live on outreach_variant. Lead Desk is
    # the source of truth, so a copy of those columns on radar.db is ignored.
    return mapped


def open_readonly(path: str | Path) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def load_radar_sqlite(path: str | Path) -> dict[str, list[dict]]:
    """Load radar-owned rows. Human tables in the file are ignored."""
    conn = open_readonly(path)
    try:
        names = _table_names(conn)
        if "companies" not in names or "series" not in names:
            raise ValueError("radar.db is missing companies or series")
        data = {
            "companies": _load(conn, "companies", COMPANY_COLS),
            "series": _load(conn, "series", SERIES_COLS),
            "studies": _load(conn, "studies", STUDY_COLS) if "studies" in names else [],
            "people": _load(conn, "people", PEOPLE_COLS) if "people" in names else [],
            "person_location": _load(conn, "person_location", LOCATION_COLS) if "person_location" in names else [],
            "opportunities": _load_opportunities(conn) if "opportunities" in names else [],
            "sources": _load(conn, "sources", SOURCE_COLS) if "sources" in names else [],
            "log": _load(conn, "log", LOG_COLS) if "log" in names else [],
            "meta": _load(conn, "meta", META_COLS) if "meta" in names else [],
        }
    finally:
        conn.close()
    return data


def _load(conn, table: str, wanted: list[str]) -> list[dict]:
    columns = _columns(conn, table)
    rows = conn.execute(f"SELECT * FROM {table}").fetchall()
    return [_map_row(row, columns, wanted) for row in rows]


def _load_opportunities(conn) -> list[dict]:
    columns = _columns(conn, "opportunities")
    rows = conn.execute("SELECT * FROM opportunities").fetchall()
    return [_map_opportunity(row, columns) for row in rows]


def write_schema_sqlite(path: str | Path, data: dict, schema_path: str | Path | None = None) -> None:
    """Build a radar.db using the exact Study Radar schema, then load JSON rows."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    schema = Path(schema_path) if schema_path else Path(__file__).with_name("radar_schema.sql")
    conn = sqlite3.connect(target)
    try:
        conn.executescript(schema.read_text())
        for table in ("companies", "sources", "series", "studies", "people", "person_location", "opportunities", "contact_log", "meta", "log"):
            rows = data.get(table) or []
            if not rows:
                continue
            columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]
            placeholders = ", ".join("?" for _ in columns)
            sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
            payload = []
            for row in rows:
                payload.append([row.get(column) for column in columns])
            conn.executemany(sql, payload)
        conn.commit()
    finally:
        conn.close()


def write_radar_sqlite(path: str | Path, data: dict) -> None:
    """Build a radar-shaped SQLite file. Used by the seed and the tests."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    conn = sqlite3.connect(target)
    try:
        conn.executescript(SQLITE_SCHEMA)
        _insert_table(conn, "companies", COMPANY_COLS, data.get("companies") or [])
        _insert_table(conn, "series", SERIES_COLS, data.get("series") or [])
        _insert_table(conn, "studies", STUDY_COLS, data.get("studies") or [])
        _insert_table(conn, "people", PEOPLE_COLS, data.get("people") or [])
        if "person_location" in data:
            conn.executescript(
                """
                CREATE TABLE person_location (
                    person_id INTEGER PRIMARY KEY,
                    location_bucket TEXT NOT NULL,
                    country TEXT,
                    location_text TEXT,
                    source_url TEXT,
                    evidence TEXT,
                    checked_at TEXT NOT NULL
                );
                """
            )
            _insert_table(conn, "person_location", LOCATION_COLS, data.get("person_location") or [])
        _insert_opportunities(conn, data.get("opportunities") or [])
        _insert_contact_log(conn, data.get("contact_log") or [])
        conn.commit()
    finally:
        conn.close()


def _insert_table(conn, table: str, columns: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
    conn.executemany(sql, [[row.get(column) for column in columns] for row in rows])


def _insert_opportunities(conn, rows: list[dict]) -> None:
    columns = [
        "opp_id",
        "series_id",
        "person_id",
        "business",
        "window_start",
        "window_end",
        "status",
        "owner",
        "contacted_date",
        "outcome",
        "notes",
        "email_subject",
        "email_body",
        "linkedin_note",
    ]
    if not rows:
        return
    placeholders = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO opportunities ({', '.join(columns)}) VALUES ({placeholders})"
    payload = []
    for row in rows:
        status = row.get("status", row.get("radar_status"))
        payload.append(
            [
                row.get("opp_id"),
                row.get("series_id"),
                row.get("person_id"),
                row.get("business"),
                row.get("window_start"),
                row.get("window_end"),
                status,
                row.get("owner"),
                row.get("contacted_date"),
                row.get("outcome"),
                row.get("notes"),
                row.get("email_subject"),
                row.get("email_body"),
                row.get("linkedin_note"),
            ]
        )
    conn.executemany(sql, payload)


def _insert_contact_log(conn, rows: list[dict]) -> None:
    if not rows:
        return
    conn.executemany(
        "INSERT INTO contact_log (contact_id, name, company, date, business, source) VALUES (?, ?, ?, ?, ?, ?)",
        [
            [
                row.get("contact_id"),
                row.get("name"),
                row.get("company"),
                row.get("date"),
                row.get("business"),
                row.get("source"),
            ]
            for row in rows
        ],
    )
