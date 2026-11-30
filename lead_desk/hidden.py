"""Who is hidden from Prospects. Reads and writes only hidden_people."""

from __future__ import annotations

from sqlalchemy import text


def hidden_rows(conn) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute(
            text(
                """
                SELECT hidden_id, person_key, person_id, name, company, hidden_by, hidden_at
                FROM hidden_people
                WHERE active
                ORDER BY hidden_at DESC, hidden_id DESC
                """
            )
        ).mappings()
    ]


def hidden_keys(conn) -> set[str]:
    return {row["person_key"] for row in hidden_rows(conn)}


def hide_person(conn, row: dict, by: str) -> None:
    key = row.get("person_key") or ""
    if not key:
        return
    existing = conn.execute(
        text(
            """
            SELECT hidden_id FROM hidden_people
            WHERE person_key = :person_key AND active
            """
        ),
        {"person_key": key},
    ).first()
    if existing:
        return
    conn.execute(
        text(
            """
            INSERT INTO hidden_people (person_key, person_id, name, company, hidden_by)
            VALUES (:person_key, :person_id, :name, :company, :hidden_by)
            """
        ),
        {
            "person_key": key,
            "person_id": row.get("person_id"),
            "name": row.get("name") or "",
            "company": row.get("company") or "",
            "hidden_by": by or "",
        },
    )


def unhide_person(conn, person_key: str) -> None:
    conn.execute(
        text(
            """
            UPDATE hidden_people
            SET active = FALSE
            WHERE person_key = :person_key AND active
            """
        ),
        {"person_key": person_key},
    )
