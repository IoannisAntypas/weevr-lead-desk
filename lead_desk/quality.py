"""Read-only data-quality checks. No database writes.

A series is ready to contact when its latest edition has a finding, a sample
size, a respondent type, and cuts missing, and the series has a next edition.
The literal text "not published" counts as answered, and is reported apart
from a real value. Blank or null is missing.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from lead_desk.logic import normalize_group, parse_date

NOT_PUBLISHED = "not published"

FIELDS = (
    "key_finding",
    "sample",
    "respondent_type",
    "cuts_missing",
    "next_p",
)

FIELD_LABELS = {
    "key_finding": "Finding",
    "sample": "Sample",
    "respondent_type": "Respondent type",
    "cuts_missing": "Cuts missing",
    "next_p": "Next edition",
}

MARK_TEXT = {
    "filled": "Yes",
    "missing": "No",
    "not_published": "n/p",
}


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def classify_text(value) -> str:
    """filled, not_published, or missing."""
    if isinstance(value, date):
        return "filled"
    if _blank(value):
        return "missing"
    if str(value).strip().casefold() == NOT_PUBLISHED:
        return "not_published"
    return "filled"


def classify_sample(study: dict | None) -> str:
    """sample_n, or a sample_size or sample_unit that explains who was measured.

    "not published" is answered, and is kept apart from a real value. A blank
    sample count with a unit such as "companies" still counts as answered.
    """
    if not study:
        return "missing"
    number = study.get("sample_n")
    if isinstance(number, str):
        if number.strip().casefold() == NOT_PUBLISHED:
            number = None
        elif not number.strip():
            number = None
    if number is not None:
        return "filled"
    labels = [classify_text(study.get("sample_size")), classify_text(study.get("sample_unit"))]
    if "filled" in labels:
        return "filled"
    if "not_published" in labels:
        return "not_published"
    return "missing"


def latest_edition(studies: list[dict] | None) -> dict | None:
    """The study with the greatest publication date. Ties use the higher id."""
    rows = list(studies or [])
    if not rows:
        return None
    rows.sort(key=lambda study: (parse_date(study.get("p_date")) or date.min, study.get("study_id") or 0))
    return rows[-1]


def _marks(lead: dict, edition: dict | None) -> dict[str, str]:
    return {
        "key_finding": classify_text(edition.get("key_finding")) if edition else "missing",
        "sample": classify_sample(edition),
        "respondent_type": classify_text(edition.get("respondent_type")) if edition else "missing",
        "cuts_missing": classify_text(edition.get("cuts_missing")) if edition else "missing",
        "next_p": classify_text(lead.get("next_p")),
    }


def assess_series(lead: dict) -> dict:
    edition = latest_edition(lead.get("studies") or [])
    marks = _marks(lead, edition)
    return {
        "series_id": lead.get("series_id"),
        "company": lead.get("company") or "",
        "series": lead.get("name") or "",
        "status": (lead.get("status") or "active").strip().lower() or "active",
        "edition_title": (edition or {}).get("title") or "",
        "edition_date": parse_date((edition or {}).get("p_date")) if edition else None,
        "marks": marks,
        "ready": all(mark != "missing" for mark in marks.values()),
    }


def is_active_series(lead: dict) -> bool:
    """Contactable series: not archived, and not below threshold or otherwise inactive."""
    if lead.get("archived"):
        return False
    return (lead.get("status") or "active").strip().casefold() == "active"


def has_working_linkedin_contact(people: list[dict] | None) -> bool:
    """An A or B person with both a title and a LinkedIn URL."""
    for person in people or []:
        if normalize_group(person.get("contact_group")) not in {"A", "B"}:
            continue
        if (person.get("status") or "").strip().casefold() == "moved":
            continue
        title = (person.get("title") or "").strip()
        link = (person.get("linkedin_url") or "").strip()
        if title and link:
            return True
    return False


def _guess_key(person: dict, company: str) -> tuple:
    person_id = person.get("person_id")
    if person_id is not None:
        return (company, "id", person_id)
    return (company, "name", (person.get("name") or "").strip().casefold())


def people_checks(leads: list[dict]) -> dict:
    missing = []
    guesses: dict[str, set] = {}
    for lead in leads:
        company = lead.get("company") or ""
        if is_active_series(lead) and not has_working_linkedin_contact(lead.get("people")):
            missing.append(
                {
                    "company": company,
                    "series": lead.get("name") or "",
                    "series_id": lead.get("series_id"),
                }
            )
        if lead.get("archived"):
            continue
        for person in lead.get("people") or []:
            if (person.get("status") or "").strip().casefold() != "guess":
                continue
            guesses.setdefault(company, set()).add(_guess_key(person, company))
    guess_rows = [
        {"company": company, "guess_contacts": len(keys)}
        for company, keys in sorted(guesses.items())
    ]
    missing.sort(key=lambda row: (row["company"], row["series"]))
    return {"missing_contacts": missing, "guess_by_company": guess_rows}


def company_summary(series_rows: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for row in series_rows:
        grouped.setdefault(row["company"], []).append(row)
    summary = []
    for company in sorted(grouped):
        rows = grouped[company]
        total = len(rows)
        ready = sum(1 for row in rows if row["ready"])
        fields = {}
        for key in FIELDS:
            answered = sum(1 for row in rows if row["marks"][key] != "missing")
            not_published = sum(1 for row in rows if row["marks"][key] == "not_published")
            fields[key] = {
                "answered": answered,
                "not_published": not_published,
                "fill_pct": round(100 * answered / total) if total else 0,
            }
        summary.append(
            {
                "company": company,
                "series_count": total,
                "ready_count": ready,
                "ready_pct": round(100 * ready / total) if total else 0,
                "fields": fields,
            }
        )
    return summary


def filter_series(rows: list[dict], *, company: str = "All", only_not_ready: bool = False) -> list[dict]:
    chosen = []
    for row in rows:
        if company != "All" and row["company"] != company:
            continue
        if only_not_ready and row["ready"]:
            continue
        chosen.append(row)
    return chosen


def assess_desk(leads: list[dict]) -> dict:
    """Quality report for every series that is still on the desk."""
    series_rows = [assess_series(lead) for lead in leads if not lead.get("archived")]
    series_rows.sort(key=lambda row: (row["company"], row["series"]))
    return {
        "companies": company_summary(series_rows),
        "series": series_rows,
        "people": people_checks(leads),
    }


def drilldown_csv(rows: list[dict]) -> str:
    """CSV of the per-series drill-down. Yes, No, and n/p stay distinct."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Company",
            "Series",
            "Edition",
            "Edition date",
            "Finding",
            "Sample",
            "Respondent type",
            "Cuts missing",
            "Next edition",
            "Ready",
        ]
    )
    for row in rows:
        marks = row["marks"]
        writer.writerow(
            [
                row["company"],
                row["series"],
                row["edition_title"],
                row["edition_date"].isoformat() if row["edition_date"] else "",
                MARK_TEXT[marks["key_finding"]],
                MARK_TEXT[marks["sample"]],
                MARK_TEXT[marks["respondent_type"]],
                MARK_TEXT[marks["cuts_missing"]],
                MARK_TEXT[marks["next_p"]],
                "Yes" if row["ready"] else "No",
            ]
        )
    return buffer.getvalue()
