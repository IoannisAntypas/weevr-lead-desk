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
    """One edition. Blank fields read Re-check requested. A missing partner reads No partner listed."""
    study = study or {}

    def field(value) -> str:
        if value is None:
            return RECHECK
        text = str(value).strip()
        if not text:
            return RECHECK
        return text

    partner_text = _partner(study.get("partner"))
    sample_n = study.get("sample_n")
    sample_size = study.get("sample_size")
    bits = _sample_bits(sample_n, sample_size)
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


def _partner(value) -> str:
    if value is None:
        return "No partner listed"
    text = str(value).strip()
    if not text or text.casefold() == "none":
        return "No partner listed"
    return text


def _sample_bits(sample_n, sample_size) -> list[str]:
    number = sample_n not in (None, "")
    text = "" if sample_size in (None, "") else str(sample_size).strip()
    if number and text and _same_count(sample_n, text):
        return [text]
    bits = []
    if number:
        bits.append(str(sample_n))
    if text and text not in bits:
        bits.append(text)
    return bits


def _same_count(sample_n, sample_size: str) -> bool:
    digits = sample_size.replace(",", "").replace(" ", "")
    try:
        return int(digits) == int(sample_n)
    except (TypeError, ValueError):
        return False


def facts_for_series(index: dict | None, series_id) -> dict:
    entry = (index or {}).get(series_id) or {}
    return study_facts(entry.get("study"), entry.get("landing_url"))


def why_from_study(facts: dict) -> str:
    name = "" if facts.get("name") == RECHECK else (facts.get("name") or "")
    finding = "" if facts.get("finding") == RECHECK else (facts.get("finding") or "")
    if name and finding:
        return f"{name}: {finding}"
    return name or finding or RECHECK
