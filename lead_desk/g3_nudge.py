"""Weekday nudge text and the Sunday draft summary.

Nothing here sends, schedules, or reads the people table.
"""

from __future__ import annotations

from datetime import date

from lead_desk.g2_engine import Desk
from lead_desk.g3_logic import counts


def nudge_line(*, to_send: int, replies: int, overdue: int, link: str = "") -> str:
    """One line, for example 'Today: 3 to send, 1 reply, 1 overdue'."""
    text = f"Today: {to_send} to send, {replies} reply, {overdue} overdue"
    if link:
        return f"{text} {link}"
    return text


def nudge_for(desk: Desk, user_name: str, on: date, link: str = "") -> str:
    """Preview text only. Callers must not schedule or send it."""
    found = counts(desk, user_name, on)
    return nudge_line(to_send=found["due"], replies=found["replies"], overdue=found["overdue"], link=link)


def sunday_summary(candidates: list[dict]) -> str:
    """Five lines about a list the caller already chose.

    This does not pick rows from the people table and does not send.
    """
    picked = list(candidates)[:10]
    names = ", ".join(str(item.get("name") or "Unnamed test") for item in picked) or "none"
    lines = [
        f"Next week: {len(picked)} from the contact-now list that was passed in.",
        f"Names: {names}.",
        "Drafts: not requested. Nothing is written to a batch.",
        "No people-table rows were read.",
        "Not sent.",
    ]
    return "\n".join(lines)
