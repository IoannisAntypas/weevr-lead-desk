"""Human edits. Every change is committed by the caller and written to audit_log."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import text

from lead_desk.logic import STAGES, format_date, parse_date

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


def materialize_auto_lapses(conn, today: date | None = None) -> int:
    """Archive series whose next edition is more than six months overdue.

    A series that was restored is left alone, because a drop row already exists.
    """
    today = today or date.today()
    cutoff = today - timedelta(days=180)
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
