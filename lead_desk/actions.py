"""Human edits. Every change is committed by the caller and written to audit_log."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

from lead_desk.logic import STAGES, format_date, next_pipeline_stage, parse_date, person_name_key, stage_index

PIPELINE_FIELDS = (
    "stage",
    "owner",
    "notes",
    "contacted_date",
    "replied_date",
    "meeting_date",
    "outcome",
)


def _text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text_value = str(value)
    return text_value


def _blank(value):
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def audit(
    conn,
    user: dict,
    *,
    entity_type: str,
    entity_id: str,
    field: str,
    old,
    new,
    series_id: int | None = None,
    study_id: int | None = None,
) -> None:
    old_text = _text(old)
    new_text = _text(new)
    if old_text == new_text:
        return
    conn.execute(
        text(
            """
            INSERT INTO audit_log (
                actor_email, actor_name, entity_type, entity_id, series_id, study_id,
                field, old_value, new_value
            )
            VALUES (
                :email, :name, :entity_type, :entity_id, :series_id, :study_id,
                :field, :old_value, :new_value
            )
            """
        ),
        {
            "email": user["email"],
            "name": user.get("name"),
            "entity_type": entity_type,
            "entity_id": str(entity_id),
            "series_id": series_id,
            "study_id": study_id,
            "field": field,
            "old_value": old_text,
            "new_value": new_text,
        },
    )


def get_pipeline(conn, series_id: int, business: str) -> dict:
    row = conn.execute(
        text(
            """
            SELECT stage, owner, notes, contacted_date, replied_date, meeting_date, outcome
            FROM pipeline
            WHERE series_id = :series_id AND business = :business
            """
        ),
        {"series_id": series_id, "business": business},
    ).mappings().first()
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
    return dict(row)


def save_pipeline(conn, user: dict, series_id: int, business: str, updates: dict) -> bool:
    current = get_pipeline(conn, series_id, business)
    changed = {}
    for field in PIPELINE_FIELDS:
        if field not in updates:
            continue
        new = updates[field]
        if field == "stage":
            if new not in STAGES:
                raise ValueError(f"Unknown stage {new}")
        elif field in {"contacted_date", "replied_date", "meeting_date"}:
            new = parse_date(new)
        else:
            new = _blank(new)
            if isinstance(new, str):
                new = new.strip()
        if _text(current.get(field)) != _text(new):
            changed[field] = new
    if not changed:
        return False
    merged = {**current, **changed}
    exists = conn.execute(
        text("SELECT 1 FROM pipeline WHERE series_id = :series_id AND business = :business"),
        {"series_id": series_id, "business": business},
    ).first()
    params = {
        "series_id": series_id,
        "business": business,
        "stage": merged["stage"] or "New",
        "owner": merged["owner"],
        "notes": merged["notes"],
        "contacted_date": merged["contacted_date"],
        "replied_date": merged["replied_date"],
        "meeting_date": merged["meeting_date"],
        "outcome": merged["outcome"],
        "updated_by": user.get("name"),
    }
    if exists:
        conn.execute(
            text(
                """
                UPDATE pipeline SET
                    stage = :stage,
                    owner = :owner,
                    notes = :notes,
                    contacted_date = :contacted_date,
                    replied_date = :replied_date,
                    meeting_date = :meeting_date,
                    outcome = :outcome,
                    updated_by = :updated_by,
                    updated_at = now()
                WHERE series_id = :series_id AND business = :business
                """
            ),
            params,
        )
    else:
        conn.execute(
            text(
                """
                INSERT INTO pipeline (
                    series_id, business, stage, owner, notes, contacted_date,
                    replied_date, meeting_date, outcome, updated_by
                )
                VALUES (
                    :series_id, :business, :stage, :owner, :notes, :contacted_date,
                    :replied_date, :meeting_date, :outcome, :updated_by
                )
                """
            ),
            params,
        )
    for field, new in changed.items():
        audit(
            conn,
            user,
            entity_type="pipeline",
            entity_id=f"{series_id}:{business}",
            field=field,
            old=current.get(field),
            new=new,
            series_id=series_id,
        )
    return True


def log_contact(
    conn,
    user: dict,
    *,
    name: str,
    contact_date,
    business: str,
    person_id: int | None = None,
    series_id: int | None = None,
    company_id: int | None = None,
    company: str | None = None,
    note: str | None = None,
    source: str = "Lead Desk",
) -> int:
    parsed = parse_date(contact_date)
    if parsed is None:
        raise ValueError("Contact date is required")
    if not name or not name.strip():
        raise ValueError("Name is required")
    row = conn.execute(
        text(
            """
            INSERT INTO contact_log (
                person_id, series_id, company_id, name, company, contact_date,
                business, source, note, logged_by
            )
            VALUES (
                :person_id, :series_id, :company_id, :name, :company, :contact_date,
                :business, :source, :note, :logged_by
            )
            RETURNING contact_id
            """
        ),
        {
            "person_id": person_id,
            "series_id": series_id,
            "company_id": company_id,
            "name": name.strip(),
            "company": company,
            "contact_date": parsed,
            "business": business,
            "source": source,
            "note": _blank(note),
            "logged_by": user.get("name"),
        },
    ).mappings().one()
    audit(
        conn,
        user,
        entity_type="contact_log",
        entity_id=str(row["contact_id"]),
        field="contact",
        old=None,
        new=f"{name.strip()} on {parsed.isoformat()}",
        series_id=series_id,
    )
    return int(row["contact_id"])


def drop_entity(
    conn,
    user: dict,
    *,
    entity_type: str,
    entity_id: int,
    reason: str,
    note: str | None = None,
) -> int:
    if entity_type not in {"series", "study"}:
        raise ValueError("Drop a series or a study")
    existing = conn.execute(
        text(
            """
            SELECT drop_id FROM drops
            WHERE entity_type = :entity_type AND entity_id = :entity_id AND active
            """
        ),
        {"entity_type": entity_type, "entity_id": entity_id},
    ).first()
    if existing:
        raise ValueError("This item is already in the Archive")
    series_id = entity_id if entity_type == "series" else None
    study_id = entity_id if entity_type == "study" else None
    if entity_type == "study":
        found = conn.execute(
            text("SELECT series_id FROM studies WHERE study_id = :study_id"),
            {"study_id": entity_id},
        ).first()
        series_id = found[0] if found else None
    row = conn.execute(
        text(
            """
            INSERT INTO drops (entity_type, entity_id, reason, note, dropped_by)
            VALUES (:entity_type, :entity_id, :reason, :note, :dropped_by)
            RETURNING drop_id
            """
        ),
        {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "reason": reason,
            "note": _blank(note),
            "dropped_by": user.get("name") or user["email"],
        },
    ).mappings().one()
    audit(
        conn,
        user,
        entity_type="drop",
        entity_id=f"{entity_type}:{entity_id}",
        field="archived",
        old=None,
        new=reason,
        series_id=series_id,
        study_id=study_id,
    )
    return int(row["drop_id"])


def restore_entity(conn, user: dict, drop_id: int) -> None:
    row = conn.execute(
        text(
            """
            SELECT drop_id, entity_type, entity_id, reason, active
            FROM drops WHERE drop_id = :drop_id
            """
        ),
        {"drop_id": drop_id},
    ).mappings().first()
    if row is None or not row["active"]:
        raise ValueError("That archive row is not active")
    conn.execute(
        text(
            """
            UPDATE drops SET
                active = FALSE,
                restored_by = :restored_by,
                restored_at = now()
            WHERE drop_id = :drop_id AND active
            """
        ),
        {"drop_id": drop_id, "restored_by": user.get("name") or user["email"]},
    )
    series_id = row["entity_id"] if row["entity_type"] == "series" else None
    study_id = row["entity_id"] if row["entity_type"] == "study" else None
    if row["entity_type"] == "study":
        found = conn.execute(
            text("SELECT series_id FROM studies WHERE study_id = :study_id"),
            {"study_id": row["entity_id"]},
        ).first()
        series_id = found[0] if found else None
    audit(
        conn,
        user,
        entity_type="drop",
        entity_id=f"{row['entity_type']}:{row['entity_id']}",
        field="archived",
        old=row["reason"],
        new="restored",
        series_id=series_id,
        study_id=study_id,
    )


OUTREACH_TOUCHES = {
    "linkedin_sent": {
        "stage": 1,
        "next_action": "Follow up on LinkedIn",
        "days": 7,
        "note": "Marked LinkedIn sent",
        "set_li_sent": True,
    },
    "connected": {
        "stage": 2,
        "next_action": "Send a note",
        "days": 2,
        "note": "Connected",
    },
    "followed_up": {
        "stage": 3,
        "next_action": "Check for a reply",
        "days": 7,
        "note": "Followed up",
    },
    "replied": {
        "stage": 4,
        "next_action": "Book a meeting",
        "days": 3,
        "note": "Replied",
    },
    "meeting": {
        "stage": 5,
        "next_action": "Prepare for the meeting",
        "days": 0,
        "note": "Meeting booked",
    },
}

_OUTREACH_AUDIT_FIELDS = (
    "chosen_contact_id",
    "fallback_contact_id",
    "contact_stage",
    "li_sent_at",
    "last_touch_at",
    "next_action",
    "next_action_at",
    "snooze_until",
    "linkedin_draft_edit",
)


def _blank_outreach(company_id: int, name_key: str, person_name: str) -> dict:
    return {
        "company_id": company_id,
        "name_key": name_key,
        "person_name": person_name,
        "chosen_contact_id": None,
        "fallback_contact_id": None,
        "contact_stage": 0,
        "li_sent_at": None,
        "last_touch_at": None,
        "next_action": None,
        "next_action_at": None,
        "snooze_until": None,
        "linkedin_draft_edit": None,
    }


def get_outreach(conn, company_id: int, person_name: str) -> dict:
    name_key = person_name_key(person_name)
    row = conn.execute(
        text(
            """
            SELECT company_id, name_key, person_name, chosen_contact_id, fallback_contact_id,
                   contact_stage, li_sent_at, last_touch_at, next_action, next_action_at,
                   snooze_until, linkedin_draft_edit
            FROM outreach
            WHERE company_id = :company_id AND name_key = :name_key
            """
        ),
        {"company_id": company_id, "name_key": name_key},
    ).mappings().first()
    if row is None:
        return _blank_outreach(company_id, name_key, person_name.strip())
    found = dict(row)
    found["contact_stage"] = stage_index(found.get("contact_stage"))
    return found


def _write_outreach(conn, user: dict, row: dict) -> None:
    params = {
        "company_id": row["company_id"],
        "name_key": row["name_key"],
        "person_name": row["person_name"],
        "chosen_contact_id": row.get("chosen_contact_id"),
        "fallback_contact_id": row.get("fallback_contact_id"),
        "contact_stage": stage_index(row.get("contact_stage")),
        "li_sent_at": row.get("li_sent_at"),
        "last_touch_at": row.get("last_touch_at"),
        "next_action": row.get("next_action"),
        "next_action_at": row.get("next_action_at"),
        "snooze_until": row.get("snooze_until"),
        "linkedin_draft_edit": row.get("linkedin_draft_edit"),
        "updated_by": user.get("name"),
    }
    conn.execute(
        text(
            """
            INSERT INTO outreach (
                company_id, name_key, person_name, chosen_contact_id, fallback_contact_id,
                contact_stage, li_sent_at, last_touch_at, next_action, next_action_at,
                snooze_until, linkedin_draft_edit, updated_by
            )
            VALUES (
                :company_id, :name_key, :person_name, :chosen_contact_id, :fallback_contact_id,
                :contact_stage, :li_sent_at, :last_touch_at, :next_action, :next_action_at,
                :snooze_until, :linkedin_draft_edit, :updated_by
            )
            ON CONFLICT (company_id, name_key) DO UPDATE SET
                person_name = EXCLUDED.person_name,
                chosen_contact_id = EXCLUDED.chosen_contact_id,
                fallback_contact_id = EXCLUDED.fallback_contact_id,
                contact_stage = EXCLUDED.contact_stage,
                li_sent_at = EXCLUDED.li_sent_at,
                last_touch_at = EXCLUDED.last_touch_at,
                next_action = EXCLUDED.next_action,
                next_action_at = EXCLUDED.next_action_at,
                snooze_until = EXCLUDED.snooze_until,
                linkedin_draft_edit = EXCLUDED.linkedin_draft_edit,
                updated_by = EXCLUDED.updated_by,
                updated_at = now()
            """
        ),
        params,
    )


def _audit_outreach(conn, user: dict, before: dict, after: dict, series_id: int | None) -> None:
    entity_id = f"{after['company_id']}:{after['name_key']}"
    for field in _OUTREACH_AUDIT_FIELDS:
        audit(
            conn,
            user,
            entity_type="outreach",
            entity_id=entity_id,
            field=field,
            old=before.get(field),
            new=after.get(field),
            series_id=series_id,
        )


def _advance_pipelines(
    conn,
    user: dict,
    *,
    series_ids: list[int],
    business: str,
    contact_stage: int,
    today: date,
) -> None:
    for series_id in series_ids:
        current = get_pipeline(conn, series_id, business)
        target = next_pipeline_stage(current["stage"], contact_stage)
        if target is None:
            continue
        updates = {"stage": target}
        rank = {"Contacted": 1, "Replied": 2, "Meeting": 3}.get(target, 0)
        if rank >= 1 and not current["contacted_date"]:
            updates["contacted_date"] = today
        if rank >= 2 and not current["replied_date"]:
            updates["replied_date"] = today
        if rank >= 3 and not current["meeting_date"]:
            updates["meeting_date"] = today
        save_pipeline(conn, user, series_id, business, updates)


def _remember_contacts(row: dict, chosen_contact_id: int | None, fallback_contact_id: int | None) -> dict:
    updated = dict(row)
    updated["chosen_contact_id"] = chosen_contact_id
    updated["fallback_contact_id"] = fallback_contact_id
    return updated


def apply_outreach_touch(
    conn,
    user: dict,
    touch: str,
    *,
    company_id: int,
    person_name: str,
    chosen_contact_id: int | None,
    fallback_contact_id: int | None,
    series_ids: list[int],
    hook_series_id: int | None,
    company_name: str | None,
    business: str,
    today: date | None = None,
) -> dict:
    """Move a person's contact stage forward, log the touch, and advance deals."""
    spec = OUTREACH_TOUCHES[touch]
    today = today or date.today()
    before = get_outreach(conn, company_id, person_name)
    after = _remember_contacts(before, chosen_contact_id, fallback_contact_id)
    after["person_name"] = person_name.strip()
    after["contact_stage"] = max(stage_index(before.get("contact_stage")), spec["stage"])
    now = datetime.now(timezone.utc)
    after["last_touch_at"] = now
    after["next_action"] = spec["next_action"]
    after["next_action_at"] = today + timedelta(days=spec["days"])
    if spec.get("set_li_sent") and before.get("li_sent_at") is None:
        after["li_sent_at"] = now
    _write_outreach(conn, user, after)
    _audit_outreach(conn, user, before, after, hook_series_id)
    log_contact(
        conn,
        user,
        name=person_name,
        contact_date=today,
        business=business,
        person_id=chosen_contact_id,
        series_id=hook_series_id,
        company_id=company_id,
        company=company_name,
        note=spec["note"],
        source="Lead Desk",
    )
    _advance_pipelines(
        conn,
        user,
        series_ids=series_ids,
        business=business,
        contact_stage=after["contact_stage"],
        today=today,
    )
    return after


def snooze_outreach(
    conn,
    user: dict,
    *,
    company_id: int,
    person_name: str,
    chosen_contact_id: int | None,
    fallback_contact_id: int | None,
    hook_series_id: int | None,
    until: date,
) -> dict:
    before = get_outreach(conn, company_id, person_name)
    after = _remember_contacts(before, chosen_contact_id, fallback_contact_id)
    after["person_name"] = person_name.strip()
    after["snooze_until"] = until
    after["next_action"] = "Snoozed"
    after["next_action_at"] = until
    _write_outreach(conn, user, after)
    _audit_outreach(conn, user, before, after, hook_series_id)
    return after


def clear_snooze(
    conn,
    user: dict,
    *,
    company_id: int,
    person_name: str,
    hook_series_id: int | None,
) -> dict:
    before = get_outreach(conn, company_id, person_name)
    after = dict(before)
    after["person_name"] = person_name.strip()
    after["snooze_until"] = None
    if after.get("next_action") == "Snoozed":
        after["next_action"] = None
        after["next_action_at"] = None
    _write_outreach(conn, user, after)
    _audit_outreach(conn, user, before, after, hook_series_id)
    return after


def save_linkedin_draft(
    conn,
    user: dict,
    *,
    company_id: int,
    person_name: str,
    chosen_contact_id: int | None,
    fallback_contact_id: int | None,
    hook_series_id: int | None,
    draft: str,
) -> dict:
    """Store Gurpreet's LinkedIn wording. Sync never writes this column."""
    before = get_outreach(conn, company_id, person_name)
    after = _remember_contacts(before, chosen_contact_id, fallback_contact_id)
    after["person_name"] = person_name.strip()
    after["linkedin_draft_edit"] = draft
    _write_outreach(conn, user, after)
    _audit_outreach(conn, user, before, after, hook_series_id)
    return after


AUTO_LAPSE_DAYS = 180


def materialize_auto_lapses(conn, today: date | None = None) -> int:
    """Archive series whose next edition is more than 180 days overdue.

    A restored series is left alone. Ending the drop keeps the row and records
    who restored it, and this query skips any series that already has a drop row.
    """
    today = today or date.today()
    cutoff = today - timedelta(days=AUTO_LAPSE_DAYS)
    rows = conn.execute(
        text(
            """
            SELECT s.series_id, s.next_p, s.next_p_precision
            FROM series s
            WHERE s.next_p IS NOT NULL
              AND s.next_p < :cutoff
              AND NOT EXISTS (
                  SELECT 1 FROM drops d
                  WHERE d.entity_type = 'series' AND d.entity_id = s.series_id
              )
            """
        ),
        {"cutoff": cutoff},
    ).mappings()
    created = 0
    for row in rows:
        overdue = (today - row["next_p"]).days
        note = (
            f"Next edition was expected {format_date(row['next_p'], row.get('next_p_precision'))}; "
            f"{overdue} days overdue, no new edition found"
        )
        conn.execute(
            text(
                """
                INSERT INTO drops (entity_type, entity_id, reason, note, dropped_by)
                VALUES ('series', :series_id, 'Lapsed (auto)', :note, 'Study Radar (auto)')
                """
            ),
            {"series_id": row["series_id"], "note": note},
        )
        created += 1
    return created
