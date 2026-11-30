"""Person location labels and bucket filters. Read only."""

from __future__ import annotations

import re
from collections.abc import Iterable

BUCKETS = ("US", "UK", "EU", "Other", "Unclear")
LOCATION_OPTIONS = ("All", *BUCKETS)

# Whole words only, so "us" does not match inside another word.
_ALIASES = {
    "US": ("united states", "u.s.a.", "u.s.", "usa", "us"),
    "UK": ("united kingdom", "great britain", "britain", "u.k.", "uk"),
    "EU": ("european union", "europe", "eu"),
}


def location_label(row: dict | None) -> str:
    """Bucket and place, without repeating a country the text already names.

    A missing row is blank. An Unclear row with no place is ``Unclear``.
    """
    if not row:
        return ""
    bucket = (row.get("location_bucket") or "").strip()
    country = (row.get("country") or "").strip()
    text = (row.get("location_text") or "").strip()
    if not bucket and not country and not text:
        return ""
    if bucket == "Unclear" and not text and not country:
        return "Unclear"
    if text:
        if bucket and not _place_names(text, bucket, country):
            return f"{bucket} · {text}"
        return text
    if country:
        if bucket and bucket != "Unclear" and _place_names(country, bucket, ""):
            return bucket
        if bucket:
            return f"{bucket} · {country}"
        return country
    return bucket


def selected_buckets(selected) -> set[str] | None:
    """``None`` means the location filter is off (All, or nothing chosen)."""
    if selected is None:
        return None
    if isinstance(selected, str):
        text = selected.strip()
        if text in ("", "All"):
            return None
        return {text}
    chosen = []
    for item in selected:
        if item is None:
            continue
        text = str(item).strip()
        if text and text != "All":
            chosen.append(text)
    if not chosen:
        return None
    return set(chosen)


def bucket_matches(bucket: str | None, selected) -> bool:
    """One row. A missing bucket matches only the unfiltered view, not Unclear."""
    wanted = selected_buckets(selected)
    if wanted is None:
        return True
    return (bucket or "") in wanted


def matches_any_bucket(buckets: Iterable[str | None], selected) -> bool:
    """A lead matches when any of its people is in the chosen buckets."""
    wanted = selected_buckets(selected)
    if wanted is None:
        return True
    return any((bucket or "") in wanted for bucket in buckets)


def join_locations(people, selected="All") -> str:
    """Distinct place labels. Labels in the active filter come first."""
    wanted = selected_buckets(selected)
    first: list[str] = []
    rest: list[str] = []
    seen: set[str] = set()
    for person in people or []:
        loc = person.get("location") if isinstance(person, dict) else None
        label = location_label(loc)
        if not label or label in seen:
            continue
        seen.add(label)
        bucket = (loc or {}).get("location_bucket") if isinstance(loc, dict) else None
        if wanted and bucket in wanted:
            first.append(label)
        else:
            rest.append(label)
    return "; ".join(first + rest)


def lead_buckets(lead: dict) -> list[str]:
    found = []
    for person in lead.get("people") or []:
        bucket = _person_bucket(person)
        if bucket and bucket not in found:
            found.append(bucket)
    return found


def filter_by_location(rows, selected, bucket_of=None) -> list:
    """Keep rows whose bucket is selected. ``selected`` may be one bucket or several."""
    wanted = selected_buckets(selected)
    if wanted is None:
        return list(rows)
    kept = []
    for row in rows:
        bucket = bucket_of(row) if bucket_of else _row_bucket(row)
        if (bucket or "") in wanted:
            kept.append(row)
    return kept


def stamp_locations(desk: dict) -> dict:
    """Attach ``person_location`` rows onto people, keyed by person_id.

    A row already on the person is kept only when the desk has no fresher
    ``person_location`` list. Callers that just read Postgres pass that list.
    """
    by_id: dict = {}
    for row in desk.get("person_location") or []:
        pid = row.get("person_id")
        if pid is not None and row:
            by_id[pid] = row
    extra = desk.get("locations")
    if isinstance(extra, dict):
        for pid, row in extra.items():
            if row and pid not in by_id:
                by_id[pid] = row
    for person in desk.get("people") or []:
        pid = person.get("person_id")
        if pid is None:
            continue
        if pid in by_id:
            person["location"] = by_id[pid]
        elif person.get("location"):
            by_id[pid] = person["location"]
    return by_id


def person_location(person: dict | None, members: list | None = None) -> dict | None:
    """The person's own location, or the first known location in the group."""
    if person and person.get("location"):
        return person["location"]
    for item in members or []:
        if item.get("location"):
            return item["location"]
    return None


def _person_bucket(person: dict) -> str | None:
    loc = person.get("location") or {}
    if isinstance(loc, dict) and loc.get("location_bucket"):
        return loc.get("location_bucket")
    return person.get("location_bucket") or None


def _row_bucket(row) -> str | None:
    if isinstance(row, dict):
        if row.get("location_bucket"):
            return row.get("location_bucket")
        loc = row.get("location") or {}
        if isinstance(loc, dict):
            return loc.get("location_bucket")
        return None
    return getattr(row, "location_bucket", None)


def _place_names(place: str, bucket: str, country: str) -> bool:
    if country and _has_token(place, country):
        return True
    if bucket and _has_token(place, bucket):
        return True
    for alias in _ALIASES.get(bucket, ()):
        if _has_token(place, alias):
            return True
    return False


def _has_token(place: str, token: str) -> bool:
    return re.search(rf"(?<![A-Za-z]){re.escape(token)}(?![A-Za-z])", place, flags=re.IGNORECASE) is not None
