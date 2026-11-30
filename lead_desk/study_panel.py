"""Read-only study facts. Does not start anyone and does not write."""

from __future__ import annotations

from lead_desk.logic import format_date, parse_date

RECHECK = "Re-check requested"


def study_index_from_model(model: dict) -> dict:
    """Latest edition and landing URL for each series, from the desk just loaded."""
    found = {}
    for lead in model.get("leads") or []:
        found[lead.get("series_id")] = {
            "study": lead.get("study"),
            "landing_url": lead.get("landing_url") or "",
        }
    return found


def study_facts(study: dict | None, landing_url: str | None = None) -> dict:
    """One edition. Blank fields read Re-check requested. Partner None reads No partner."""
    study = study or {}

    def field(value) -> str:
        if value is None:
            return RECHECK
        text = str(value).strip()
        if not text:
            return RECHECK
        return text

    partner = study.get("partner")
    if partner is not None and str(partner).strip().casefold() == "none":
        partner_text = "No partner"
    else:
        partner_text = field(partner)
    sample_n = study.get("sample_n")
    sample_size = study.get("sample_size")
    bits = []
    if sample_n not in (None, ""):
        bits.append(str(sample_n))
    if sample_size not in (None, "") and str(sample_size).strip() and str(sample_size).strip() not in bits:
        bits.append(str(sample_size).strip())
    published = format_date(parse_date(study.get("p_date"))) if study.get("p_date") else ""
    url = (study.get("url") or "").strip() or (landing_url or "").strip()
    return {
        "finding": field(study.get("key_finding")),
        "sample": " · ".join(bits) if bits else RECHECK,
        "respondent_type": field(study.get("respondent_type")),
        "markets": field(study.get("markets")),
        "partner": partner_text,
        "cuts_shown": field(study.get("cuts_shown")),
        "cuts_missing": field(study.get("cuts_missing")),
        "fieldwork": field(study.get("fieldwork_dates")),
        "name": field(study.get("title")),
        "published": published or RECHECK,
        "url": url,
    }


def facts_for_series(index: dict | None, series_id) -> dict:
    entry = (index or {}).get(series_id) or {}
    return study_facts(entry.get("study"), entry.get("landing_url"))


def why_from_study(facts: dict) -> str:
    name = "" if facts.get("name") == RECHECK else (facts.get("name") or "")
    finding = "" if facts.get("finding") == RECHECK else (facts.get("finding") or "")
    if name and finding:
        return f"{name}: {finding}"
    return name or finding or RECHECK
