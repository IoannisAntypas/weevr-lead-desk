"""Active auto-lapsed series for Archive. Read only. Nobody is started."""

from __future__ import annotations

from datetime import date

from lead_desk.location import location_label, stamp_locations
from lead_desk.logic import format_date, normalize_group, parse_date

LAPSE_REASON = "Lapsed (auto)"


def lapsed_series(desk: dict, today: date, query: str = "") -> list[dict]:
    """Series with an active Lapsed (auto) drop. Search matches firm or series name."""
    stamp_locations(desk)
    companies = {row["company_id"]: row for row in desk.get("companies") or []}
    series_by_id = {row["series_id"]: row for row in desk.get("series") or []}
    last_edition: dict = {}
    findings: dict = {}
    for study in desk.get("studies") or []:
        series_id = study.get("series_id")
        when = parse_date(study.get("p_date"))
        if when is not None and (series_id not in last_edition or when > last_edition[series_id]):
            last_edition[series_id] = when
            findings[series_id] = study.get("key_finding") or ""
    people_by_series: dict = {}
    for person in desk.get("people") or []:
        people_by_series.setdefault(person.get("series_id"), []).append(person)
    needle = (query or "").strip().casefold()
    rows = []
    for drop in desk.get("drops") or []:
        if not drop.get("active"):
            continue
        if (drop.get("entity_type") or "") != "series":
            continue
        if drop.get("reason") != LAPSE_REASON:
            continue
        series = series_by_id.get(drop.get("entity_id")) or {}
        company = companies.get(series.get("company_id"), {})
        firm = company.get("name") or ""
        name = series.get("name") or str(drop.get("entity_id"))
        if needle and needle not in firm.casefold() and needle not in name.casefold():
            continue
        next_on = parse_date(series.get("next_p"))
        overdue = (today - next_on).days if next_on is not None else None
        series_id = series.get("series_id") if series else drop.get("entity_id")
        people = []
        for person in people_by_series.get(series_id, []):
            people.append(
                {
                    "name": person.get("name") or "",
                    "title": person.get("title") or "",
                    "role": normalize_group(person.get("contact_group")) or "Unclassified",
                    "person_id": person.get("person_id"),
                    "series_id": series_id,
                    "company_id": series.get("company_id"),
                    "company": firm,
                    "study": findings.get(series_id) or "",
                    "linkedin_url": person.get("linkedin_url") or "",
                    "location": person.get("location"),
                    "location_bucket": (person.get("location") or {}).get("location_bucket"),
                    "location_label": location_label(person.get("location")),
                }
            )
        people.sort(key=lambda item: (item["name"].casefold(), item.get("person_id") or 0))
        rows.append(
            {
                "drop_id": drop.get("drop_id"),
                "series_id": series_id,
                "firm": firm,
                "series": name,
                "last_edition": last_edition.get(series_id),
                "last_edition_text": format_date(last_edition.get(series_id)) or "not recorded",
                "next_on": next_on,
                "next_text": format_date(next_on) or "not recorded",
                "days_overdue": overdue,
                "people": people,
            }
        )
    rows.sort(
        key=lambda item: (
            -(item["days_overdue"] if item["days_overdue"] is not None else -1),
            item["firm"].casefold(),
            item["series"].casefold(),
        )
    )
    return rows
