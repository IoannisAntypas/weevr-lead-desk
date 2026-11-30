"""Prepared drafts written outside the app. Applied on Add, and shown live on a card."""

from __future__ import annotations

from sqlalchemy import bindparam, text

from lead_desk.g2_engine import Desk, Prospect
from lead_desk.people_list import person_key_text

STEPS = ("S0", "S1", "S2", "S3", "S4", "S5")
VERSIONS = ("A", "B")


def load_prepared(conn, person_keys: list[str]) -> dict[str, list[dict]]:
    keys = [key for key in person_keys if key]
    if not keys:
        return {}
    statement = text(
        """
        SELECT person_key, series_id, step, version, subject, body, rules_version, written_by, active
        FROM prepared_drafts
        WHERE active AND person_key IN :keys
        """
    ).bindparams(bindparam("keys", expanding=True))
    rows = [dict(row) for row in conn.execute(statement, {"keys": keys}).mappings()]
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["person_key"], []).append(row)
    return grouped


def attach_prepared_drafts(desk: Desk, prospect: Prospect, prepared_rows: list[dict], by: str) -> None:
    """After desk.start(). Does not change step dates or owners."""
    key = person_key_text(prospect.name, prospect.company_id)
    grouped: dict[str, list[dict]] = {}
    for row in prepared_rows:
        if row.get("person_key") != key or not row.get("active", True):
            continue
        if row.get("step") not in STEPS or row.get("version") not in VERSIONS:
            continue
        grouped.setdefault(row["step"], []).append(row)
    for task in desk.tasks_for(prospect):
        if task.step not in STEPS:
            continue
        found = grouped.get(task.step) or []
        if found:
            desk.drafts = [item for item in desk.drafts if item.get("task_id") != task.task_id or item.get("stored")]
            bodies = {}
            for row in found:
                desk.drafts.append(_prepared_draft(desk, prospect, task, row, by))
                bodies[row["version"]] = row.get("body") or ""
            task.draft = bodies.get("A", next(iter(bodies.values()), ""))
        elif task.step == "S0":
            desk.drafts = [item for item in desk.drafts if item.get("task_id") != task.task_id or item.get("stored")]
            task.draft = ""
        else:
            for draft in desk.drafts:
                if draft.get("task_id") == task.task_id and not draft.get("stored"):
                    draft["hook_type"] = "fallback"


def card_versions(desk: Desk, task, live_rows: list[dict] | None) -> tuple[dict, bool]:
    """Versions to show, and whether the card should say there is no prepared draft yet.

    Live prepared rows win when this task was not given prepared drafts at Add.
    """
    live = [
        row
        for row in (live_rows or [])
        if row.get("step") == task.step and row.get("active", True) and row.get("version") in VERSIONS
    ]
    stored = [item for item in desk.drafts if item.get("task_id") == task.task_id and not item.get("superseded")]
    stored_prepared = [item for item in stored if item.get("hook_type") == "prepared"]
    if not stored_prepared and live:
        return _from_prepared(live), False
    if stored_prepared:
        versions = {}
        for item in stored_prepared:
            versions[item.get("version") or "A"] = {
                "body": item.get("body") or "",
                "subject": item.get("subject") or "",
            }
        return versions, False
    if task.step == "S0":
        return {}, True
    versions = {}
    for item in stored:
        versions[item.get("version") or "A"] = {
            "body": item.get("body") or "",
            "subject": item.get("subject") or "",
        }
    return versions, True


def _from_prepared(rows: list[dict]) -> dict:
    versions = {}
    for row in rows:
        versions[row["version"]] = {"body": row.get("body") or "", "subject": row.get("subject") or ""}
    return versions


def _prepared_draft(desk: Desk, prospect: Prospect, task, row: dict, by: str) -> dict:
    body = row.get("body") or ""
    return {
        "draft_id": desk._id(),
        "prospect_id": prospect.prospect_id,
        "task_id": task.task_id,
        "step": task.step,
        "version": row["version"],
        "channel": task.channel,
        "subject": row.get("subject"),
        "body": body,
        "hook_type": "prepared",
        "fear": None,
        "word_count": len(body.split()),
        "lint_pass": None,
        "lint_failures": [],
        "rules_version": row.get("rules_version") or "v6.1",
        "superseded": False,
        "created_by": row.get("written_by") or by,
        "created_at": desk._stamp(),
    }
