"""Outreach queue: one card per working-level person, not per series."""

from __future__ import annotations

from datetime import date

from lead_desk.location import bucket_matches, location_label, person_location
from lead_desk.logic import (
    format_date,
    group_label,
    normalize_group,
    person_key,
    person_name_key,
    pick_fallback,
    sample_text,
    stage_index,
    stage_label,
    step_is_overdue,
)
from lead_desk.model import how_often

WORKING_GROUPS = {"A", "B", "C", "D"}


def _working(person: dict) -> bool:
    group = normalize_group(person.get("contact_group"))
    if group not in WORKING_GROUPS:
        return False
    return (person.get("status") or "").lower() not in {"former", "moved"}


def _active_series(lead: dict) -> bool:
    if lead.get("archived"):
        return False
    return (lead.get("status") or "").lower() != "below threshold"


def _urgency_key(lead: dict) -> tuple:
    days = (lead.get("urgency") or {}).get("days")
    return (days is None, days if days is not None else 0, lead.get("series_id") or 0)


def _note(lead: dict, business: str, person_ids: set[int]) -> str:
    opportunity = (lead.get("opportunities") or {}).get(business) or {}
    text = (opportunity.get("linkedin_note") or "").strip()
    if not text:
        return ""
    owner = opportunity.get("person_id")
    if owner is not None and owner not in person_ids:
        return ""
    return text


def _why(person: dict, series_count: int) -> str:
    parts = [f"Group {group_label(person.get('contact_group'))}"]
    budget = (person.get("budget_holder") or "").strip()
    if budget:
        parts.append(f"budget holder {budget}")
    status = (person.get("status") or "").strip()
    if status and status.lower() != "current":
        parts.append(status)
    if (person.get("linkedin_url") or "").strip():
        parts.append("has LinkedIn")
    sentence = ", ".join(parts)
    if series_count > 1:
        extra = series_count - 1
        sentence += f". Also on {extra} other series, so one touch covers them"
    return sentence


def _fallback_label(person: dict | None) -> str:
    if not person:
        return ""
    title = (person.get("title") or "").strip()
    group = group_label(person.get("contact_group"))
    label = person.get("name") or ""
    if title:
        label = f"{label}, {title}"
    firm = person.get("company_name") or ""
    if firm:
        label = f"{label}, {firm}"
    if group:
        label = f"{label} ({group})"
    return label


def _hook_text(lead: dict) -> str:
    study = lead.get("study") or {}
    edition = format_date(study.get("p_date"), study.get("date_precision"))
    sample = sample_text(study) if study else "not stated"
    finding = (study.get("key_finding") or "").strip() or "No finding recorded."
    when = f" ({edition})" if edition else ""
    return f"{lead.get('name') or 'Series'}{when}: sample {sample}. {finding}"


def _window_text(lead: dict) -> str:
    often = how_often(lead)
    nxt = format_date(lead.get("next_p"), lead.get("next_p_precision"))
    if often and nxt:
        return f"{often}. Next edition expected {nxt}."
    if nxt:
        return f"Next edition expected {nxt}."
    return often or "No window recorded."


def _outreach_index(rows: list[dict]) -> dict[tuple, dict]:
    found = {}
    for row in rows or []:
        key = (row.get("company_id"), row.get("name_key") or person_name_key(row.get("person_name")))
        found[key] = row
    return found


def _sort_key(card: dict, today: date) -> tuple:
    snooze = card.get("snooze_until")
    snoozed = snooze is not None and today <= snooze
    days = card.get("urgency_days")
    days_key = days if days is not None else 10**9
    if snoozed:
        return (1, snooze.toordinal(), days_key, card.get("name") or "")
    when = card.get("next_action_at")
    if when is not None:
        return (0, when.toordinal(), days_key, card.get("name") or "")
    return (0, 10**8 + days_key, days_key, card.get("name") or "")


def build_queue(model: dict, business: str) -> dict:
    """Cards for every working-level person, plus series that still need one."""
    today = model.get("today") or date.today()
    locks = model.get("locks") or {}
    saved = _outreach_index(model.get("outreach") or [])
    grouped: dict[tuple, list[tuple[dict, dict]]] = {}
    needs = []
    for lead in model.get("leads") or []:
        if lead.get("archived"):
            continue
        members = [person for person in lead.get("people") or [] if _working(person)]
        if _active_series(lead) and not members:
            needs.append(lead)
        for person in members:
            if not person_name_key(person.get("name")):
                continue
            grouped.setdefault(person_key(person.get("name"), person.get("company_id")), []).append((lead, person))

    cards = []
    for key, entries in grouped.items():
        covered = [(lead, person) for lead, person in entries if not lead.get("archived")]
        active = [(lead, person) for lead, person in covered if _active_series(lead)]
        if not active:
            continue
        active.sort(key=lambda item: _urgency_key(item[0]))
        hook_lead, hook_person = active[0]
        person_ids = {person.get("person_id") for _lead, person in covered if person.get("person_id") is not None}
        fallback = None
        for lead, _person in active:
            fallback = pick_fallback(lead.get("people") or [], business, hook_person, locks)
            if fallback:
                break
        record = saved.get((hook_person.get("company_id"), person_name_key(hook_person.get("name")))) or {}
        edit = record.get("linkedin_draft_edit") if record else None
        radar = ""
        note_lead = None
        drafted_leads = [
            lead
            for lead, _person in covered
            if not lead.get("archived")
            and (
                (((lead.get("opportunities") or {}).get(business) or {}).get("dm_a") or "").strip()
                or (((lead.get("opportunities") or {}).get(business) or {}).get("dm_b") or "").strip()
            )
        ]
        note_order = drafted_leads or [lead for lead, _person in [active[0], *active[1:]]]
        for lead in note_order:
            radar = _note(lead, business, person_ids)
            if not radar:
                opportunity = (lead.get("opportunities") or {}).get(business) or {}
                radar = (opportunity.get("dm_a") or "").strip()
            if radar:
                note_lead = lead
                break
        note_fields = _draft_record(note_lead, (note_lead.get("opportunities") or {}).get(business) or {}) if note_lead else {}
        if edit is not None:
            draft = edit
            source = "edit"
        elif radar:
            draft = radar
            source = "radar"
        else:
            draft = ""
            source = "none"
        study = hook_lead.get("study") or {}
        pipeline = (hook_lead.get("pipeline") or {}).get(business) or {}
        drafts = _weevr_drafts(covered)
        also = [lead.get("name") or "" for lead, _person in active[1:]]
        quiet = [lead.get("name") or "" for lead, _person in covered if not _active_series(lead)]
        location = person_location(hook_person, [person for _lead, person in covered])
        cards.append(
            {
                "key": f"{key[1]}:{key[0]}",
                "company_id": hook_person.get("company_id"),
                "name_key": person_name_key(hook_person.get("name")),
                "name": hook_person.get("name") or "",
                "firm": hook_lead.get("company") or hook_person.get("company_name") or "",
                "title": hook_person.get("title") or "",
                "why": _why(hook_person, len(active)),
                "fallback": fallback,
                "fallback_label": _fallback_label(fallback),
                "status": hook_person.get("status") or "",
                "linkedin_url": next(
                    (
                        person.get("linkedin_url")
                        for _lead, person in covered
                        if (person.get("linkedin_url") or "").strip()
                    ),
                    hook_person.get("linkedin_url") or "",
                ),
                "hook_series_id": hook_lead.get("series_id"),
                "hook_series": hook_lead.get("name") or "",
                "hook_text": _hook_text(hook_lead),
                "note_study_line": compact_hook(
                    {
                        "finding": note_fields.get("finding"),
                        "sample_label": note_fields.get("sample_label"),
                        "hook_series": note_fields.get("series"),
                        "edition": note_fields.get("edition"),
                        "due_label": note_fields.get("due_label"),
                    }
                )
                if note_lead
                else "",
                "finding": (study.get("key_finding") or "").strip(),
                "sample_label": sample_text(study) if study else "",
                "edition": format_date(study.get("p_date"), study.get("date_precision")),
                "due_label": format_date(hook_lead.get("next_p"), hook_lead.get("next_p_precision")),
                "window_text": _window_text(hook_lead),
                "also_on": [name for name in also + quiet if name],
                "series_ids": [lead.get("series_id") for lead, _person in covered if lead.get("series_id") is not None],
                "person_ids": sorted(person_ids),
                "chosen_contact_id": hook_person.get("person_id"),
                "fallback_contact_id": fallback.get("person_id") if fallback else None,
                "stage": stage_index(record.get("contact_stage") if record else 0),
                "draft": draft or "",
                "draft_source": source,
                "radar_note": radar,
                "next_action": record.get("next_action"),
                "next_action_at": record.get("next_action_at"),
                "snooze_until": record.get("snooze_until"),
                "li_sent_at": record.get("li_sent_at"),
                "last_touch_at": record.get("last_touch_at"),
                "lock_until": locks.get(key),
                "tier_label": hook_lead.get("tier_label") or "",
                "owner": pipeline.get("owner"),
                "urgency_days": (hook_lead.get("urgency") or {}).get("days"),
                "urgency_label": (hook_lead.get("urgency") or {}).get("label") or "",
                "company_name": hook_lead.get("company") or "",
                "contact_group": normalize_group(hook_person.get("contact_group")),
                "location": location,
                "location_bucket": (location or {}).get("location_bucket"),
                "location_label": location_label(location),
                "weevr_drafts": drafts,
                "do_not_send": any(is_do_not_send(item.get("draft_notes")) for item in drafts),
            }
        )
    cards.sort(key=lambda card: _sort_key(card, today))
    needs.sort(key=_urgency_key)
    return {"cards": cards, "needs_contact": needs, "today": today}


def _study_sort_key(study: dict) -> tuple:
    raw = study.get("p_date") or ""
    if hasattr(raw, "isoformat"):
        raw = raw.isoformat()
    return (str(raw), study.get("study_id") or 0)


def latest_study(lead: dict) -> dict:
    """The edition with the latest publication date. Ties use the higher id."""
    rows = [row for row in (lead.get("studies") or []) if isinstance(row, dict)]
    if rows:
        return sorted(rows, key=_study_sort_key)[-1]
    study = lead.get("study") or {}
    return study if isinstance(study, dict) else {}


def _draft_record(lead: dict, opportunity: dict) -> dict:
    """Study, sample, finding, and edition from this opportunity's series only."""
    study = latest_study(lead)
    return {
        "series_id": lead.get("series_id"),
        "series": lead.get("name") or "",
        "opp_id": opportunity.get("opp_id"),
        "dm_a": opportunity.get("dm_a") or "",
        "dm_b": opportunity.get("dm_b") or "",
        "linkedin_note": opportunity.get("linkedin_note") or "",
        "draft_notes": opportunity.get("draft_notes") or "",
        "finding": (study.get("key_finding") or "").strip(),
        "sample_label": sample_text(study) if study else "",
        "edition": format_date(study.get("p_date"), study.get("date_precision")),
        "due_label": format_date(lead.get("next_p"), lead.get("next_p_precision")),
    }


def dm_display_text(value) -> str:
    """The full draft, paragraph breaks included.

    Nothing under 1,500 characters is cut. Longer drafts stay whole too.
    """
    if value is None:
        return ""
    return str(value)


def draft_blocks(card: dict) -> list[dict]:
    """One block per drafted opportunity. The study line never comes from another opp."""
    blocks = []
    for draft in card.get("weevr_drafts") or []:
        blocks.append(
            {
                "opp_id": draft.get("opp_id"),
                "series_id": draft.get("series_id"),
                "series": draft.get("series") or "",
                "study_line": compact_hook(
                    {
                        "finding": draft.get("finding"),
                        "sample_label": draft.get("sample_label"),
                        "hook_series": draft.get("series"),
                        "edition": draft.get("edition"),
                        "due_label": draft.get("due_label"),
                    }
                ),
                "dm_a": dm_display_text(draft.get("dm_a")),
                "dm_b": dm_display_text(draft.get("dm_b")),
                "linkedin_note": dm_display_text(draft.get("linkedin_note")),
                "draft_notes": dm_display_text(draft.get("draft_notes")),
                "variant_assigned": draft.get("variant_assigned"),
                "variant_choice": draft.get("variant_choice"),
                "variant_sent": draft.get("variant_sent"),
                "draft_text_sent": draft.get("draft_text_sent"),
                "reply_outcome": draft.get("reply_outcome"),
                "reply_at": draft.get("reply_at"),
                "link_sent_at": draft.get("link_sent_at"),
            }
        )
    return blocks


def is_do_not_send(notes: str | None) -> bool:
    """True when a machine note says not to send. Match is case-insensitive."""
    text = (notes or "").casefold()
    return "do not send" in text or "do-not-send" in text


def _weevr_drafts(entries: list[tuple[dict, dict]]) -> list[dict]:
    """Weevr opportunities that already have a statement opener or a question opener."""
    drafts = []
    seen = set()
    for lead, _person in entries:
        if lead.get("archived"):
            continue
        opportunity = (lead.get("opportunities") or {}).get("Weevr") or {}
        if not ((opportunity.get("dm_a") or "").strip() or (opportunity.get("dm_b") or "").strip()):
            continue
        series_id = lead.get("series_id")
        if series_id in seen:
            continue
        seen.add(series_id)
        drafts.append(_draft_record(lead, opportunity))
    return drafts


def is_snoozed(card: dict, today: date) -> bool:
    until = card.get("snooze_until")
    return until is not None and today <= until


def followups_due(cards: list[dict], today: date) -> list[dict]:
    due = []
    for card in cards:
        when = card.get("next_action_at")
        if when is None or is_snoozed(card, today):
            continue
        if when <= today:
            due.append(card)
    return due


def filter_cards(
    cards: list[dict],
    *,
    firm: str = "All",
    tier: str = "All",
    stage: str = "All",
    owner: str = "All",
    query: str = "",
    location="All",
) -> list[dict]:
    needle = query.strip().lower()
    chosen = []
    for card in cards:
        if firm != "All" and card.get("firm") != firm:
            continue
        if tier != "All" and card.get("tier_label") != tier:
            continue
        if stage != "All" and str(card.get("stage")) != str(stage):
            continue
        card_owner = card.get("owner") or ""
        if owner == "Unassigned" and card_owner:
            continue
        if owner not in {"All", "Unassigned"} and card_owner != owner:
            continue
        if not bucket_matches(card.get("location_bucket"), location):
            continue
        if needle:
            hay = " ".join(
                [
                    card.get("name") or "",
                    card.get("firm") or "",
                    card.get("title") or "",
                    card.get("hook_series") or "",
                    card.get("hook_text") or "",
                    card.get("next_action") or "",
                    " ".join(card.get("also_on") or []),
                ]
            ).lower()
            if needle not in hay:
                continue
        chosen.append(card)
    return chosen


def next_step_text(card: dict) -> str:
    action = card.get("next_action") or "Reach out"
    when = card.get("next_action_at")
    if when:
        return f"{action}, {format_date(when)}"
    return action


def next_step_line(card: dict, today: date) -> str:
    text = next_step_text(card)
    if step_is_overdue(card.get("next_action_at"), today):
        return f"{text} · Overdue"
    return text


# The button that matches the stage the person is on now. Later clicks still exist;
# this is only which one is drawn as the primary action.
_STAGE_ACTIONS = (
    (0, "linkedin_sent", "Mark as Reached out", "LinkedIn sent"),
    (1, "connected", "Mark as Connected", "Invite accepted"),
    (2, "followed_up", "Mark as Followed up", "Second touch sent"),
    (3, "replied", "Mark as Replied", "They replied"),
    (4, "meeting", "Mark as Meeting", "Call booked"),
)

COMPACT_RESEARCH_COLUMNS = (
    "Company",
    "Series",
    "Contact",
    "Location",
    "Contact stage",
    "Pipeline",
    "Next expected",
    "Tier",
)


def primary_action(stage: int) -> tuple[str, str, str] | None:
    """Touch id, button label, and help text. None once they are at Meeting."""
    index = stage_index(stage)
    for at, touch, label, hint in _STAGE_ACTIONS:
        if at == index:
            return touch, label, hint
    return None


def other_actions(stage: int) -> list[tuple[str, str, str]]:
    current = primary_action(stage)
    current_id = current[0] if current else None
    return [(touch, label, hint) for _at, touch, label, hint in _STAGE_ACTIONS if touch != current_id]


def _sample_bit(sample: str) -> str:
    head = (sample or "").split(" · ")[0].strip()
    if not head or head == "not stated":
        return ""
    if head.lower().startswith("n="):
        return head
    return f"n={head}"


def compact_hook(card: dict) -> str:
    """One hook line. The series name is context, not the start of the sentence."""
    finding = (card.get("finding") or "").strip() or "No finding recorded."
    parts = []
    sample = _sample_bit(card.get("sample_label") or "")
    if sample:
        parts.append(sample)
    series = (card.get("hook_series") or "").strip()
    edition = (card.get("edition") or "").strip()
    if series and edition:
        parts.append(f"{series}, {edition}")
    elif series or edition:
        parts.append(series or edition)
    due = (card.get("due_label") or "").strip()
    if due:
        parts.append(f"due {due}")
    if not parts:
        return finding
    return f"{finding} ({', '.join(parts)})"


def row_label(card: dict, today: date | None = None) -> str:
    when = today or date.today()
    parts = []
    if card.get("do_not_send"):
        parts.append("Do not send")
    parts.extend(
        [
            card.get("name") or "Unnamed",
            card.get("firm") or "",
        ]
    )
    place = (card.get("location_label") or "").strip()
    if place:
        parts.append(place)
    parts.extend(
        [
            stage_label(card.get("stage")),
            next_step_line(card, when),
        ]
    )
    return " · ".join(parts)


def default_open_key(cards: list[dict]) -> str | None:
    """The queue is already sorted, so the first row is the next piece of work."""
    if not cards:
        return None
    return cards[0]["key"]
