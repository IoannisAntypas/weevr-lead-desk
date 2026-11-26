"""Read human-owned rows back out, keyed by Study Radar ids.

Study Radar calls this before a run so it can see pipeline status, the contact
log, drops, and the outreach stage without writing those columns itself.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lead_desk.urls import redact, sync_database_url
from sync.transport import make_transport

STATEMENTS = [
    (
        """
        SELECT contact_id, person_id, series_id, company_id, name, company,
               contact_date::text AS contact_date, business, source, note, logged_by,
               created_at::text AS created_at
        FROM contact_log
        ORDER BY contact_date, contact_id
        """,
        [],
    ),
    (
        """
        SELECT series_id, business, stage, owner, notes,
               contacted_date::text AS contacted_date,
               replied_date::text AS replied_date,
               meeting_date::text AS meeting_date,
               outcome, updated_by, updated_at::text AS updated_at
        FROM pipeline
        ORDER BY series_id, business
        """,
        [],
    ),
    (
        """
        SELECT drop_id, entity_type, entity_id, reason, note, dropped_by,
               dropped_at::text AS dropped_at, active, restored_by,
               restored_at::text AS restored_at
        FROM drops
        ORDER BY dropped_at, drop_id
        """,
        [],
    ),
    (
        """
        SELECT company_id, name_key, person_name, chosen_contact_id, fallback_contact_id,
               contact_stage, next_action, next_action_at::text AS next_action_at,
               snooze_until::text AS snooze_until, li_sent_at::text AS li_sent_at,
               last_touch_at::text AS last_touch_at, linkedin_draft_edit,
               updated_by, updated_at::text AS updated_at
        FROM outreach
        ORDER BY company_id, name_key
        """,
        [],
    ),
    (
        """
        SELECT v.company_id, v.name_key, v.series_id, v.opp_id, o.business,
               v.variant_assigned, v.variant_choice, v.variant_sent, v.reply_outcome,
               v.reply_at::text AS reply_at,
               v.link_sent_at::text AS link_sent_at,
               ou.li_sent_at::text AS sent_at
        FROM outreach_variant v
        LEFT JOIN opportunities o ON o.opp_id = v.opp_id
        LEFT JOIN outreach ou ON ou.company_id = v.company_id AND ou.name_key = v.name_key
        ORDER BY v.company_id, v.name_key, v.series_id
        """,
        [],
    ),
]

COLUMNS = {
    "contact_log": [
        "contact_id",
        "person_id",
        "series_id",
        "company_id",
        "name",
        "company",
        "contact_date",
        "business",
        "source",
        "note",
        "logged_by",
        "created_at",
    ],
    "pipeline": [
        "series_id",
        "business",
        "stage",
        "owner",
        "notes",
        "contacted_date",
        "replied_date",
        "meeting_date",
        "outcome",
        "updated_by",
        "updated_at",
    ],
    "drops": [
        "drop_id",
        "entity_type",
        "entity_id",
        "reason",
        "note",
        "dropped_by",
        "dropped_at",
        "active",
        "restored_by",
        "restored_at",
    ],
    "outreach": [
        "company_id",
        "name_key",
        "person_name",
        "chosen_contact_id",
        "fallback_contact_id",
        "contact_stage",
        "next_action",
        "next_action_at",
        "snooze_until",
        "li_sent_at",
        "last_touch_at",
        "linkedin_draft_edit",
        "updated_by",
        "updated_at",
    ],
    "outreach_variant": [
        "company_id",
        "name_key",
        "series_id",
        "opp_id",
        "variant_assigned",
        "variant_choice",
        "variant_sent",
        "reply_outcome",
        "reply_at",
        "link_sent_at",
        "business",
        "sent_at",
    ],
}


def collect_readback(transport) -> dict:
    results = transport.run_transaction(STATEMENTS, read_only=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "contact_log": results[0].rows,
        "pipeline": results[1].rows,
        "drops": results[2].rows,
        "outreach": results[3].rows,
        "outreach_variant": results[4].rows,
    }
    return payload


def readback(database_url: str, *, transport: str = "psycopg", http_post=None, **kwargs) -> dict:
    client = make_transport(transport, database_url, http_post=http_post, **kwargs)
    return collect_readback(client)


def write_readback(payload: dict, path: str | Path, fmt: str) -> None:
    target = Path(path)
    if fmt == "json":
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2, default=str) + "\n")
        return
    if fmt != "csv":
        raise ValueError("format must be json or csv")
    import pandas as pd

    target.mkdir(parents=True, exist_ok=True)
    for key, columns in COLUMNS.items():
        frame = pd.DataFrame(payload.get(key) or [], columns=columns)
        frame = frame.reindex(columns=columns)
        frame.to_csv(target / f"{key}.csv", index=False)


def _cli_wait(attempt: int, delay: float, exc: BaseException) -> None:
    sys.stderr.write(f"Waking the database… retrying in {delay:.0f}s (attempt {attempt}).\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export pipeline, contact log, and drops for Study Radar.")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--transport", choices=["psycopg", "neon-http"], default="psycopg")
    parser.add_argument("--format", choices=["json", "csv"], default="json")
    parser.add_argument("-o", "--output", default=None, help="File for JSON, or a directory for CSV")
    args = parser.parse_args(argv)
    url = args.database_url or sync_database_url(args.transport)
    if not url:
        sys.stderr.write("Set DATABASE_URL, or pass --database-url.\n")
        return 1
    try:
        payload = readback(url, transport=args.transport, on_wait=_cli_wait)
    except Exception as exc:
        sys.stderr.write(redact(url, f"{exc}\n"))
        return 1
    if args.output:
        write_readback(payload, args.output, args.format)
        sys.stdout.write(f"Wrote {args.output}\n")
    else:
        json.dump(payload, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
