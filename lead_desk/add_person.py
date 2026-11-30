"""Start one person on the existing sequence. Only a button click calls this."""

from __future__ import annotations

from datetime import date

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.g2_store import save_g2_desk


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
    desk.start(prospect, on=on, by=by or "Lead Desk")
    save_g2_desk(conn, desk)
    return prospect
