"""Start one person on the existing sequence. Only a button click calls this."""

from __future__ import annotations

from datetime import date

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g2_store import save_g2_desk
from lead_desk.people_list import person_key_text
from lead_desk.prepared import attach_prepared_drafts, load_prepared


def add_person_to_contact_now(conn, desk: Desk, row: dict, on: date, by: str) -> Prospect:
    """desk.start() then save. started_on is the London day the caller passes."""
    prospect = Prospect(
        name=row.get("name") or "",
        batch="",
        status="",
        person_id=row.get("person_id"),
        series_id=row.get("series_id"),
        company_id=row.get("company_id"),
        company=row.get("company") or "",
        study=row.get("study") or "",
        linkedin_url=row.get("linkedin_url") or "",
        business="Weevr",
    )
    actor = by or "Lead Desk"
    desk.start(prospect, on=on, by=actor)
    key = row.get("person_key") or person_key_text(prospect.name, prospect.company_id)
    prepared = load_prepared(conn, [key]).get(key, [])
    attach_prepared_drafts(desk, prospect, prepared, actor)
    save_g2_desk(conn, desk)
    return prospect
