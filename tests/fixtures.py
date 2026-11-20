"""Small radar files shared by the sync tests."""

from __future__ import annotations

from pathlib import Path

from sync.sqlite_io import write_radar_sqlite

USER = {"email": "yiannis@weevr.example", "name": "Yiannis Antypas", "role": "admin"}


def base_radar() -> dict:
    return {
        "companies": [
            {
                "company_id": 1,
                "name": "Northline Partners",
                "tier": "large firm",
                "segment": None,
                "hq_country": "US",
                "census_date": "2026-11-14",
            }
        ],
        "series": [
            {
                "series_id": 1,
                "company_id": 1,
                "name": "Consumer Confidence Tracker",
                "practice": "Consumer",
                "region": "US",
                "type": "annual",
                "cycle_months": 12,
                "last_p": "2026-10-15",
                "last_p_precision": "day",
                "next_p": "2026-12-01",
                "next_p_precision": "day",
                "confidence": "High",
                "status": "active",
                "landing_url": "https://northline.example/tracker",
                "repeatable": "yes",
                "tier": "Tier 1",
                "new_in_2026": "no",
            }
        ],
        "studies": [
            {
                "study_id": 1,
                "series_id": 1,
                "title": "Fall 2026",
                "p_date": "2026-10-15",
                "date_precision": "day",
                "sample_size": "2,000",
                "sample_n": 2000,
                "sample_qualifier": "exact",
                "sample_unit": "respondents",
                "sample_note": "US adults",
                "respondent_type": "consumers",
                "markets": "US",
                "fieldwork_dates": "October 2026",
                "partner": None,
                "key_finding": "Higher-income households are carrying spending.",
                "cuts_shown": "age",
                "cuts_missing": "income band",
                "questionnaire": "no",
                "url": "https://northline.example/tracker/2026",
                "gated": "no",
            }
        ],
        "people": [
            {
                "person_id": 1,
                "company_id": 1,
                "series_id": 1,
                "name": "Maya Ellison",
                "title": "Director of Consumer Research",
                "role_in_study": "credited author",
                "budget_holder": "Likely",
                "contact_group": "A",
                "source_url": "https://northline.example/tracker",
                "linkedin_url": "https://www.linkedin.com/in/maya-ellison-example",
                "last_checked": "2026-11-14",
                "status": "current",
            }
        ],
        "opportunities": [
            {
                "opp_id": 1,
                "series_id": 1,
                "person_id": 1,
                "business": "Weevr",
                "window_start": "2026-11-01",
                "window_end": "2026-12-15",
                "status": "contact now",
                "owner": "DO_NOT_COPY",
                "contacted_date": "2026-01-01",
                "outcome": "DO_NOT_COPY",
                "notes": "DO_NOT_COPY",
                "email_subject": "The income cut",
                "email_body": "Hello Maya, the October wave is missing an income cut.",
                "linkedin_note": "Maya — the income cut looks worth a conversation.",
            }
        ],
        "contact_log": [
            {
                "contact_id": 1,
                "name": "DO_NOT_COPY",
                "company": "Northline Partners",
                "date": "2026-11-01",
                "business": "Weevr",
                "source": "radar.db",
            }
        ],
    }


def write_base(path: Path) -> Path:
    write_radar_sqlite(path, base_radar())
    return path


def write_changed(path: Path) -> Path:
    data = base_radar()
    data["series"][0]["name"] = "Consumer Confidence Tracker (renamed)"
    data["series"][0]["confidence"] = "Low"
    data["opportunities"][0]["email_subject"] = "Updated subject"
    data["opportunities"][0]["owner"] = "Someone Else"
    data["opportunities"][0]["notes"] = "Still do not copy"
    data["series"].append(
        {
            "series_id": 2,
            "company_id": 1,
            "name": "Workforce Pulse",
            "practice": "People",
            "region": "Global",
            "type": "twice a year",
            "cycle_months": 6,
            "last_p": "2026-09-01",
            "last_p_precision": "day",
            "next_p": "2027-03-01",
            "next_p_precision": "day",
            "confidence": "Medium",
            "status": "active",
            "landing_url": "https://northline.example/workforce",
            "repeatable": "yes",
            "tier": "Tier 1",
            "new_in_2026": "yes",
        }
    )
    write_radar_sqlite(path, data)
    return path
