"""History and connections imports. They write only the new G2 lists.

They refuse when a given source path is missing. They do not open a database
and they do not read any file the caller did not pass.
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

from lead_desk.g2_engine import Desk, Prospect, _same_url

MESSAGE_KINDS = {"message"}
WARM_KINDS = {"demo", "trial", "conversation"}
NO_KIND = {"no"}


class SourceMissing(FileNotFoundError):
    """An import source path was not provided or the file is not there."""


def import_history(
    desk: Desk,
    *,
    on: date,
    by: str,
    linkedin_path: Path | None = None,
    tracker_path: Path | None = None,
    automation_path: Path | None = None,
) -> dict:
    """Read the files that were passed. A missing path refuses the whole call."""
    provided = {
        "linkedin": linkedin_path,
        "tracker": tracker_path,
        "automation": automation_path,
    }
    if not any(path is not None for path in provided.values()):
        raise SourceMissing("source file is missing")
    for label, path in provided.items():
        if path is not None and not Path(path).is_file():
            raise SourceMissing(f"source file is missing: {label}")
    counts = {"rows": 0, "url": 0, "needs_confirm": 0}
    for source, path in provided.items():
        if path is None:
            continue
        for row in _read_csv(Path(path)):
            counts["rows"] += 1
            _take_history_row(desk, row, source=source, on=on, by=by, counts=counts)
    return counts


def confirm_history(desk: Desk, history_id: int, prospect: Prospect, *, on: date, by: str) -> None:
    """A founder confirms a name-and-company row. Until then it changes nothing."""
    row = next(item for item in desk.contact_history if item["contact_history_id"] == history_id)
    if row["match_status"] != "needs_confirm":
        return
    row["match_status"] = "confirmed"
    row["prospect_id"] = prospect.prospect_id
    _apply_effect(prospect, row, on)
    desk.events.append(
        _note(desk, prospect, by, on, f"confirmed history {history_id}")
    )


def import_connections(desk: Desk, path: Path | None, *, founder: str, on: date, by: str) -> dict:
    """One founder's own connections export. It is not a mutual-connections file."""
    if path is None or not Path(path).is_file():
        raise SourceMissing("source file is missing")
    counts = {"rows": 0, "connected": 0, "possible_known": 0}
    for row in _read_csv(Path(path)):
        counts["rows"] += 1
        record = {
            "connection_id": desk._id(),
            "founder": founder,
            "person_id": _optional_int(row.get("person_id")),
            "prospect_id": None,
            "company_id": _optional_int(row.get("company_id")),
            "linkedin_url": (row.get("linkedin_url") or "").strip(),
            "person_name": (row.get("name") or "").strip(),
            "company": (row.get("company") or "").strip(),
            "position": (row.get("position") or "").strip(),
            "email": (row.get("email") or "").strip(),
            "connected_on": _parse_date(row.get("connected_on")),
        }
        desk.connections.append(record)
        _apply_connection(desk, record, founder=founder, on=on, by=by, counts=counts)
    return counts


def confirm_known(prospect: Prospect, linkedin_url: str) -> str:
    """Copy a confirmed opener into known. Does nothing until a founder asks."""
    wanted = linkedin_url.strip().rstrip("/").casefold()
    for item in prospect.pending_known:
        if item["linkedin_url"].strip().rstrip("/").casefold() == wanted:
            prospect.known = item["person_name"]
            return prospect.known
    raise SourceMissing("that connection is not a pending opener")


def _take_history_row(desk: Desk, row: dict, *, source: str, on: date, by: str, counts: dict) -> None:
    sent_on = _parse_date(row.get("sent_on"))
    url = (row.get("linkedin_url") or "").strip()
    record = {
        "contact_history_id": desk._id(),
        "prospect_id": None,
        "person_id": _optional_int(row.get("person_id")),
        "company_id": _optional_int(row.get("company_id")),
        "linkedin_url": url,
        "person_name": (row.get("name") or "").strip(),
        "company": (row.get("company") or "").strip(),
        "founder": (row.get("founder") or "").strip(),
        "channel": (row.get("channel") or "").strip(),
        "body": row.get("body") or "",
        "sent_on": sent_on,
        "source": source,
        "match_status": "needs_confirm",
        "outcome": (row.get("kind") or "").strip().casefold(),
        "created_by": by,
    }
    matched = _prospect_by_url(desk, url)
    if matched is not None:
        record["match_status"] = "url"
        record["prospect_id"] = matched.prospect_id
        if record["person_id"] is None:
            record["person_id"] = matched.person_id
        counts["url"] += 1
        desk.contact_history.append(record)
        _apply_effect(matched, record, on)
        return
    counts["needs_confirm"] += 1
    desk.contact_history.append(record)


def _apply_effect(prospect: Prospect, row: dict, on: date) -> None:
    kind = row.get("outcome") or ""
    sent_on = row.get("sent_on")
    if kind in MESSAGE_KINDS and sent_on is not None and on - sent_on <= timedelta(days=60):
        lock = sent_on + timedelta(days=60)
        if prospect.lock_date is None or lock > prospect.lock_date:
            prospect.lock_date = lock
    if kind in WARM_KINDS and prospect.status != "active":
        prospect.kind = "warm"
    if kind in NO_KIND:
        prospect.status = "do not send"


def _apply_connection(desk: Desk, record: dict, *, founder: str, on: date, by: str, counts: dict) -> None:
    matched = _prospect_by_url(desk, record["linkedin_url"])
    if matched is not None:
        record["prospect_id"] = matched.prospect_id
        if record.get("person_id") is None:
            record["person_id"] = matched.person_id
        if founder == "Yiannis":
            matched.connected_yiannis = True
        elif founder == "Gurpreet":
            matched.connected_gurpreet = True
        counts["connected"] += 1
        return
    company = record["company"].strip().casefold()
    if not company:
        return
    for prospect in desk.prospects:
        if prospect.company.strip().casefold() != company:
            continue
        if _same_url(prospect.linkedin_url, record["linkedin_url"]):
            continue
        prospect.pending_known.append(
            {
                "person_name": record["person_name"],
                "linkedin_url": record["linkedin_url"],
                "company": record["company"],
                "founder": founder,
            }
        )
        counts["possible_known"] += 1
        desk.events.append(_note(desk, prospect, by, on, f"possible known opener {record['person_name']}"))


def _prospect_by_url(desk: Desk, url: str) -> Prospect | None:
    if not url:
        return None
    for prospect in desk.prospects:
        if any(_same_url(candidate, url) for candidate in desk.match_urls(prospect)):
            return prospect
    return None


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _parse_date(value: str | None) -> date | None:
    if not value or not str(value).strip():
        return None
    year, month, day = str(value).strip()[:10].split("-")
    return date(int(year), int(month), int(day))


def _optional_int(value) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    return int(value)


def _note(desk: Desk, prospect: Prospect, by: str, on: date, detail: str):
    from lead_desk.g2_engine import DeskEvent, _at

    return DeskEvent(
        prospect_id=prospect.prospect_id,
        kind="note",
        actor=by,
        happened_at=_at(on),
        detail=detail,
        event_id=desk._id(),
    )
