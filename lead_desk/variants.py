"""A/B assignment and result counts. Pure functions, no database.

Assignment walks each contact group in Outreach queue order and alternates
A, B, A, B. A letter already stored is locked and is never replaced.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import text

GROUP_SEQUENCE = ("A", "B", "C", "D", "Context", "")
VARIANT_LABELS = {
    "A": "A: statement opener",
    "B": "B: question opener",
    "edited": "Edited",
    "All": "All",
}
REPLY_OUTCOMES = ("none", "reply", "yes", "not now", "negative")
REPLIED = {"reply", "yes", "not now", "negative"}


def version_order(assigned: str | None) -> tuple[str, str]:
    """Assigned version first, then the other one."""
    if assigned == "B":
        return ("B", "A")
    return ("A", "B")


def detect_variant_sent(
    text: str | None,
    dm_a: str | None,
    dm_b: str | None,
    assigned: str | None,
    selected: str | None = None,
) -> str:
    """A or B when the sent text matches that draft, otherwise edited.

    If both drafts are the same text, keep the version the user selected.
    """
    sent = (text or "").strip()
    a_text = (dm_a or "").strip()
    b_text = (dm_b or "").strip()
    match_a = bool(a_text) and sent == a_text
    match_b = bool(b_text) and sent == b_text
    if match_a and match_b:
        if selected in {"A", "B"}:
            return selected
        if assigned in {"A", "B"}:
            return assigned
        return "A"
    if match_a:
        return "A"
    if match_b:
        return "B"
    return "edited"


def planned_assignments(cards: list[dict], existing: dict[tuple, str]) -> list[dict]:
    """New variant rows only. existing maps (company_id, name_key, series_id) to A or B."""
    grouped: dict[str, list[dict]] = {}
    for card in cards:
        drafts = card.get("weevr_drafts") or []
        if not drafts:
            continue
        group = card.get("contact_group") or ""
        grouped.setdefault(group, []).append(card)
    planned = []
    for group in GROUP_SEQUENCE:
        for index, card in enumerate(grouped.get(group, [])):
            letter = "A" if index % 2 == 0 else "B"
            for draft in card["weevr_drafts"]:
                key = (card.get("company_id"), card.get("name_key"), draft.get("series_id"))
                if existing.get(key) in {"A", "B"}:
                    continue
                planned.append(
                    {
                        "company_id": card.get("company_id"),
                        "name_key": card.get("name_key"),
                        "person_name": card.get("name") or "",
                        "series_id": draft.get("series_id"),
                        "opp_id": draft.get("opp_id"),
                        "variant_assigned": letter,
                        "contact_group": group,
                    }
                )
    return planned


def assigned_text(dm_a: str | None, dm_b: str | None, letter: str | None) -> str:
    if letter == "B":
        return dm_b or ""
    return dm_a or ""


def summarize_results(rows: list[dict]) -> dict:
    """Pooled totals and the same counts split by contact group.

    A row counts as sent when sent is true. Replies are any outcome other
    than none. Yes and Negative are those two outcomes.
    """

    def bucket(items: list[dict]) -> dict:
        sent = [row for row in items if row.get("sent")]
        replies = [row for row in sent if (row.get("reply_outcome") or "none") in REPLIED]
        yes = sum(1 for row in sent if row.get("reply_outcome") == "yes")
        negative = sum(1 for row in sent if row.get("reply_outcome") == "negative")
        rate = round(100 * len(replies) / len(sent)) if sent else None
        return {
            "sent": len(sent),
            "replies": len(replies),
            "reply_rate": rate,
            "yes": yes,
            "negative": negative,
        }

    def by_variant(items: list[dict]) -> list[dict]:
        table = []
        for letter in ("A", "B", "edited"):
            subset = [row for row in items if row.get("variant") == letter]
            if letter == "edited" and not subset:
                continue
            table.append({"variant": letter, **bucket(subset)})
        table.append({"variant": "All", **bucket(items)})
        return table

    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row.get("contact_group") or "", []).append(row)
    by_group = []
    for group in GROUP_SEQUENCE:
        if group not in groups:
            continue
        by_group.append({"group": group or "Unclassified", "rows": by_variant(groups[group])})
    return {"pooled": by_variant(rows), "by_group": by_group}


def draft_was_sent(draft: dict, li_sent_at, draft_count: int) -> bool:
    """A series counts as sent when that series recorded the text.

    A LinkedIn timestamp with no variant row still counts when the person
    has only one Weevr draft. It does not mark every other series sent.
    """
    if draft.get("variant_sent") or (draft.get("draft_text_sent") or "").strip():
        return True
    return bool(li_sent_at) and draft_count == 1


def existing_assignments(rows: list[dict]) -> dict[tuple, str]:
    found = {}
    for row in rows or []:
        letter = row.get("variant_assigned")
        if letter not in {"A", "B"}:
            continue
        found[(row.get("company_id"), row.get("name_key"), row.get("series_id"))] = letter
    return found


def variant_for(rows: list[dict], company_id, name_key, series_id) -> dict | None:
    for row in rows or []:
        if (
            row.get("company_id") == company_id
            and row.get("name_key") == name_key
            and row.get("series_id") == series_id
        ):
            return row
    return None


def save_assignments(conn, user: dict, planned: list[dict]) -> int:
    """Insert locked letters. Existing rows are left untouched."""
    from lead_desk.actions import audit

    saved = 0
    for row in planned:
        inserted = conn.execute(
            text(
                """
                INSERT INTO outreach_variant (
                    company_id, name_key, series_id, opp_id, variant_assigned, updated_by
                )
                VALUES (
                    :company_id, :name_key, :series_id, :opp_id, :variant_assigned, :updated_by
                )
                ON CONFLICT (company_id, name_key, series_id) DO NOTHING
                RETURNING company_id
                """
            ),
            {
                "company_id": row["company_id"],
                "name_key": row["name_key"],
                "series_id": row["series_id"],
                "opp_id": row.get("opp_id"),
                "variant_assigned": row["variant_assigned"],
                "updated_by": user.get("name"),
            },
        ).first()
        if not inserted:
            continue
        saved += 1
        audit(
            conn,
            user,
            entity_type="outreach_variant",
            entity_id=f"{row['company_id']}:{row['name_key']}:{row['series_id']}",
            field="variant_assigned",
            old=None,
            new=row["variant_assigned"],
            series_id=row.get("series_id"),
        )
    return saved


def choose_variant(
    conn,
    user: dict,
    *,
    company_id: int,
    name_key: str,
    series_id: int,
    opp_id: int | None,
    choice: str,
    assigned: str | None,
) -> str:
    """Record the version to send. variant_assigned stays as it was."""
    from lead_desk.actions import audit

    if choice not in {"A", "B"}:
        raise ValueError("Choose A or B")
    current = _variant_row(conn, company_id, name_key, series_id)
    previous = None
    if current:
        previous = current.get("variant_choice") or current.get("variant_assigned")
    if previous not in {"A", "B"}:
        previous = assigned if assigned in {"A", "B"} else None
    if previous == choice and current and current.get("variant_choice") == choice:
        return choice
    conn.execute(
        text(
            """
            INSERT INTO outreach_variant (
                company_id, name_key, series_id, opp_id, variant_assigned, variant_choice, updated_by
            )
            VALUES (
                :company_id, :name_key, :series_id, :opp_id, :variant_assigned, :variant_choice, :updated_by
            )
            ON CONFLICT (company_id, name_key, series_id) DO UPDATE SET
                opp_id = COALESCE(EXCLUDED.opp_id, outreach_variant.opp_id),
                variant_choice = EXCLUDED.variant_choice,
                updated_by = EXCLUDED.updated_by,
                updated_at = now()
            """
        ),
        {
            "company_id": company_id,
            "name_key": name_key,
            "series_id": series_id,
            "opp_id": opp_id,
            "variant_assigned": assigned if assigned in {"A", "B"} else None,
            "variant_choice": choice,
            "updated_by": user.get("name"),
        },
    )
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=f"{company_id}:{name_key}:{series_id}",
        field="variant_choice",
        old=previous,
        new=choice,
        series_id=series_id,
    )
    return choice


def mark_variant_sent(
    conn,
    user: dict,
    *,
    company_id: int,
    name_key: str,
    person_name: str,
    series_id: int,
    opp_id: int | None,
    text_sent: str,
    dm_a: str | None,
    dm_b: str | None,
    assigned: str | None,
    business: str,
    hook_series_id: int | None,
    chosen_contact_id: int | None,
    company_name: str | None,
    today: date | None = None,
    selected: str | None = None,
) -> dict:
    """Record the text that went out. Sent time stays on outreach.li_sent_at."""
    from lead_desk.actions import apply_outreach_touch, audit, get_outreach

    kind = detect_variant_sent(text_sent, dm_a, dm_b, assigned, selected)
    current = _variant_row(conn, company_id, name_key, series_id)
    conn.execute(
        text(
            """
            INSERT INTO outreach_variant (
                company_id, name_key, series_id, opp_id, variant_assigned,
                variant_sent, draft_text_sent, updated_by
            )
            VALUES (
                :company_id, :name_key, :series_id, :opp_id, :variant_assigned,
                :variant_sent, :draft_text_sent, :updated_by
            )
            ON CONFLICT (company_id, name_key, series_id) DO UPDATE SET
                opp_id = COALESCE(EXCLUDED.opp_id, outreach_variant.opp_id),
                variant_assigned = COALESCE(outreach_variant.variant_assigned, EXCLUDED.variant_assigned),
                variant_sent = EXCLUDED.variant_sent,
                draft_text_sent = EXCLUDED.draft_text_sent,
                updated_by = EXCLUDED.updated_by,
                updated_at = now()
            """
        ),
        {
            "company_id": company_id,
            "name_key": name_key,
            "series_id": series_id,
            "opp_id": opp_id,
            "variant_assigned": assigned if assigned in {"A", "B"} else None,
            "variant_sent": kind,
            "draft_text_sent": text_sent,
            "updated_by": user.get("name"),
        },
    )
    entity = f"{company_id}:{name_key}:{series_id}"
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=entity,
        field="variant_sent",
        old=(current or {}).get("variant_sent"),
        new=kind,
        series_id=series_id,
    )
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=entity,
        field="draft_text_sent",
        old=(current or {}).get("draft_text_sent"),
        new=text_sent,
        series_id=series_id,
    )
    outreach = get_outreach(conn, company_id, person_name)
    if int(outreach.get("contact_stage") or 0) == 0:
        apply_outreach_touch(
            conn,
            user,
            "linkedin_sent",
            company_id=company_id,
            person_name=person_name,
            chosen_contact_id=chosen_contact_id,
            fallback_contact_id=None,
            series_ids=[series_id],
            hook_series_id=hook_series_id,
            company_name=company_name,
            business=business,
            today=today,
        )
    elif outreach.get("li_sent_at") is None:
        conn.execute(
            text(
                """
                INSERT INTO outreach (company_id, name_key, person_name, li_sent_at, updated_by)
                VALUES (:company_id, :name_key, :person_name, now(), :updated_by)
                ON CONFLICT (company_id, name_key) DO UPDATE SET
                    li_sent_at = COALESCE(outreach.li_sent_at, now()),
                    updated_at = now()
                """
            ),
            {
                "company_id": company_id,
                "name_key": name_key,
                "person_name": person_name,
                "updated_by": user.get("name"),
            },
        )
    return {"variant_sent": kind, "draft_text_sent": text_sent}


def set_reply_outcome(
    conn,
    user: dict,
    *,
    company_id: int,
    name_key: str,
    series_id: int,
    reply_outcome: str,
    reply_at: date | None,
) -> None:
    from lead_desk.actions import audit

    if reply_outcome not in REPLY_OUTCOMES:
        raise ValueError(f"Unknown reply outcome {reply_outcome}")
    current = _variant_row(conn, company_id, name_key, series_id)
    if current is None:
        return
    conn.execute(
        text(
            """
            UPDATE outreach_variant SET
                reply_outcome = :reply_outcome,
                reply_at = :reply_at,
                updated_by = :updated_by,
                updated_at = now()
            WHERE company_id = :company_id AND name_key = :name_key AND series_id = :series_id
            """
        ),
        {
            "reply_outcome": reply_outcome,
            "reply_at": reply_at,
            "updated_by": user.get("name"),
            "company_id": company_id,
            "name_key": name_key,
            "series_id": series_id,
        },
    )
    entity = f"{company_id}:{name_key}:{series_id}"
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=entity,
        field="reply_outcome",
        old=current.get("reply_outcome"),
        new=reply_outcome,
        series_id=series_id,
    )
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=entity,
        field="reply_at",
        old=current.get("reply_at"),
        new=reply_at,
        series_id=series_id,
    )


def mark_link_sent(conn, user: dict, *, company_id: int, name_key: str, series_id: int) -> None:
    from lead_desk.actions import audit

    current = _variant_row(conn, company_id, name_key, series_id)
    if current is None or current.get("link_sent_at") is not None:
        return
    conn.execute(
        text(
            """
            UPDATE outreach_variant SET
                link_sent_at = now(),
                updated_by = :updated_by,
                updated_at = now()
            WHERE company_id = :company_id AND name_key = :name_key AND series_id = :series_id
            """
        ),
        {
            "updated_by": user.get("name"),
            "company_id": company_id,
            "name_key": name_key,
            "series_id": series_id,
        },
    )
    audit(
        conn,
        user,
        entity_type="outreach_variant",
        entity_id=f"{company_id}:{name_key}:{series_id}",
        field="link_sent_at",
        old=None,
        new=datetime.now(timezone.utc),
        series_id=series_id,
    )


def _variant_row(conn, company_id: int, name_key: str, series_id: int) -> dict | None:
    row = conn.execute(
        text(
            """
            SELECT variant_assigned, variant_choice, variant_sent, draft_text_sent,
                   reply_outcome, reply_at, link_sent_at
            FROM outreach_variant
            WHERE company_id = :company_id AND name_key = :name_key AND series_id = :series_id
            """
        ),
        {"company_id": company_id, "name_key": name_key, "series_id": series_id},
    ).mappings().first()
    return dict(row) if row else None
