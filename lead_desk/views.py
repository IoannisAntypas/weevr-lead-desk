"""The six desk views. Labels follow the approved mockup."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from lint import lint_draft
from lead_desk.actions import drop_entity, get_pipeline, log_contact, restore_entity, save_pipeline
from lead_desk.db import get_engine
from lead_desk.lint_badge import show_lint_badge
from lead_desk.exporting import csv_bytes, everything_sheets, lead_records, xlsx_bytes, zip_csv
from lead_desk.location import LOCATION_OPTIONS, join_locations, lead_buckets, location_label, matches_any_bucket
from lead_desk.logic import (
    BUSINESSES,
    GROUP_LABELS,
    REASONS,
    STAGES,
    format_date,
    group_label,
    is_author,
    linkedin_href,
    normalize_group,
    window_status_label,
    on_today_list,
    parse_date,
    sample_text,
    stage_label,
)
from lead_desk.model import filter_leads, how_often, live_leads
from lead_desk.queue import COMPACT_RESEARCH_COLUMNS
from lead_desk.queries import audit_for_series, recent_audit

EDIT_FIELDS = ("stage", "owner", "notes", "contacted", "replied", "meeting", "outcome")


def _user() -> dict:
    return st.session_state["user"]


def _owners() -> list[str]:
    names = []
    for user in st.session_state.get("users") or []:
        if user.get("name") and user["name"] not in names:
            names.append(user["name"])
    return names


def _clear_editor(series_id: int, business: str) -> None:
    prefix = f"edit-{series_id}-{business}"
    for suffix in EDIT_FIELDS:
        st.session_state.pop(f"{prefix}-{suffix}", None)


def _init(key: str, value) -> str:
    if key not in st.session_state:
        st.session_state[key] = value
    return key


def _selected_rows(event) -> list[int]:
    selection = getattr(event, "selection", None)
    if selection is None:
        return []
    rows = selection.get("rows") if isinstance(selection, dict) else getattr(selection, "rows", None)
    return list(rows or [])


@st.dialog("Drop to Archive")
def drop_dialog(entity_type: str, entity_id: int, label: str):
    st.write(label)
    st.caption("Nothing is deleted. Restore puts the item back with the same stage, owner, notes, and dates.")
    reason = st.selectbox("Reason", REASONS)
    note = st.text_input("Note (optional)", placeholder="For example, they run research in-house")
    if st.button("Drop to Archive", type="primary"):
        try:
            with get_engine().begin() as conn:
                drop_entity(
                    conn,
                    _user(),
                    entity_type=entity_type,
                    entity_id=entity_id,
                    reason=reason,
                    note=note,
                )
        except ValueError as exc:
            st.error(str(exc))
            return
        if entity_type == "series" and st.session_state.get("selected_series_id") == entity_id:
            st.session_state.selected_series_id = None
        st.rerun()


def _save_editor(series_id: int, business: str, updates: dict) -> None:
    with get_engine().begin() as conn:
        changed = save_pipeline(conn, _user(), series_id, business, updates)
    if changed:
        st.rerun()


def pipeline_editor(lead: dict, business: str) -> None:
    current = lead["pipeline"][business]
    prefix = f"edit-{lead['series_id']}-{business}"
    stage = st.selectbox("Stage", STAGES, key=_init(f"{prefix}-stage", current["stage"]))
    options = ["Unassigned", *_owners()]
    current_owner = current["owner"] or "Unassigned"
    if current_owner not in options:
        options.append(current_owner)
    owner = st.selectbox("Owner", options, key=_init(f"{prefix}-owner", current_owner))
    notes = st.text_area("Notes", key=_init(f"{prefix}-notes", current["notes"] or ""), height=90)
    parsed_dates = {}
    invalid = False
    for label, suffix, field in (
        ("Contacted date", "contacted", "contacted_date"),
        ("Replied date", "replied", "replied_date"),
        ("Meeting date", "meeting", "meeting_date"),
    ):
        shown = current[field].isoformat() if current[field] else ""
        raw = st.text_input(label, key=_init(f"{prefix}-{suffix}", shown), placeholder="YYYY-MM-DD")
        text = (raw or "").strip()
        if not text:
            parsed_dates[field] = None
            continue
        try:
            parsed_dates[field] = parse_date(text)
        except ValueError:
            st.error(f"{label} uses the form YYYY-MM-DD.")
            invalid = True
    outcome = st.text_input("Outcome", key=_init(f"{prefix}-outcome", current["outcome"] or ""))
    if invalid:
        return
    _save_editor(
        lead["series_id"],
        business,
        {
            "stage": stage,
            "owner": None if owner == "Unassigned" else owner,
            "notes": notes,
            "contacted_date": parsed_dates["contacted_date"],
            "replied_date": parsed_dates["replied_date"],
            "meeting_date": parsed_dates["meeting_date"],
            "outcome": outcome,
        },
    )


def _mark(series_id: int, business: str, stage: str, contact: dict | None) -> None:
    from sqlalchemy import text

    today = date.today()
    with get_engine().begin() as conn:
        current = get_pipeline(conn, series_id, business)
        updates = {"stage": stage}
        if stage == "Contacted" and not current["contacted_date"]:
            updates["contacted_date"] = today
        save_pipeline(conn, _user(), series_id, business, updates)
        if stage == "Contacted" and contact:
            already = conn.execute(
                text(
                    """
                    SELECT 1 FROM contact_log
                    WHERE name = :name AND series_id = :series_id AND contact_date = :contact_date
                    """
                ),
                {"name": contact["name"], "series_id": series_id, "contact_date": today},
            ).first()
            if not already:
                log_contact(
                    conn,
                    _user(),
                    name=contact["name"],
                    contact_date=today,
                    business=business,
                    person_id=contact["person_id"],
                    series_id=series_id,
                    company_id=contact["company_id"],
                    company=contact.get("company_name"),
                    source="Lead Desk",
                )
    _clear_editor(series_id, business)


def _contact_line(person: dict | None, *, with_location: bool = True) -> str:
    if not person:
        return "No working-level contact yet"
    title = person.get("title") or ""
    group = group_label(person.get("contact_group"))
    moved = " · moved" if (person.get("status") or "").strip().casefold() == "moved" else ""
    place = location_label(person.get("location")) if with_location else ""
    return (
        f"{person['name']}"
        + (f" · {title}" if title else "")
        + (f" · {group}" if group else "")
        + moved
        + (f" · {place}" if place else "")
    )


def _person_markdown(person: dict) -> str:
    title = person.get("title") or ""
    author = " · author" if is_author(person) else ""
    moved = " · moved" if (person.get("status") or "").strip().casefold() == "moved" else ""
    label = person["name"] + (f" ({title})" if title else "") + author + moved
    href = linkedin_href(person.get("linkedin_url"))
    text = f"[{label}]({href})" if href else label
    place = location_label(person.get("location"))
    if place:
        text = f"{text} · {place}"
    return text


def render_detail(lead: dict, business: str, model: dict) -> None:
    st.subheader(f"{lead['company']} · {lead['name']}")
    close, drop = st.columns([1, 1])
    with close:
        if st.button("Close", key=f"close-{lead['series_id']}"):
            st.session_state.selected_series_id = None
            st.session_state.leads_generation = st.session_state.get("leads_generation", 0) + 1
            st.rerun()
    with drop:
        if st.button("Drop…", key=f"drop-{lead['series_id']}"):
            drop_dialog("series", lead["series_id"], f"{lead['company']} · {lead['name']}")
    study = lead["study"] or {}
    left, right = st.columns(2)
    with left:
        facts = [
            ("Tier", lead["tier_label"]),
            ("Practice / region", f"{lead['practice']} · {lead['region']}"),
            ("How often", how_often(lead) + (f" · repeatable: {lead['repeatable']}" if lead["repeatable"] else "")),
            ("Last edition", format_date(lead["last_p"], lead["last_p_precision"]) or "—"),
            ("Next expected", f"{format_date(lead['next_p'], lead['next_p_precision']) or '—'} · confidence {lead['confidence'] or '—'}"),
            ("Urgency", lead["urgency"]["label"]),
            ("Status", lead["status_label"]),
            ("New in 2026", "Yes" if lead["new_in_2026"] else "No"),
            ("New this run", "Yes" if lead["new_this_run"] else "No"),
            ("Sample", sample_text(study) if study else "not stated"),
            ("Key finding", study.get("key_finding") or "No finding recorded."),
            ("Edition of finding", format_date(study.get("p_date"), study.get("date_precision")) or "—"),
            ("Cuts missing", study.get("cuts_missing") or "none recorded"),
            ("Link", lead["landing_url"] or "—"),
        ]
        for label, value in facts:
            st.markdown(f"**{label}:** {value}")
    with right:
        st.markdown(f"**Pipeline · {business}**")
        pipeline_editor(lead, business)
        for label, biz in (("Weevr contact", "Weevr"), ("Arachne contact", "Arachne")):
            person = lead["contacts"][biz]
            st.markdown(f"**{label}:** {_contact_line(person)}")
            if person:
                stage = (lead.get("contact_stages") or {}).get(biz)
                if stage is not None:
                    st.markdown(f"**Contact stage:** {stage_label(stage)}")
                locked = model["locks"].get(((person["name"] or "").strip().casefold(), str(person["company_id"])))
                if locked:
                    st.warning(f"{person['name']} is locked until {format_date(locked)}.")
        grouped: dict[str, list] = {}
        for person in lead["people"]:
            grouped.setdefault(normalize_group(person.get("contact_group")), []).append(person)
        for group in ["A", "B", "C", "D", "Context", ""]:
            members = grouped.get(group) or []
            if not members:
                continue
            lines = "; ".join(_person_markdown(person) for person in members)
            st.markdown(f"**{GROUP_LABELS.get(group, group or 'Unclassified')}:** {lines}")
    draft = lead["opportunities"].get(business) or {}
    st.markdown(f"**Email draft · {business}**")
    if draft and (draft.get("email_subject") or draft.get("email_body") or draft.get("linkedin_note")):
        window = ""
        if draft.get("window_start") or draft.get("window_end"):
            window = (
                f"Window {format_date(draft.get('window_start'))} – {format_date(draft.get('window_end'))}"
                + (f" · {window_status_label(draft.get('radar_status'))}" if draft.get("radar_status") else "")
            )
            st.caption(window)
        subject = draft.get("email_subject") or ""
        email_body = draft.get("email_body") or ""
        note = draft.get("linkedin_note") or ""
        finding = (study.get("key_finding") or "").strip()
        if subject.strip() or email_body.strip():
            email_fields = {"channel": "email", "subject": subject, "body": email_body, "business": business}
            if finding:
                email_fields["key_finding"] = finding
            show_lint_badge(lint_draft(email_fields))
        st.text_input("Subject", value=subject, disabled=True, key=f"subj-{lead['series_id']}-{business}")
        st.text_area("Body", value=email_body, disabled=True, height=160, key=f"body-{lead['series_id']}-{business}")
        if note.strip():
            note_fields = {"channel": "connection note", "body": note, "business": business}
            if finding:
                note_fields["key_finding"] = finding
            show_lint_badge(lint_draft(note_fields))
        st.text_area("LinkedIn note", value=note, disabled=True, height=80, key=f"li-{lead['series_id']}-{business}")
    else:
        st.info("No draft yet. The drafter writes the subject, body, and LinkedIn note, and the next sync imports them.")
    contact = lead["contacts"].get(business)
    b1, b2, b3 = st.columns(3)
    with b1:
        if st.button("Mark contacted", type="primary", key=f"mark-c-{lead['series_id']}"):
            _mark(lead["series_id"], business, "Contacted", contact)
            st.rerun()
    with b2:
        if st.button("Mark replied", key=f"mark-r-{lead['series_id']}"):
            _mark(lead["series_id"], business, "Replied", None)
            st.rerun()
    with b3:
        if st.button("Not now", key=f"mark-n-{lead['series_id']}"):
            _mark(lead["series_id"], business, "Not now", None)
            st.rerun()
    editions = lead["studies"]
    if editions:
        labels = {}
        options = []
        for item in editions:
            archived = any(
                drop["active"] and drop["entity_type"] == "study" and drop["entity_id"] == item["study_id"]
                for drop in model["drops"]
            )
            text = f"{format_date(item.get('p_date'), item.get('date_precision'))} · {item.get('title') or 'Edition'}"
            if archived:
                text += " (archived)"
            labels[item["study_id"]] = text
            if not archived:
                options.append(item["study_id"])
        if options:
            chosen = st.selectbox(
                "Edition",
                options,
                format_func=lambda study_id: labels[study_id],
                key=f"edition-{lead['series_id']}",
            )
            if st.button("Drop this edition", key=f"drop-study-{lead['series_id']}"):
                drop_dialog("study", chosen, labels[chosen])
    with st.expander("Change history"):
        with get_engine().connect() as conn:
            history = audit_for_series(conn, lead["series_id"])
        if not history:
            st.caption("No edits yet.")
        else:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "When": row["changed_at"],
                            "Who": row["actor_name"] or row["actor_email"],
                            "Field": row["field"],
                            "Old": row["old_value"] or "",
                            "New": row["new_value"] or "",
                        }
                        for row in history
                    ]
                ),
                hide_index=True,
                width="stretch",
            )


def _stage_cell(lead: dict, business: str) -> str:
    contact = (lead.get("contacts") or {}).get(business)
    if not contact:
        return ""
    return stage_label((lead.get("contact_stages") or {}).get(business) or 0)


def _open(series_id: int) -> None:
    st.session_state.selected_series_id = series_id
    st.session_state.pending_nav = "Research"


def render_today(model: dict) -> None:
    leads = live_leads(model)
    def days(lead):
        return lead["urgency"]["days"]

    outreach = [lead for lead in leads if (lead.get("status") or "").lower() != "below threshold"]
    contact_now = sum(1 for lead in outreach if days(lead) is not None and 0 <= days(lead) <= 60)
    coming = sum(1 for lead in outreach if days(lead) is not None and 61 <= days(lead) <= 120)
    overdue = sum(1 for lead in outreach if days(lead) is not None and -180 <= days(lead) < 0)
    fresh = sum(1 for lead in outreach if lead["new_in_2026"])
    needs = sum(1 for lead in outreach if lead["contacts"]["Weevr"] is None)
    active_drops = [row for row in model["drops"] if row["active"]]
    n_auto = sum(1 for row in active_drops if row["reason"] == "Lapsed (auto)")
    metrics = [
        (str(contact_now), "Contact now", "Next edition in 0–60 days"),
        (str(coming), "Coming up", "Next edition in 61–120 days"),
        (str(overdue), "Overdue", "Expected date passed, under 6 months"),
        (str(fresh), "New in 2026", "Added in the 2026 sweeps"),
        (str(needs), "Needs a contact", "No working-level contact yet"),
        (str(len(active_drops)), "In Archive", f"{n_auto} lapsed (auto), {len(active_drops) - n_auto} dropped by Sales"),
    ]
    for start in (0, 3):
        columns = st.columns(3)
        for column, (value, label, detail) in zip(columns, metrics[start : start + 3]):
            column.metric(label, value, help=detail)
    st.caption(
        "Next expected edition within 60 days is contact now, and 61–120 days is coming up. "
        "Dropped leads and series auto-archived as lapsed are not shown. Below-threshold series stay on Research."
    )
    rows = [
        lead
        for lead in outreach
        if on_today_list(lead["next_p"], lead["tier"], model["today"])
    ]
    rows.sort(key=lambda lead: (0 if (days(lead) or 0) <= 120 else 1, days(lead) if days(lead) is not None else 10**9))
    if not rows:
        st.info("Nothing is due in the next 120 days, and there is no Tier 1 series further out.")
        return
    frame = pd.DataFrame(
        [
            {
                "Urgency": lead["urgency"]["label"],
                "Company": lead["company"],
                "Series": lead["name"],
                "Tier": lead["tier_label"],
                "Next expected": format_date(lead["next_p"], lead["next_p_precision"]),
                "Days": lead["urgency"]["days"],
                "Main contact (Weevr)": _contact_line(lead["contacts"]["Weevr"]),
                "Group": group_label(lead["contacts"]["Weevr"].get("contact_group")) if lead["contacts"]["Weevr"] else "",
                "Contact stage": _stage_cell(lead, "Weevr"),
                "Pipeline": lead["pipeline"]["Weevr"]["stage"],
            }
            for lead in rows
        ]
    )
    event = st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key="today-table",
    )
    picked = _selected_rows(event)
    if picked and st.button("Open lead", type="primary"):
        _open(rows[picked[0]]["series_id"])
        st.rerun()


def _enum_values(field: str) -> list[str]:
    path = Path(__file__).resolve().parents[1] / "data" / "radar-enum-values.json"
    if not path.is_file():
        return []
    payload = json.loads(path.read_text())
    values = []
    for item in payload.get(field) or []:
        if item:
            values.append(str(item))
    return values


def _filter_widgets(model: dict) -> dict:
    firms = ["All", *sorted({lead["company"] for lead in model["leads"]})]
    practices = sorted(
        {lead["practice"] for lead in model["leads"] if lead["practice"]} | set(_enum_values("series.practice"))
    )
    practices = ["All", *practices]
    statuses = ["All", "Active", "Below threshold", "Partner"]
    for label in sorted({lead["status_label"] for lead in model["leads"]}):
        if label not in statuses:
            statuses.append(label)
    regions = ["All", "Global", "US", "UK", "Europe"]
    for region in sorted(
        {lead["region"] for lead in model["leads"] if lead["region"]} | set(_enum_values("series.region"))
    ):
        if region not in regions:
            regions.append(region)
    tiers = ["All", "Tier 1", "Tier 2", "Tier 3", "Not yet re-parsed"]
    for tier in sorted({lead["tier_label"] for lead in model["leads"]}):
        if tier not in tiers:
            tiers.append(tier)
    search_col, business_col, toggle_col = st.columns([3, 1.2, 1.2], vertical_alignment="bottom")
    with search_col:
        query = st.text_input("Search", placeholder="Series, firm, finding, person", key="query")
    with business_col:
        business = st.selectbox("Business", BUSINESSES, key="business")
    with toggle_col:
        all_cols = st.toggle("Show all columns", key="all_cols")
    hidden = sum(
        1
        for key in ("firm", "tier", "practice", "region", "status", "research_location")
        if st.session_state.get(key, "All") not in ("All", None)
    )
    with st.expander(f"Filters ({hidden})" if hidden else "Filters"):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            firm = st.selectbox("Firm", firms, key="firm")
        with c2:
            tier = st.selectbox("Tier", tiers, key="tier")
        with c3:
            practice = st.selectbox("Practice", practices, key="practice")
        with c4:
            region = st.selectbox("Region", regions, key="region")
        status_col, location_col = st.columns(2)
        with status_col:
            status = st.selectbox("Status", statuses, key="status")
        with location_col:
            location = st.selectbox("Location", list(LOCATION_OPTIONS), key="research_location")
    return {
        "firm": firm,
        "tier": tier,
        "practice": practice,
        "region": region,
        "status": status,
        "location": location,
        "business": business,
        "query": query,
        "all_cols": all_cols,
    }


def render_leads(model: dict) -> None:
    if st.session_state.pop("clear_research_filters", False):
        for key in ("firm", "tier", "practice", "region", "status", "research_location"):
            st.session_state[key] = "All"
        st.session_state["query"] = ""
    live = live_leads(model)
    filters = _filter_widgets(model)
    business = filters["business"]
    chosen = filter_leads(
        live,
        **{key: filters[key] for key in ("firm", "tier", "practice", "region", "status", "business", "query", "location")},
    )
    st.caption(
        f"{len(chosen)} of {len(live)} live series "
        f"({sum(1 for row in model['drops'] if row['active'])} in Archive)."
    )
    selected = st.session_state.get("selected_series_id")
    match = next((lead for lead in live if lead["series_id"] == selected), None)
    if match:
        render_detail(match, business, model)
    if not chosen:
        st.info("No leads match these filters.")
        if st.button("Clear filters", key="clear-research-filters"):
            st.session_state.clear_research_filters = True
            st.rerun()
        return
    if filters["all_cols"]:
        records = lead_records(chosen, business, location=filters["location"])
        front = list(COMPACT_RESEARCH_COLUMNS)
        rest = [name for name in records[0] if name not in front] if records else []
        show = pd.DataFrame(records)[front + rest]
    else:
        show = pd.DataFrame(
            [
                {
                    "Company": lead["company"],
                    "Series": lead["name"],
                    "Contact": _contact_line(lead["contacts"][business], with_location=False),
                    "Location": join_locations(lead.get("people"), filters["location"]),
                    "Contact stage": _stage_cell(lead, business),
                    "Pipeline": lead["pipeline"][business]["stage"],
                    "Next expected": format_date(lead["next_p"], lead["next_p_precision"]),
                    "Tier": lead["tier_label"],
                }
                for lead in chosen
            ]
        )[list(COMPACT_RESEARCH_COLUMNS)]
    event = st.dataframe(
        show,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            name: st.column_config.Column(
                name,
                pinned=name in {"Company", "Contact stage"},
                width=(
                    190
                    if name == "Contact stage"
                    else "large"
                    if name == "Location"
                    else "small"
                    if name in {"Tier", "Pipeline", "Next expected"}
                    else "medium"
                ),
            )
            for name in show.columns
        },
        key=f"leads-table-{int(filters['all_cols'])}-{st.session_state.get('leads_generation', 0)}",
    )
    picked = _selected_rows(event)
    if picked:
        sid = chosen[picked[0]]["series_id"]
        if sid != st.session_state.get("selected_series_id"):
            st.session_state.selected_series_id = sid
            st.rerun()


def render_pipeline(model: dict) -> None:
    business_col, location_col = st.columns(2)
    with business_col:
        business = st.selectbox("Business", BUSINESSES, key="business")
    with location_col:
        location = st.selectbox("Location", list(LOCATION_OPTIONS), key="desk_location")
    live = [lead for lead in live_leads(model) if matches_any_bucket(lead_buckets(lead), location)]
    counts = {stage: 0 for stage in STAGES}
    for lead in live:
        counts[lead["pipeline"][business]["stage"]] += 1
    columns = st.columns(len(STAGES))
    for column, stage in zip(columns, STAGES):
        column.metric(stage, counts[stage])
    stage = st.segmented_control(
        "Stage",
        options=STAGES,
        key="pipe_stage",
        default="New",
        format_func=lambda name: f"{name} ({counts[name]})",
    ) or "New"
    rows = [lead for lead in live if lead["pipeline"][business]["stage"] == stage]
    st.caption("Stage, owner, notes, and dates save as soon as you change them. Dropped leads leave this list and keep their stage in the Archive.")
    if not rows:
        st.info(f"No live leads are in {stage}.")
        return
    frame = pd.DataFrame(
        [
            {
                "Company": lead["company"],
                "Series": lead["name"],
                "Tier": lead["tier_label"],
                "Next expected": format_date(lead["next_p"], lead["next_p_precision"]),
                "Contact (Weevr)": _contact_line(lead["contacts"]["Weevr"], with_location=False),
                "Location": join_locations(lead.get("people"), location),
                "Contact stage": _stage_cell(lead, business),
                "Owner": lead["pipeline"][business]["owner"] or "",
            }
            for lead in rows
        ]
    )
    event = st.dataframe(frame, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key=f"pipe-{stage}-{business}")
    picked = _selected_rows(event)
    if not picked:
        st.caption("Select a row to edit it.")
        return
    lead = rows[picked[0]]
    st.subheader(f"{lead['company']} · {lead['name']}")
    pipeline_editor(lead, business)
    left, right = st.columns(2)
    with left:
        if st.button("Open in Research", key=f"pipe-open-{lead['series_id']}"):
            _open(lead["series_id"])
            st.rerun()
    with right:
        if st.button("Drop…", key=f"pipe-drop-{lead['series_id']}"):
            drop_dialog("series", lead["series_id"], f"{lead['company']} · {lead['name']}")


def render_contact_people(rows: list[dict]) -> None:
    """Read-only tagged list. Does not start anyone and does not write."""
    count = len(rows)
    noun = "person" if count == 1 else "people"
    st.caption("These people are not started on the outreach sequence.")
    st.caption(f"{count} {noun}.")
    if not rows:
        st.caption("No people yet.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Name": row["name"],
                    "Company": row["company"],
                    "Title": row["title"],
                    "Role": row["role"],
                    "Series": row["series"],
                    "Next study": row["next_study"],
                    "Next edition": format_date(row.get("next_on")),
                    "Last study": row["last_study"],
                    "Found": row["found"],
                    "Location": row.get("location_label") or "",
                }
                for row in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def render_people(model: dict) -> None:
    firms = ["All", *sorted({person["company"] for person in model["people"]})]
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        firm = st.selectbox("Firm", firms, key="people_firm")
    with c2:
        location = st.selectbox("Location", list(LOCATION_OPTIONS), key="people_location")
    with c3:
        query = st.text_input("Search", placeholder="Name or title", key="people_query")
    with c4:
        multi = st.toggle("3+ series only", key="people_multi")
    needle = query.strip().lower()
    tagged = []
    for person in model.get("contact_people") or []:
        if firm != "All" and person["company"] != firm:
            continue
        if not matches_any_bucket([person.get("location_bucket")], location):
            continue
        if multi and not person["flag"]:
            continue
        if needle and needle not in f"{person['name']} {person['title']}".lower():
            continue
        tagged.append(person)
    render_contact_people(tagged)
    st.subheader("Log a contact")
    st.caption("The 60-day lock runs from the latest contact and includes the 60th day.")
    if not model["people"]:
        st.caption("Sync a radar file before logging contacts.")
        return
    labels = [f"{person['name']} · {person['company']}" for person in model["people"]]
    picked_label = st.selectbox("Person", labels, key="log_person")
    chosen = model["people"][labels.index(picked_label)]
    series_label = st.selectbox("Series", ["(none)", *chosen["series"]], key=f"log_series-{picked_label}")
    business = st.selectbox("Business", BUSINESSES, key="log_business")
    contact_date = st.date_input("Date", value=date.today(), format="YYYY-MM-DD", key="log_date")
    note = st.text_input("Note (optional)", key="log_note")
    locked = bool(chosen["lock_until"] and model["today"] <= chosen["lock_until"])
    if locked:
        st.warning(f"{chosen['name']} is locked until {format_date(chosen['lock_until'])}.")
    anyway = st.checkbox("Log anyway", key="log_anyway") if locked else True
    if st.button("Log contact", type="primary"):
        if locked and not anyway:
            st.error("This person is inside the 60-day lock. Check Log anyway to record another contact.")
            return
        series_id = None
        if series_label != "(none)":
            series_id = chosen["series_ids"][chosen["series"].index(series_label)]
        with get_engine().begin() as conn:
            log_contact(
                conn,
                _user(),
                name=chosen["name"],
                contact_date=contact_date,
                business=business,
                person_id=chosen["person_ids"][0],
                series_id=series_id,
                company_id=chosen["company_id"],
                company=chosen["company"],
                note=note,
            )
        st.rerun()


def render_archive(model: dict) -> None:
    active = [row for row in model["drops"] if row["active"]]
    leads = {lead["series_id"]: lead for lead in model["leads"]}
    studies = {}
    for lead in model["leads"]:
        for study in lead["studies"]:
            studies[study["study_id"]] = (lead, study)
    n_auto = sum(1 for row in active if row["reason"] == "Lapsed (auto)")
    n_sales = len(active) - n_auto
    c1, c2, c3 = st.columns(3)
    c1.metric("In Archive", len(active))
    c2.metric("Lapsed (auto)", n_auto, help="More than 6 months overdue")
    c3.metric("Dropped by Sales", n_sales)
    bucket = st.segmented_control(
        "Archive",
        options=["All", "Lapsed (auto)", "Dropped by Sales"],
        key="arch_bucket",
        default="All",
    ) or "All"
    visible = []
    for drop in active:
        auto = drop["reason"] == "Lapsed (auto)"
        if bucket == "Lapsed (auto)" and not auto:
            continue
        if bucket == "Dropped by Sales" and auto:
            continue
        visible.append(drop)
    visible.sort(key=lambda row: (row.get("dropped_at") or "", row["drop_id"]), reverse=True)
    st.caption(
        "Series more than six months past the expected edition are filed here as Lapsed (auto). "
        "Restore puts an item back exactly as it was, pipeline stage included. A later sync will not file it again."
    )
    if not visible:
        st.info("Nothing here yet.")
        return
    records = []
    for drop in visible:
        if drop["entity_type"] == "series":
            lead = leads.get(drop["entity_id"])
            records.append(
                {
                    "Company": lead["company"] if lead else "",
                    "Series": lead["name"] if lead else str(drop["entity_id"]),
                    "Tier": lead["tier_label"] if lead else "",
                    "Next expected": format_date(lead["next_p"], lead["next_p_precision"]) if lead else "",
                    "Dropped on": format_date(drop["dropped_at"]),
                    "Dropped by": drop["dropped_by"],
                    "Reason": drop["reason"],
                    "Note": drop["note"] or "",
                    "Stage kept": lead["pipeline"]["Weevr"]["stage"] if lead else "",
                }
            )
        else:
            found = studies.get(drop["entity_id"])
            lead = found[0] if found else None
            study = found[1] if found else None
            records.append(
                {
                    "Company": lead["company"] if lead else "",
                    "Series": (study.get("title") if study else None) or "Edition",
                    "Tier": lead["tier_label"] if lead else "",
                    "Next expected": format_date(study.get("p_date"), study.get("date_precision")) if study else "",
                    "Dropped on": format_date(drop["dropped_at"]),
                    "Dropped by": drop["dropped_by"],
                    "Reason": drop["reason"],
                    "Note": drop["note"] or "",
                    "Stage kept": lead["pipeline"]["Weevr"]["stage"] if lead else "",
                }
            )
    event = st.dataframe(
        pd.DataFrame(records),
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key="archive-table",
    )
    picked = _selected_rows(event)
    if picked and st.button("Restore", type="primary"):
        drop = visible[picked[0]]
        with get_engine().begin() as conn:
            restore_entity(conn, _user(), int(drop["drop_id"]))
        st.rerun()


def render_exports(model: dict) -> None:
    filters = {
        "firm": st.session_state.get("firm", "All"),
        "tier": st.session_state.get("tier", "All"),
        "practice": st.session_state.get("practice", "All"),
        "region": st.session_state.get("region", "All"),
        "status": st.session_state.get("status", "All"),
        "location": st.session_state.get("research_location", "All"),
        "business": st.session_state.get("business", "Weevr"),
        "query": st.session_state.get("query", ""),
    }
    chosen = filter_leads(live_leads(model), **filters)
    business = filters["business"]
    st.caption(
        f"Current view: {len(chosen)} leads for {business}, using the filters on Research "
        f"({filters['firm']}, {filters['tier']}, {filters['practice']}, {filters['region']}, {filters['status']}, {filters['location']})."
    )
    current = pd.DataFrame(lead_records(chosen, business, location=filters["location"]))
    sheets = everything_sheets(model)
    sales = {name: sheets[name] for name in ("Pipeline", "Archive", "Contact log") if name in sheets}
    if "Contact log" not in sales:
        from lead_desk.queries import fetch_all

        with get_engine().connect() as conn:
            logged = fetch_all(conn, "SELECT * FROM contact_log ORDER BY contact_date, contact_id")
        sales["Contact log"] = pd.DataFrame(logged)
    stamp = model["today"].isoformat()
    mime_xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.download_button(
            "Export current view (CSV)",
            data=csv_bytes(current),
            file_name=f"weevr-leads-{stamp}.csv",
            mime="text/csv",
            type="primary",
        )
    with c2:
        st.download_button(
            "Export full workbook (radar.xlsx)",
            data=xlsx_bytes(sheets),
            file_name="radar.xlsx",
            mime=mime_xlsx,
        )
    with c3:
        st.download_button(
            "Export simple workbook",
            data=xlsx_bytes({"Leads": current}),
            file_name="radar-simple.xlsx",
            mime=mime_xlsx,
        )
    with c4:
        st.download_button(
            "Export pipeline, archive and contact log",
            data=xlsx_bytes(sales),
            file_name=f"weevr-sales-{stamp}.xlsx",
            mime=mime_xlsx,
        )
    st.subheader("Sync runs")
    if not model["runs"]:
        st.info("No sync runs yet.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Run": run["run_id"],
                    "Started": run["started_at"],
                    "Finished": run["finished_at"],
                    "Source": run.get("source") or "",
                    "New": run["new_count"],
                    "Updated": run["updated_count"],
                    "Unchanged": run["unchanged_count"],
                }
                for run in model["runs"]
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def render_audit() -> None:
    st.caption("Every stage change, pipeline edit, drop, and draft save is listed here with the person who made it.")
    with get_engine().connect() as conn:
        rows = recent_audit(conn)
    if not rows:
        st.info("No edits yet.")
        return
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "When": row["changed_at"] or "",
                    "Who": row["actor_name"] or row["actor_email"],
                    "Record": row["entity_type"],
                    "Field": row["field"],
                    "Old": row["old_value"] or "",
                    "New": row["new_value"] or "",
                }
                for row in rows
            ]
        ),
        hide_index=True,
        width="stretch",
        key=f"audit-table-{st.session_state.get('audit_nonce', 0)}",
    )
