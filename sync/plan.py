"""Build the upsert as one list of SQL statements.

The statements do not read intermediate results, so the same list runs on
psycopg and as one Neon HTTP batch. Human-owned tables are not mentioned.
"""

from __future__ import annotations

from datetime import date

CHUNK = 200

TABLES = [
    {
        "key": "companies",
        "table": "companies",
        "staging": "staging_companies",
        "pk": "company_id",
        "cols": [
            ("company_id", "bigint"),
            ("name", "text"),
            ("tier", "text"),
            ("segment", "text"),
            ("hq_country", "text"),
            ("census_date", "date"),
        ],
        "known": [],
    },
    {
        "key": "series",
        "table": "series",
        "staging": "staging_series",
        "pk": "series_id",
        "cols": [
            ("series_id", "bigint"),
            ("company_id", "bigint"),
            ("name", "text"),
            ("practice", "text"),
            ("region", "text"),
            ("type", "text"),
            ("cycle_months", "integer"),
            ("last_p", "date"),
            ("last_p_precision", "text"),
            ("next_p", "date"),
            ("next_p_precision", "text"),
            ("confidence", "text"),
            ("status", "text"),
            ("landing_url", "text"),
            ("repeatable", "text"),
            ("tier", "text"),
            ("new_in_2026", "text"),
        ],
        "known": [],
    },
    {
        "key": "studies",
        "table": "studies",
        "staging": "staging_studies",
        "pk": "study_id",
        "cols": [
            ("study_id", "bigint"),
            ("series_id", "bigint"),
            ("title", "text"),
            ("p_date", "date"),
            ("date_precision", "text"),
            ("sample_size", "text"),
            ("sample_n", "integer"),
            ("sample_qualifier", "text"),
            ("sample_unit", "text"),
            ("sample_note", "text"),
            ("respondent_type", "text"),
            ("markets", "text"),
            ("fieldwork_dates", "text"),
            ("partner", "text"),
            ("key_finding", "text"),
            ("cuts_shown", "text"),
            ("cuts_missing", "text"),
            ("questionnaire", "text"),
            ("url", "text"),
            ("gated", "text"),
        ],
        "known": [],
    },
    {
        "key": "people",
        "table": "people",
        "staging": "staging_people",
        "pk": "person_id",
        "cols": [
            ("person_id", "bigint"),
            ("company_id", "bigint"),
            ("series_id", "bigint"),
            ("name", "text"),
            ("title", "text"),
            ("role_in_study", "text"),
            ("budget_holder", "text"),
            ("contact_group", "text"),
            ("source_url", "text"),
            ("linkedin_url", "text"),
            ("last_checked", "date"),
            ("status", "text"),
        ],
        "known": [],
    },
    {
        "key": "person_location",
        "table": "person_location",
        "staging": "staging_person_location",
        "pk": "person_id",
        "cols": [
            ("person_id", "bigint"),
            ("location_bucket", "text"),
            ("country", "text"),
            ("location_text", "text"),
            ("source_url", "text"),
            ("evidence", "text"),
            ("checked_at", "timestamptz"),
        ],
        "known": [],
    },
    {
        "key": "opportunities",
        "table": "opportunities",
        "staging": "staging_opportunities",
        "pk": "opp_id",
        "cols": [
            ("opp_id", "bigint"),
            ("series_id", "bigint"),
            ("person_id", "bigint"),
            ("business", "text"),
            ("window_start", "date"),
            ("window_end", "date"),
            ("radar_status", "text"),
            ("email_subject", "text"),
            ("email_body", "text"),
            ("linkedin_note", "text"),
            ("dm_a", "text"),
            ("dm_b", "text"),
            ("draft_notes", "text"),
        ],
        "known": ["radar_status", "dm_a", "dm_b", "draft_notes"],
    },
    {
        "key": "sources",
        "table": "sources",
        "staging": "staging_sources",
        "pk": "source_id",
        "cols": [
            ("source_id", "bigint"),
            ("company_id", "bigint"),
            ("url", "text"),
            ("type", "text"),
            ("practice", "text"),
            ("region", "text"),
            ("works", "text"),
            ("last_read", "date"),
        ],
        "known": [],
    },
    {
        "key": "log",
        "table": "log",
        "staging": "staging_log",
        "pk": "log_id",
        "cols": [
            ("log_id", "bigint"),
            ("date", "text"),
            ("company", "text"),
            ("url", "text"),
            ("message", "text"),
        ],
        "known": [],
    },
    {
        "key": "meta",
        "table": "meta",
        "staging": "staging_meta",
        "pk": "key",
        "cols": [
            ("key", "text"),
            ("value", "text"),
        ],
        "known": [],
    },
]


def ident(name: str) -> str:
    if name in {"key", "date"}:
        return f'"{name}"'
    return name

RUN = "(SELECT run_id FROM _run)"
HUMAN_TABLES = ("pipeline", "contact_log", "drops", "audit_log", "outreach", "outreach_variant")


def _value(row: dict, name: str):
    value = row.get(name)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _staging_cols(spec: dict) -> list[tuple[str, str]]:
    cols = list(spec["cols"])
    for name in spec["known"]:
        cols.append((f"{name}_known", "boolean"))
    return cols


def _insert_chunk(staging: str, cols: list[tuple[str, str]], rows: list[dict]) -> tuple[str, list]:
    params: list = []
    groups: list[str] = []
    index = 1
    for row in rows:
        placeholders = []
        for name, pg_type in cols:
            placeholders.append(f"${index}::{pg_type}")
            params.append(_value(row, name))
            index += 1
        groups.append("(" + ", ".join(placeholders) + ")")
    names = ", ".join(ident(name) for name, _ in cols)
    sql = f"INSERT INTO {staging} ({names}) VALUES " + ", ".join(groups)
    return sql, params


def _merge_sql(spec: dict) -> tuple[str, str]:
    table = spec["table"]
    staging = spec["staging"]
    pk = ident(spec["pk"])
    data_cols = [ident(name) for name, _ in spec["cols"] if name != spec["pk"]]
    known = set(spec["known"])
    insert_exprs = []
    set_exprs = []
    diff_exprs = []
    for name in data_cols:
        raw = name.strip('"')
        if raw in known:
            insert_exprs.append(f"CASE WHEN s.{name}_known THEN s.{name} ELSE NULL END")
            set_exprs.append(f"{name} = CASE WHEN s.{name}_known THEN s.{name} ELSE e.{name} END")
            diff_exprs.append(f"(s.{name}_known AND e.{name} IS DISTINCT FROM s.{name})")
        else:
            insert_exprs.append(f"s.{name}")
            set_exprs.append(f"{name} = s.{name}")
            diff_exprs.append(f"e.{name} IS DISTINCT FROM s.{name}")
    insert_cols = ", ".join(data_cols + ["first_seen_run_id", "last_seen_run_id"])
    insert_select = ", ".join(insert_exprs + [RUN, RUN])
    insert_sql = f"""
        INSERT INTO {table} ({pk}, {insert_cols})
        SELECT s.{pk}, {insert_select}
        FROM {staging} s
        WHERE NOT EXISTS (SELECT 1 FROM {table} e WHERE e.{pk} = s.{pk})
    """
    update_sql = f"""
        UPDATE {table} e SET
            {", ".join(set_exprs)},
            last_seen_run_id = {RUN},
            updated_at = now()
        FROM {staging} s
        WHERE e.{pk} = s.{pk}
          AND ({" OR ".join(diff_exprs)})
    """
    return insert_sql, update_sql


def _count_exprs(spec: dict) -> tuple[str, str, str]:
    table = spec["table"]
    staging = spec["staging"]
    pk = ident(spec["pk"])
    new = (
        f"(SELECT count(*) FROM {table} e JOIN {staging} s ON e.{pk} = s.{pk} "
        f"WHERE e.first_seen_run_id = {RUN})"
    )
    updated = (
        f"(SELECT count(*) FROM {table} e JOIN {staging} s ON e.{pk} = s.{pk} "
        f"WHERE e.last_seen_run_id = {RUN} AND e.first_seen_run_id IS DISTINCT FROM {RUN})"
    )
    unchanged = (
        f"(SELECT count(*) FROM {staging} s JOIN {table} e ON e.{pk} = s.{pk} "
        f"WHERE e.last_seen_run_id IS DISTINCT FROM {RUN})"
    )
    return new, updated, unchanged


def build_statements(data: dict, source: str) -> list[tuple[str, list]]:
    statements: list[tuple[str, list]] = [
        ("CREATE TEMP TABLE _run (run_id BIGINT) ON COMMIT DROP", []),
        (
            """
            WITH inserted AS (
                INSERT INTO sync_runs (source) VALUES ($1::text) RETURNING run_id
            )
            INSERT INTO _run (run_id)
            SELECT run_id FROM inserted
            """,
            [source],
        ),
    ]
    for spec in TABLES:
        cols = _staging_cols(spec)
        definitions = ", ".join(f"{ident(name)} {pg_type}" for name, pg_type in cols)
        statements.append(
            (f"CREATE TEMP TABLE {spec['staging']} ({definitions}) ON COMMIT DROP", [])
        )
        rows = list(data.get(spec["key"]) or [])
        for start in range(0, len(rows), CHUNK):
            statements.append(_insert_chunk(spec["staging"], cols, rows[start : start + CHUNK]))
    for spec in TABLES:
        insert_sql, update_sql = _merge_sql(spec)
        statements.append((insert_sql, []))
        statements.append((update_sql, []))

    pieces = []
    detail_args = []
    new_terms = []
    updated_terms = []
    unchanged_terms = []
    for spec in TABLES:
        new, updated, unchanged = _count_exprs(spec)
        new_terms.append(new)
        updated_terms.append(updated)
        unchanged_terms.append(unchanged)
        detail_args.append(f"'{spec['key']}'")
        detail_args.append(
            "jsonb_build_object('new', {new}, 'updated', {updated}, 'unchanged', {unchanged})".format(
                new=new, updated=updated, unchanged=unchanged
            )
        )
        pieces.append(spec["key"])
    finish = f"""
        UPDATE sync_runs SET
            finished_at = now(),
            new_count = ({" + ".join(new_terms)}),
            updated_count = ({" + ".join(updated_terms)}),
            unchanged_count = ({" + ".join(unchanged_terms)}),
            detail = jsonb_build_object({", ".join(detail_args)})
        WHERE run_id = {RUN}
        RETURNING run_id, new_count, updated_count, unchanged_count, detail::text AS detail
    """
    statements.append((finish, []))
    _reject_human_sql(statements)
    return statements


def _reject_human_sql(statements: list[tuple[str, list]]) -> None:
    """Guard the builder. Sync must not write human-owned tables."""
    for sql, _params in statements:
        lowered = sql.lower()
        for name in HUMAN_TABLES:
            if name in lowered:
                raise RuntimeError(f"Upsert SQL mentioned human-owned table {name}")
