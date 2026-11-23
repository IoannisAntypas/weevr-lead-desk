"""Urgency, the 60-day contact lock, and contact picking. Pure functions."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")

STAGES = ["New", "Contacted", "Replied", "Meeting", "Won", "Lost", "Not now"]
REASONS = ["Not relevant", "Wrong contact", "Lapsed", "Already a client", "Other"]
BUSINESSES = ["Weevr", "Arachne"]
LOCK_DAYS = 60
CONTACT_STAGES = [
    "Not started",
    "Reached out",
    "Connected",
    "Followed up",
    "Replied",
    "Meeting",
]
# Contact stage moves the deal pipeline forward only. Won, Lost, and Not now stay manual.
STAGE_TO_PIPELINE = {
    0: "New",
    1: "Contacted",
    2: "Contacted",
    3: "Contacted",
    4: "Replied",
    5: "Meeting",
}
PIPELINE_FORWARD = {"New": 0, "Contacted": 1, "Replied": 2, "Meeting": 3}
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


def london_today(now: datetime | None = None) -> date:
    """Calendar date in London, which is what the desk means by today."""
    moment = now or datetime.now(LONDON)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=LONDON)
    else:
        moment = moment.astimezone(LONDON)
    return moment.date()


def step_is_overdue(next_action_at, today: date) -> bool:
    """A next step is overdue only when its date is before today.

    The series publication bucket is a different clock and must not mark the
    next step overdue.
    """
    when = parse_date(next_action_at)
    if when is None:
        return False
    return when < today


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


def person_name_key(name: str | None) -> str:
    return (name or "").strip().casefold()


def person_key(name: str | None, company_id) -> tuple[str, str]:
    return (person_name_key(name), "" if company_id is None else str(company_id))


def stage_index(stage) -> int:
    try:
        index = int(stage or 0)
    except (TypeError, ValueError):
        index = 0
    return min(len(CONTACT_STAGES) - 1, max(0, index))


def stage_label(stage) -> str:
    index = stage_index(stage)
    return f"{index} {CONTACT_STAGES[index]}"


def next_pipeline_stage(current: str | None, contact_stage: int) -> str | None:
    """Deal stage to write, or None when the pipeline must stay where it is.

    Contact stage never pulls a deal backwards, and it never touches Won,
    Lost, or Not now.
    """
    target = STAGE_TO_PIPELINE[stage_index(contact_stage)]
    if current not in PIPELINE_FORWARD:
        return None
    if PIPELINE_FORWARD[target] <= PIPELINE_FORWARD[current]:
        return None
    return target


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


def _budget_rank(person: dict) -> int:
    budget = (person.get("budget_holder") or "").strip().casefold()
    if budget == "likely":
        return 0
    if budget == "possible":
        return 1
    return 2


def rank_people(people: list[dict], business: str, locks: dict | None = None) -> list[dict]:
    """Working-level people, best first. Context and former people are left out.

    Weevr prefers A, then B, C, D. Arachne prefers B, then D, A, C.
    Ties break by credited author, budget holder, current status, LinkedIn, then the lock.
    """
    order = GROUP_ORDER.get(business, GROUP_ORDER["Weevr"])
    locks = locks or {}
    ranked = []
    for person in people:
        group = normalize_group(person.get("contact_group"))
        if group not in order:
            continue
        status = (person.get("status") or "").lower()
        if status in {"former", "moved"}:
            continue
        locked = person_key(person.get("name"), person.get("company_id")) in locks
        ranked.append(
            (
                order.index(group),
                0 if is_author(person) else 1,
                _budget_rank(person),
                0 if status == "current" else 1,
                0 if (person.get("linkedin_url") or "").strip() else 1,
                1 if locked else 0,
                person.get("name") or "",
                person.get("person_id") or 0,
                person,
            )
        )
    ranked.sort(key=lambda item: item[:8])
    return [item[-1] for item in ranked]


def pick_contact(people: list[dict], business: str, locks: dict | None = None) -> dict | None:
    """Best working-level contact for one series."""
    ranked = rank_people(people, business, locks)
    return ranked[0] if ranked else None


def pick_fallback(people: list[dict], business: str, chosen: dict | None, locks: dict | None = None) -> dict | None:
    """Next working-level person who is not the same human as ``chosen``."""
    if not chosen:
        return None
    chosen_key = person_key(chosen.get("name"), chosen.get("company_id"))
    for person in rank_people(people, business, locks):
        if person_key(person.get("name"), person.get("company_id")) != chosen_key:
            return person
    return None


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


def window_status_label(value: str | None) -> str:
    """How an opportunity window status should read. Blank stays blank."""
    if value is None or not str(value).strip():
        return ""
    text = str(value).strip()
    lowered = text.casefold()
    if lowered == "late: contact quickly":
        return "Late: contact quickly"
    return text[:1].upper() + text[1:]


def linkedin_href(url: str | None) -> str:
    if not url:
        return ""
    text = str(url).strip()
    if not text:
        return ""
    if text.startswith("http://") or text.startswith("https://"):
        return text
    return "https://" + text
