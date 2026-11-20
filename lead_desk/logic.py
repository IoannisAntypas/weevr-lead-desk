"""Urgency, the 60-day contact lock, and contact picking. Pure functions."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

STAGES = ["New", "Contacted", "Replied", "Meeting", "Won", "Lost", "Not now"]
REASONS = ["Not relevant", "Wrong contact", "Lapsed", "Already a client", "Other"]
BUSINESSES = ["Weevr", "Arachne"]
LOCK_DAYS = 60
GROUP_ORDER = {
    "Weevr": ("A", "B", "C", "D"),
    "Arachne": ("B", "D", "A", "C"),
}
GROUP_LABELS = {
    "A": "A Research",
    "B": "B Editorial",
    "C": "C Insights ops",
    "D": "D Marketing",
    "Context": "Context",
    "": "Unclassified",
}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def parse_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])


def format_date(value, precision: str | None = None) -> str:
    parsed = parse_date(value)
    if parsed is None:
        return ""
    if precision == "year":
        return str(parsed.year)
    if precision == "month":
        return f"{MONTHS[parsed.month - 1]} {parsed.year}"
    return f"{MONTHS[parsed.month - 1]} {parsed.day}, {parsed.year}"


def days_until(value, today: date) -> int | None:
    parsed = parse_date(value)
    if parsed is None:
        return None
    return (parsed - today).days


def urgency(next_p, today: date) -> dict:
    """Bucket a series by its next publication date.

    Contact now is 0–60 days out, coming up is 61–120, overdue is a date
    that has passed, and likely lapsed is more than 180 days overdue.
    """
    remaining = days_until(next_p, today)
    if remaining is None:
        return {"label": "No date", "rank": 4, "days": None}
    if remaining < -180:
        return {"label": "Overdue (likely lapsed)", "rank": 0, "days": remaining}
    if remaining < 0:
        return {"label": "Overdue", "rank": 0, "days": remaining}
    if remaining <= 60:
        return {"label": "Contact now", "rank": 1, "days": remaining}
    if remaining <= 120:
        return {"label": "Coming up", "rank": 2, "days": remaining}
    return {"label": "Later", "rank": 3, "days": remaining}


def on_today_list(next_p, tier, today: date) -> bool:
    """Urgent rows, then Tier 1 series whose next edition is further out."""
    remaining = days_until(next_p, today)
    if remaining is None:
        return False
    if remaining <= 120:
        return True
    return tier_label(tier) == "Tier 1"


def lock_until(contact_dates, today: date, days: int = LOCK_DAYS) -> date | None:
    """Latest contact date plus ``days``, if that day is still today or later.

    A contact exactly ``days`` ago is still locked. The next day it is clear.
    """
    parsed = [parse_date(item) for item in contact_dates]
    parsed = [item for item in parsed if item is not None]
    if not parsed:
        return None
    latest = max(parsed)
    until = latest + timedelta(days=days)
    if today <= until:
        return until
    return None


def person_key(name: str | None, company_id) -> tuple[str, str]:
    return ((name or "").strip().casefold(), "" if company_id is None else str(company_id))


def locks_from_contacts(rows: list[dict], today: date, days: int = LOCK_DAYS) -> dict[tuple[str, str], date]:
    grouped: dict[tuple[str, str], list] = {}
    for row in rows:
        grouped.setdefault(person_key(row.get("name"), row.get("company_id")), []).append(row.get("contact_date"))
    found: dict[tuple[str, str], date] = {}
    for key, dates in grouped.items():
        until = lock_until(dates, today, days)
        if until is not None:
            found[key] = until
    return found


def normalize_group(value: str | None) -> str:
    if not value or not str(value).strip():
        return ""
    text = str(value).strip()
    if text.lower() == "context" or text.upper() == "X":
        return "Context"
    if text.upper() in {"A", "B", "C", "D"}:
        return text.upper()
    return text


def group_label(value: str | None) -> str:
    key = normalize_group(value)
    return GROUP_LABELS.get(key, key or "Unclassified")


def is_author(person: dict) -> bool:
    return "author" in (person.get("role_in_study") or "").lower()


def pick_contact(people: list[dict], business: str) -> dict | None:
    """Working-level contact. Context and former people are never the main contact.

    Weevr prefers A, then B, C, D. Arachne prefers B, then D, A, C.
    """
    order = GROUP_ORDER.get(business, GROUP_ORDER["Weevr"])
    ranked = []
    for person in people:
        group = normalize_group(person.get("contact_group"))
        if group not in order:
            continue
        status = (person.get("status") or "").lower()
        if status == "former":
            continue
        ranked.append(
            (
                order.index(group),
                0 if status == "current" else 1,
                0 if is_author(person) else 1,
                person.get("name") or "",
                person,
            )
        )
    if not ranked:
        return None
    ranked.sort(key=lambda item: item[:4])
    return ranked[0][-1]


def tier_label(tier: str | None) -> str:
    if tier is None or str(tier).strip() in {"", "N"}:
        return "Not yet re-parsed"
    return str(tier).strip()


def status_label(status: str | None) -> str:
    if not status or not str(status).strip():
        return "Active"
    text = str(status).strip()
    lowered = text.lower()
    if lowered == "active":
        return "Active"
    if lowered == "below threshold":
        return "Below threshold"
    if lowered == "partner":
        return "Partner"
    return text[:1].upper() + text[1:]


def region_match(region: str | None, choice: str) -> bool:
    if choice in ("", "All"):
        return True
    text = region or ""
    if choice == "US":
        return re.search(r"\bUS\b|North America", text) is not None
    if choice == "UK":
        return "UK" in text
    if choice == "Europe":
        return "Europe" in text
    if choice == "Global":
        return "Global" in text
    return text == choice


def sample_text(study: dict | None) -> str:
    if not study:
        return "not stated"
    number = study.get("sample_n")
    size = study.get("sample_size")
    if number is not None and number != "":
        try:
            shown = f"{int(number):,}"
        except (TypeError, ValueError):
            shown = str(number)
    elif size:
        shown = str(size)
    else:
        shown = "not stated"
    note = study.get("sample_note")
    if note and str(note).strip() and str(note).strip() != shown:
        return f"{shown} · {note}"
    return shown


def linkedin_href(url: str | None) -> str:
    if not url:
        return ""
    text = str(url).strip()
    if not text:
        return ""
    if text.startswith("http://") or text.startswith("https://"):
        return text
    return "https://" + text
