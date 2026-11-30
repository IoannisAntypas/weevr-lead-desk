"""Join radar rows and human rows into the shapes the pages render."""

from __future__ import annotations

from datetime import date

from lead_desk.location import lead_buckets, location_label, matches_any_bucket, person_location, stamp_locations
from lead_desk.logic import (
    BUSINESSES,
    group_label,
    is_author,
    locks_from_contacts,
    london_today,
    normalize_group,
    on_today_list,
    person_key,
    person_name_key,
    pick_contact,
    region_match,
    status_label,
    tier_label,
    urgency,
)
from lead_desk.people_list import contact_people
from lead_desk.queries import latest_run_id


def _pipeline_view(row: dict | None) -> dict:
    if row is None:
        return {
            "stage": "New",
            "owner": None,
            "notes": None,
            "contacted_date": None,
            "replied_date": None,
            "meeting_date": None,
            "outcome": None,
        }
    return {
        "stage": row.get("stage") or "New",
        "owner": row.get("owner"),
        "notes": row.get("notes"),
        "contacted_date": row.get("contacted_date"),
        "replied_date": row.get("replied_date"),
        "meeting_date": row.get("meeting_date"),
        "outcome": row.get("outcome"),
    }


def build_model(desk: dict, today: date | None = None) -> dict:
    today = today or date.today()
    locations = stamp_locations(desk)
    companies = {row["company_id"]: row for row in desk["companies"]}
    locks = locks_from_contacts(desk["contact_log"], today)
    stage_by_key = {}
    for row in desk.get("outreach") or []:
        key = (row.get("company_id"), row.get("name_key") or person_name_key(row.get("person_name")))
        stage_by_key[key] = int(row.get("contact_stage") or 0)

    def _stage(person: dict | None):
        if not person:
            return None
        return stage_by_key.get((person.get("company_id"), person_name_key(person.get("name"))), 0)
    dropped = {(row["entity_type"], row["entity_id"]) for row in desk["drops"] if row["active"]}
    run_id = latest_run_id(desk["runs"])
    studies: dict[int, list] = {}
    for study in desk["studies"]:
        studies.setdefault(study["series_id"], []).append(study)
    people: dict[int, list] = {}
    for person in desk["people"]:
        people.setdefault(person["series_id"], []).append(person)
    pipeline = {(row["series_id"], row["business"]): row for row in desk["pipeline"]}
    opportunities = {(row["series_id"], row["business"]): row for row in desk["opportunities"]}
    series_names = {row["series_id"]: row["name"] for row in desk["series"]}

    leads = []
    for series in desk["series"]:
        sid = series["series_id"]
        company = companies.get(series["company_id"], {})
        edition_rows = sorted(
            studies.get(sid, []),
            key=lambda item: ((item.get("p_date") or date.min), item["study_id"]),
        )
        live_editions = [item for item in edition_rows if ("study", item["study_id"]) not in dropped]
        latest = (live_editions or edition_rows or [None])[-1]
        series_people = people.get(sid, [])
        archived = ("series", sid) in dropped
        contacts = {business: pick_contact(series_people, business, locks) for business in BUSINESSES}
        lead = {
            "series_id": sid,
            "company_id": series["company_id"],
            "company": company.get("name") or "",
            "name": series["name"],
            "practice": series.get("practice") or "",
            "region": series.get("region") or "",
            "tier": series.get("tier"),
            "tier_label": tier_label(series.get("tier")),
            "status": series.get("status") or "active",
            "status_label": status_label(series.get("status")),
            "repeatable": series.get("repeatable") or "",
            "new_in_2026": (series.get("new_in_2026") or "").lower() == "yes",
            "new_this_run": run_id is not None and series.get("first_seen_run_id") == run_id,
            "type": series.get("type") or "",
            "cycle_months": series.get("cycle_months"),
            "last_p": series.get("last_p"),
            "last_p_precision": series.get("last_p_precision"),
            "next_p": series.get("next_p"),
            "next_p_precision": series.get("next_p_precision"),
            "confidence": series.get("confidence") or "",
            "landing_url": series.get("landing_url") or "",
            "people": series_people,
            "studies": edition_rows,
            "study": latest,
            "archived": archived,
            "urgency": urgency(series.get("next_p"), today),
            "contacts": contacts,
            "contact_stages": {business: _stage(contacts[business]) for business in BUSINESSES},
            "pipeline": {business: _pipeline_view(pipeline.get((sid, business))) for business in BUSINESSES},
            "opportunities": {business: opportunities.get((sid, business)) for business in BUSINESSES},
        }
        leads.append(lead)

    grouped: dict[tuple, list] = {}
    for person in desk["people"]:
        grouped.setdefault(person_key(person["name"], person["company_id"]), []).append(person)
    people_rows = []
    for key, members in grouped.items():
        members = sorted(members, key=lambda item: item["person_id"])
        current = next((item for item in members if (item.get("status") or "").lower() == "current" and item.get("title")), None)
        titled = current or next((item for item in members if item.get("title")), members[0])
        series_ids = []
        for item in members:
            if item["series_id"] not in series_ids:
                series_ids.append(item["series_id"])
        groups = []
        for item in members:
            label = group_label(item.get("contact_group"))
            if label not in groups:
                groups.append(label)
        location = person_location(titled, members)
        people_rows.append(
            {
                "key": key,
                "name": titled["name"],
                "company_id": titled["company_id"],
                "company": titled.get("company_name") or companies.get(titled["company_id"], {}).get("name") or "",
                "title": titled.get("title") or "",
                "groups": groups,
                "group": groups[0] if groups else "Unclassified",
                "series_ids": series_ids,
                "series": [
                    series_names.get(sid, str(sid)) + (" (archived)" if ("series", sid) in dropped else "")
                    for sid in series_ids
                ],
                "count": len(series_ids),
                "flag": len(series_ids) >= 3,
                "author_on": sum(1 for item in members if is_author(item)),
                "lock_until": locks.get(key),
                "status_label": "Moved" if any((item.get("status") or "").strip().casefold() == "moved" for item in members) else "",
                "contact_stage": stage_by_key.get((titled["company_id"], person_name_key(titled["name"])), 0),
                "linkedin_url": next((item.get("linkedin_url") for item in members if item.get("linkedin_url")), ""),
                "person_ids": [item["person_id"] for item in members],
                "location": location,
                "location_bucket": (location or {}).get("location_bucket"),
                "location_label": location_label(location),
            }
        )
    people_rows.sort(key=lambda item: (-item["count"], item["name"]))
    return {
        "today": today,
        "leads": leads,
        "people": people_rows,
        "locks": locks,
        "runs": desk["runs"],
        "drops": desk["drops"],
        "outreach": list(desk.get("outreach") or []),
        "variants": list(desk.get("variants") or []),
        "companies": list(companies.values()),
        "contact_people": contact_people(desk, london_today()),
        "locations": locations,
    }


def live_leads(model: dict) -> list[dict]:
    return [lead for lead in model["leads"] if not lead["archived"]]


def filter_leads(
    leads: list[dict],
    *,
    firm: str = "All",
    tier: str = "All",
    practice: str = "All",
    region: str = "All",
    status: str = "All",
    business: str = "Weevr",
    query: str = "",
    location="All",
) -> list[dict]:
    needle = query.strip().lower()
    chosen = []
    for lead in leads:
        if firm != "All" and lead["company"] != firm:
            continue
        if tier != "All" and lead["tier_label"] != tier:
            continue
        if practice != "All" and lead["practice"] != practice:
            continue
        if not region_match(lead["region"], region):
            continue
        if status != "All" and lead["status_label"] != status:
            continue
        if not matches_any_bucket(lead_buckets(lead), location):
            continue
        if needle:
            contact = lead["contacts"].get(business)
            hay = " ".join(
                [
                    lead["company"],
                    lead["name"],
                    lead["practice"],
                    (lead["study"] or {}).get("key_finding") or "",
                    contact["name"] if contact else "",
                    " ".join(person["name"] for person in lead["people"]),
                    " ".join(location_label(person.get("location")) for person in lead["people"]),
                ]
            ).lower()
            if needle not in hay:
                continue
        chosen.append(lead)
    chosen.sort(key=lambda lead: (lead["urgency"]["days"] is None, lead["urgency"]["days"] if lead["urgency"]["days"] is not None else 10**9))
    return chosen


TYPE_LABELS = {
    "annual": "Every year",
    "twice a year": "Twice a year",
    "single": "One-off so far",
    "irregular": "Irregular",
    "always-on": "Always on",
}


def how_often(lead: dict) -> str:
    kind = TYPE_LABELS.get(lead.get("type") or "", lead.get("type") or "")
    cycle = lead.get("cycle_months")
    if kind and cycle:
        return f"{kind} · every {cycle} months"
    return kind or (f"every {cycle} months" if cycle else "")


def group_sort_key(group: str) -> tuple:
    order = ["A", "B", "C", "D", "Context", ""]
    normalized = normalize_group(group)
    try:
        return (order.index(normalized), normalized)
    except ValueError:
        return (len(order), normalized)
