"""CSV and Excel downloads of the filtered lead list or the whole desk."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime, timezone

import pandas as pd

from lead_desk.location import join_locations
from lead_desk.logic import format_date, group_label, is_author, sample_text, stage_label
from lead_desk.model import how_often


def _excel_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return value


def _authors(lead: dict) -> str:
    parts = []
    for person in lead["people"]:
        if not is_author(person):
            continue
        title = person.get("title")
        parts.append(f"{person['name']} ({title})" if title else person["name"])
    return "; ".join(parts)


def lead_records(leads: list[dict], business: str, location="All") -> list[dict]:
    rows = []
    for lead in leads:
        contact = lead["contacts"].get(business)
        study = lead["study"] or {}
        pipeline = lead["pipeline"].get(business) or {}
        rows.append(
            {
                "Company": lead["company"],
                "Series": lead["name"],
                "Practice": lead["practice"],
                "Region": lead["region"],
                "Tier": lead["tier_label"],
                "Repeatable": lead["repeatable"],
                "New in 2026": "Yes" if lead["new_in_2026"] else "No",
                "New this run": "Yes" if lead["new_this_run"] else "No",
                "How often": how_often(lead),
                "Last edition": format_date(lead["last_p"], lead["last_p_precision"]),
                "Next expected": format_date(lead["next_p"], lead["next_p_precision"]),
                "Days": lead["urgency"]["days"] if lead["urgency"]["days"] is not None else "",
                "Urgency": lead["urgency"]["label"],
                "Confidence": lead["confidence"],
                "Status": lead["status_label"],
                "Sample": sample_text(study) if study else "",
                "Sample note": (study or {}).get("sample_note") or "",
                "Key finding": (study or {}).get("key_finding") or "",
                "Edition": format_date((study or {}).get("p_date"), (study or {}).get("date_precision")),
                "Cuts missing": (study or {}).get("cuts_missing") or "",
                "Contact": contact["name"] if contact else "",
                "Location": join_locations(lead.get("people"), location),
                "Title": (contact or {}).get("title") or "",
                "Group": group_label(contact.get("contact_group")) if contact else "",
                "Contact stage": "" if not contact else stage_label((lead.get("contact_stages") or {}).get(business) or 0),
                "Authors": _authors(lead),
                "Pipeline": pipeline.get("stage") or "New",
                "Owner": pipeline.get("owner") or "",
                "Notes": pipeline.get("notes") or "",
                "Business": business,
                "Link": lead["landing_url"],
            }
        )
    return rows


def _frame(rows: list[dict], columns: list[str] | None = None) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    if columns:
        frame = frame.reindex(columns=columns)
    return frame


def csv_bytes(frame: pd.DataFrame) -> bytes:
    return frame.to_csv(index=False).encode("utf-8")


def _excel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Excel rejects timezone-aware datetimes. Write UTC, without a zone."""
    out = frame.copy()
    for column in out.columns:
        series = out[column]
        if pd.api.types.is_datetime64_any_dtype(series):
            if getattr(series.dt, "tz", None) is not None:
                out[column] = series.dt.tz_convert("UTC").dt.tz_localize(None)
            continue
        if series.dtype == object:
            def _cell(value):
                if isinstance(value, datetime) and value.tzinfo is not None:
                    return value.astimezone(timezone.utc).replace(tzinfo=None)
                return value
            out[column] = series.map(_cell)
    return out


def xlsx_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            _excel_frame(frame).to_excel(writer, sheet_name=name[:31], index=False)
    return buffer.getvalue()


def zip_csv(sheets: dict[str, pd.DataFrame]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, frame in sheets.items():
            archive.writestr(f"{name}.csv", frame.to_csv(index=False))
    return buffer.getvalue()


def everything_sheets(model: dict) -> dict[str, pd.DataFrame]:
    leads = [lead for lead in model["leads"] if not lead["archived"]]
    # One row per live series for the business currently used in readback of both.
    weevr = lead_records(leads, "Weevr")
    arachne_stage = {
        lead["series_id"]: (lead["pipeline"].get("Arachne") or {}).get("stage") or "New" for lead in leads
    }
    for row, lead in zip(weevr, leads):
        row["Arachne pipeline"] = arachne_stage[lead["series_id"]]
        arachne = lead["contacts"].get("Arachne")
        row["Arachne contact"] = arachne["name"] if arachne else ""
    studies = []
    for lead in model["leads"]:
        for study in lead["studies"]:
            studies.append(
                {
                    "Company": lead["company"],
                    "Series": lead["name"],
                    "Study id": study["study_id"],
                    "Title": study.get("title") or "",
                    "Published": _excel_date(study.get("p_date")),
                    "Precision": study.get("date_precision") or "",
                    "Sample": sample_text(study),
                    "Key finding": study.get("key_finding") or "",
                    "Cuts missing": study.get("cuts_missing") or "",
                    "URL": study.get("url") or "",
                }
            )
    people = [
        {
            "Name": person["name"],
            "Company": person["company"],
            "Title": person["title"],
            "Group": ", ".join(person["groups"]),
            "Series": "; ".join(person["series"]),
            "Count": person["count"],
            "Author on": person["author_on"],
            "Contact stage": stage_label(person.get("contact_stage") or 0),
            "Contact lock": format_date(person["lock_until"]) if person["lock_until"] else "",
            "LinkedIn": person["linkedin_url"],
        }
        for person in model["people"]
    ]
    pipeline_rows = []
    for lead in model["leads"]:
        for business, pipeline in lead["pipeline"].items():
            if pipeline["stage"] == "New" and not any(
                pipeline.get(field) for field in ("owner", "notes", "contacted_date", "replied_date", "meeting_date", "outcome")
            ):
                # Still include it so the sheet matches the on-screen pipeline.
                pass
            pipeline_rows.append(
                {
                    "Company": lead["company"],
                    "Series": lead["name"],
                    "Series id": lead["series_id"],
                    "Business": business,
                    "Stage": pipeline["stage"],
                    "Owner": pipeline["owner"] or "",
                    "Notes": pipeline["notes"] or "",
                    "Contacted": _excel_date(pipeline["contacted_date"]),
                    "Replied": _excel_date(pipeline["replied_date"]),
                    "Meeting": _excel_date(pipeline["meeting_date"]),
                    "Outcome": pipeline["outcome"] or "",
                    "Archived": "Yes" if lead["archived"] else "No",
                }
            )
    archive = []
    by_series = {lead["series_id"]: lead for lead in model["leads"]}
    by_study = {}
    for lead in model["leads"]:
        for study in lead["studies"]:
            by_study[study["study_id"]] = (lead, study)
    for drop in model["drops"]:
        if not drop["active"]:
            continue
        if drop["entity_type"] == "series":
            lead = by_series.get(drop["entity_id"])
            archive.append(
                {
                    "Kind": "Lead",
                    "Company": lead["company"] if lead else "",
                    "Item": lead["name"] if lead else drop["entity_id"],
                    "Dropped on": _excel_date(drop["dropped_at"]),
                    "Dropped by": drop["dropped_by"],
                    "Reason": drop["reason"],
                    "Note": drop["note"] or "",
                    "Stage kept": (lead["pipeline"]["Weevr"]["stage"] if lead else ""),
                }
            )
        else:
            found = by_study.get(drop["entity_id"])
            lead = found[0] if found else None
            study = found[1] if found else None
            archive.append(
                {
                    "Kind": "Edition",
                    "Company": lead["company"] if lead else "",
                    "Item": (study.get("title") or lead["name"]) if study and lead else drop["entity_id"],
                    "Dropped on": _excel_date(drop["dropped_at"]),
                    "Dropped by": drop["dropped_by"],
                    "Reason": drop["reason"],
                    "Note": drop["note"] or "",
                    "Stage kept": (lead["pipeline"]["Weevr"]["stage"] if lead else ""),
                }
            )
    runs = [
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
    return {
        "Leads": _frame(weevr),
        "Studies": _frame(studies),
        "People": _frame(people),
        "Pipeline": _frame(pipeline_rows),
        "Archive": _frame(archive),
        "Sync runs": _frame(runs),
    }
