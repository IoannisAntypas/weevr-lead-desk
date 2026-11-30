"""One row per person, tagged from the study dates. Read only. Nobody is started."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from lead_desk.location import location_label, person_location, stamp_locations
from lead_desk.logic import LONDON, format_date, normalize_group, parse_date, person_key, person_name_key


def add_calendar_months(day: date, months: int) -> date:
    """The same day, ``months`` calendar months later. Short months clamp."""
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    if month == 12:
        last = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return date(year, month, min(day.day, last.day))


def next_study_tag(next_on: date | None, today: date) -> str:
    """Contact now is 60 days through 5 calendar months, inclusive.

    On 29 Nov 2026 that window is 28 Jan 2027 through 29 Apr 2027.
    """
    if next_on is None:
        return "No date"
    if next_on < today:
        return "Date passed"
    if next_on < today + timedelta(days=60):
        return "Too soon"
    if next_on <= add_calendar_months(today, 5):
        return "Contact now"
    return "Later"


def last_study_words(published: date | None, today: date) -> str:
    """How long ago the latest edition was, in plain words."""
    if published is None:
        return ""
    if published == today:
        return "today"
    if published > today:
        return _span_words(today, published, future=True)
    return _span_words(published, today, future=False)


def person_key_text(name, company_id) -> str:
    """The key stored on a person row and on prepared_drafts."""
    return f"{company_id}|{person_name_key(name)}"


def timing_window(today: date) -> tuple[date, date]:
    """Inclusive Contact now window: 60 days through 5 calendar months."""
    return today + timedelta(days=60), add_calendar_months(today, 5)


def timing_tags_text(today: date) -> str:
    """Plain-English rules. The window is computed from ``today``, not a fixed date."""
    from lead_desk.actions import AUTO_LAPSE_DAYS

    start, end = timing_window(today)
    return (
        "### How timing tags work\n\n"
        "These tags are a guide. They never block Add to Contact now.\n\n"
        f"Today: Contact now = {format_date(start)} through {format_date(end)}.\n\n"
        "The clock is the London calendar date. Contact now means the series' next "
        "expected date is 60 days through 5 calendar months away, including both ends. "
        "Too soon means that date is under 60 days away, including today. Date passed "
        "means the expected date is already before today. Later means it is more than "
        "5 calendar months away. No date means the series has no next expected date.\n\n"
        "Below threshold, Dropped, and Lapsed mean that series is not used as the "
        "person's Contact now series. Below threshold is the series status. Dropped and "
        "Lapsed come from an active drop on the series. Lapsed is the automatic lapse.\n\n"
        "Only role A and role B people who are not former or moved, and whose chosen "
        "series is Contact now, are ranked at the top: A, then B, soonest next edition "
        "first, then the more recent last study. Everyone else, including Contact now "
        "people in other roles, is listed alphabetically below.\n\n"
        "When a person is on more than one series, the chosen series is the one that "
        "sorts first in this order: a Contact now series that can be ranked (role A or B, "
        "not former or moved, and not below threshold, dropped, or lapsed) before any "
        "other series; then a series that is not below threshold, dropped, or lapsed "
        "before one that is; then role A, then role B, then any other role; then a "
        "Contact now date before other timing tags; then the soonest next expected date; "
        "then the more recent last published edition; then the series name. A "
        "below-threshold, dropped, or auto-lapsed series is not chosen as their Contact now series.\n\n"
        "The fields are the series next expected date (series.next_p), the last published "
        "edition (studies.p_date), the series status, and active series drops.\n\n"
        f"A series more than {AUTO_LAPSE_DAYS} days past its expected next date is "
        "auto-archived to Archive, under Lapsed series, and can be restored there."
    )


def contact_people(desk: dict, today: date) -> list[dict]:
    """Every person once, best series first, then everyone else.

    A below-threshold, dropped, or auto-lapsed series is not their Contact now series.
    This function does not write and does not start anyone.
    """
    stamp_locations(desk)
    companies = {row["company_id"]: row for row in desk.get("companies") or []}
    series_by_id = {row["series_id"]: row for row in desk.get("series") or []}
    runs = {_as_int(row.get("run_id")): row for row in desk.get("runs") or []}
    blocked = _blocked_series(desk.get("drops") or [])
    latest_rows = _latest_study_rows(desk.get("studies") or [])
    grouped: dict[tuple, list] = {}
    for person in desk.get("people") or []:
        grouped.setdefault(person_key(person.get("name"), person.get("company_id")), []).append(person)

    rows = []
    for members in grouped.values():
        found_on = _first_added(members, runs)
        options = []
        for person in members:
            series_id = person.get("series_id")
            series = series_by_id.get(series_id) or {}
            next_on = parse_date(series.get("next_p"))
            study_row = latest_rows.get(series_id)
            last_on = study_row[0] if study_row else None
            finding = (study_row[1].get("key_finding") or "") if study_row else ""
            tag = next_study_tag(next_on, today)
            role = normalize_group(person.get("contact_group")) or "Unclassified"
            status = (person.get("status") or "").strip().casefold()
            series_status = (series.get("status") or "").strip().casefold()
            block_reason = blocked.get(_as_int(series_id))
            below = series_status == "below threshold"
            blocked_series = below or block_reason is not None
            former = status in {"former", "moved"}
            shown = tag
            if blocked_series and tag == "Contact now":
                shown = _blocked_label(below, block_reason)
            ranked = (
                not blocked_series
                and not former
                and role in {"A", "B"}
                and shown == "Contact now"
            )
            options.append(
                {
                    "person": person,
                    "series": series,
                    "series_id": series_id,
                    "series_name": series.get("name") or ("" if series_id is None else str(series_id)),
                    "next_on": next_on,
                    "last_on": last_on,
                    "next_study": shown,
                    "role": role,
                    "ranked": ranked,
                    "blocked": blocked_series,
                    "former": former,
                    "title": person.get("title") or "",
                    "linkedin_url": person.get("linkedin_url") or "",
                    "study": finding,
                    "person_id": person.get("person_id"),
                }
            )
        if not options:
            continue
        chosen = min(options, key=_option_key)
        person = chosen["person"]
        location = person_location(person, members)
        company_id = person.get("company_id")
        company = (
            person.get("company_name")
            or companies.get(company_id, {}).get("name")
            or ""
        )
        series_ids = []
        person_ids = []
        linkedin_url = chosen.get("linkedin_url") or ""
        for item in members:
            if item.get("series_id") not in series_ids:
                series_ids.append(item.get("series_id"))
            if item.get("person_id") is not None and item.get("person_id") not in person_ids:
                person_ids.append(item.get("person_id"))
            if not linkedin_url and item.get("linkedin_url"):
                linkedin_url = item.get("linkedin_url") or ""
        rows.append(
            {
                "name": person.get("name") or "",
                "person_key": person_key_text(person.get("name"), company_id),
                "person_id": chosen.get("person_id"),
                "person_ids": person_ids,
                "company": company,
                "company_id": company_id,
                "title": chosen["title"] or next((item.get("title") or "" for item in members if item.get("title")), ""),
                "role": chosen["role"],
                "series": chosen["series_name"],
                "series_id": chosen["series_id"],
                "next_study": chosen["next_study"],
                "next_on": chosen["next_on"],
                "last_study": last_study_words(chosen["last_on"], today),
                "last_on": chosen["last_on"],
                "found": format_date(found_on),
                "found_on": found_on,
                "linkedin_url": linkedin_url,
                "study": chosen.get("study") or "",
                "ranked": chosen["ranked"],
                "flag": len(series_ids) >= 3,
                "series_count": len(series_ids),
                "location": location,
                "location_bucket": (location or {}).get("location_bucket"),
                "location_label": location_label(location),
            }
        )
    rows.sort(key=_row_key)
    return rows


def _blocked_label(below: bool, reason: str | None) -> str:
    """Why this series is not their Contact now series. Not a date bucket."""
    if below:
        return "Below threshold"
    if reason == "Lapsed (auto)":
        return "Lapsed"
    return "Dropped"


def _option_key(option: dict) -> tuple:
    role_order = {"A": 0, "B": 1}.get(option["role"], 2)
    next_ord = option["next_on"].toordinal() if option["next_on"] else 10**9
    last_ord = option["last_on"].toordinal() if option["last_on"] else 0
    contact_first = 0 if option["next_study"] == "Contact now" and not option["blocked"] else 1
    return (
        0 if option["ranked"] else 1,
        1 if option["blocked"] else 0,
        role_order,
        contact_first,
        next_ord,
        -last_ord,
        (option["series_name"] or "").casefold(),
    )


def _row_key(row: dict) -> tuple:
    if row["ranked"]:
        role_order = 0 if row["role"] == "A" else 1
        next_ord = row["next_on"].toordinal() if row["next_on"] else 10**9
        last_ord = row["last_on"].toordinal() if row["last_on"] else 0
        return (0, role_order, next_ord, -last_ord, row["name"].casefold(), row["company"].casefold())
    return (1, row["name"].casefold(), row["company"].casefold(), (row["series"] or "").casefold())


def _blocked_series(drops: list[dict]) -> dict:
    blocked = {}
    for row in drops:
        if not row.get("active"):
            continue
        if (row.get("entity_type") or "") != "series":
            continue
        blocked[_as_int(row.get("entity_id"))] = row.get("reason") or ""
    return blocked


def _latest_study_rows(studies: list[dict]) -> dict:
    latest: dict = {}
    for study in studies:
        when = parse_date(study.get("p_date"))
        series_id = study.get("series_id")
        current = latest.get(series_id)
        current_when = current[0] if current else None
        if current is None or (when is not None and (current_when is None or when > current_when)):
            latest[series_id] = (when, study)
    return latest


def _first_added(members: list[dict], runs: dict) -> date | None:
    found = None
    for person in members:
        run = runs.get(_as_int(person.get("first_seen_run_id")))
        when = _run_day(run) if run else None
        if when is None:
            continue
        if found is None or when < found:
            found = when
    return found


def _run_day(run: dict) -> date | None:
    started = run.get("started_at")
    if isinstance(started, datetime):
        if started.tzinfo is None:
            started = started.replace(tzinfo=LONDON)
        else:
            started = started.astimezone(LONDON)
        return started.date()
    return parse_date(started)


def _as_int(value):
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


def _full_months(earlier: date, later: date) -> int:
    months = (later.year - earlier.year) * 12 + (later.month - earlier.month)
    if later.day < earlier.day:
        months -= 1
    return max(months, 0)


def _span_words(earlier: date, later: date, *, future: bool) -> str:
    months = _full_months(earlier, later)
    if months >= 12 and months % 12 == 0:
        years = months // 12
        unit = "year" if years == 1 else "years"
        core = f"{years} {unit}"
    elif months >= 1:
        unit = "month" if months == 1 else "months"
        core = f"{months} {unit}"
    else:
        days = (later - earlier).days
        unit = "day" if days == 1 else "days"
        core = f"{days} {unit}"
    if future:
        return f"in {core}"
    return f"{core} ago"
