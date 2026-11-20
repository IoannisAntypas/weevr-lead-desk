#!/usr/bin/env python3
"""Write data/sample-data.json. Fictional firms and people only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]


def company(company_id, name, tier, segment, country):
    return {
        "company_id": company_id,
        "name": name,
        "tier": tier,
        "segment": segment,
        "hq_country": country,
        "census_date": "2026-11-15",
    }


def series(series_id, company_id, name, practice, region, tier, kind, cycle, last_p, next_p, confidence, repeatable, status="active", new_in_2026="no", precision="day"):
    return {
        "series_id": series_id,
        "company_id": company_id,
        "name": name,
        "practice": practice,
        "region": region,
        "type": kind,
        "cycle_months": cycle,
        "last_p": last_p,
        "last_p_precision": precision,
        "next_p": next_p,
        "next_p_precision": precision,
        "confidence": confidence,
        "status": status,
        "landing_url": f"https://research.example/{series_id}",
        "repeatable": repeatable,
        "tier": tier,
        "new_in_2026": new_in_2026,
    }


def study(study_id, series_id, title, p_date, sample_n, finding, cuts, note, qualifier="exact"):
    return {
        "study_id": study_id,
        "series_id": series_id,
        "title": title,
        "p_date": p_date,
        "date_precision": "day",
        "sample_size": f"{sample_n:,}" if sample_n else None,
        "sample_n": sample_n,
        "sample_qualifier": qualifier,
        "sample_unit": "respondents",
        "sample_note": note,
        "respondent_type": "professionals and consumers",
        "markets": "See the series region",
        "fieldwork_dates": p_date[:7],
        "partner": None,
        "key_finding": finding,
        "cuts_shown": "age",
        "cuts_missing": cuts,
        "questionnaire": "no",
        "url": f"https://research.example/{series_id}/{study_id}",
        "gated": "no",
    }


def person(person_id, company_id, series_id, name, title, group, role, status="current"):
    slug = name.lower().replace(" ", "-").replace(".", "")
    return {
        "person_id": person_id,
        "company_id": company_id,
        "series_id": series_id,
        "name": name,
        "title": title,
        "role_in_study": role,
        "budget_holder": "Likely" if group == "A" else "Context" if group == "Context" else "Possible",
        "contact_group": group,
        "source_url": f"https://research.example/{series_id}",
        "linkedin_url": f"https://www.linkedin.com/in/{slug}-example",
        "last_checked": "2026-11-18",
        "status": status,
    }


def opportunity(opp_id, series_id, person_id, business, status, subject, body, note, start, end):
    return {
        "opp_id": opp_id,
        "series_id": series_id,
        "person_id": person_id,
        "business": business,
        "window_start": start,
        "window_end": end,
        "status": status,
        "email_subject": subject,
        "email_body": body,
        "linkedin_note": note,
    }


def build() -> dict:
    companies = [
        company(1, "Northline Partners", "large firm", None, "US"),
        company(2, "Harbor & Pine", "large firm", None, "UK"),
        company(3, "Lumen Advisory", None, "low yield", "UK"),
        company(4, "Fieldnote Group", "large firm", None, "US"),
        company(5, "Oak Meridian", "large firm", None, "US"),
        company(6, "Cinder & Co.", None, "low yield", "US"),
    ]
    series_rows = [
        series(1, 1, "Consumer Confidence Tracker", "Consumer", "US", "Tier 1", "annual", 12, "2026-10-15", "2026-12-01", "High", "yes"),
        series(2, 1, "Workforce Pulse", "People", "Global", "Tier 1", "twice a year", 6, "2026-09-01", "2027-03-01", "Medium", "yes"),
        series(3, 1, "AI Operations Survey", "Technology", "US", "Tier 2", "single", None, "2026-06-01", "2027-06-01", "Low", "not yet", new_in_2026="yes"),
        series(4, 2, "Mid-market Outlook", "Economy", "UK", "Tier 1", "quarterly", 3, "2026-11-01", "2027-02-01", "High", "yes"),
        series(5, 2, "Cyber Resilience Study", "Cyber", "UK", "Tier 1", "annual", 12, "2025-12-01", "2026-12-15", "Medium", "yes"),
        series(6, 2, "Payments Behavior Survey", "Financial services", "Europe", "Tier 2", "irregular", 18, "2026-01-10", "2026-08-01", "Low", "irregular"),
        series(7, 3, "Retail Loyalty Index", "Retail", "US", None, "annual", 12, "2026-04-01", "2026-10-01", "Low", None),
        series(8, 3, "Insurance Switching Study", "Insurance", "UK", "Tier 1", "single", None, "2026-07-20", "2027-07-20", "Low", "not yet"),
        series(9, 4, "CEO Agenda Survey", "Strategy", "Global", "Tier 1", "annual", 12, "2026-05-01", "2027-05-01", "High", "yes", new_in_2026="yes"),
        series(10, 4, "Supply Chain Barometer", "Operations", "US", "Tier 1", "twice a year", 6, "2026-08-15", "2027-02-15", "Medium", "yes"),
        series(11, 5, "Energy Affordability Tracker", "Energy", "Global", "Tier 1", "irregular", 22, "2026-03-01", "2026-09-01", "Medium", "irregular"),
        series(12, 5, "Health Consumer Index", "Health", "US", "Tier 2", "annual", 12, "2025-11-01", "2026-11-25", "High", "yes"),
        series(13, 6, "Brand Heat Index", "Consumer", "US", None, "annual", 12, "2024-11-01", "2025-11-01", "Low", None),
        series(14, 4, "Board Priorities Survey", "Governance", "Global", "Tier 1", "annual", 12, "2026-02-01", "2027-02-01", "Medium", "yes", status="partner"),
        series(15, 2, "Tax Leaders Survey", "Tax", "UK", "Tier 1", "annual", 12, "2026-10-01", "2026-12-20", "High", "yes"),
    ]
    findings = {
        1: "Higher-income households are carrying spending while lower-income households pull back.",
        2: "Teams that fund internal mobility fill critical roles about six weeks faster.",
        3: "Most firms scaling AI cannot explain the decisions the model is making.",
        4: "Mid-market optimism dipped after the autumn budget, and every respondent expects costs to rise.",
        5: "Two-thirds rank integrated risk management as a priority, but fewer than half have a program.",
        6: "Half of finance leaders have switched or considered switching their payments provider.",
        7: "Loyalty members still shop around when a retailer misses a delivery window.",
        8: "More than half of adults under 35 have switched or considered switching insurers this year.",
        9: "Half of CEOs name AI as their largest productivity lever, but few have a clear owner for it.",
        10: "Eight in ten plan a supply-chain overhaul, with risk and resilience at the center.",
        11: "A majority say they already have trouble paying the energy bill, or expect to.",
        12: "Shoppers expect to spend more this holiday season and are using search to compare.",
        13: "Brand heat is tighter than last year, and private label is taking share in basics.",
        14: "Boards say they started CEO succession too late, and half of CEOs feel unprepared.",
        15: "Tax leaders expect more disputes and say their data is not ready for automation.",
    }
    cuts = {
        1: "income band; region",
        2: "seniority",
        3: "industry",
        4: "region",
        5: "company size",
        6: "country",
        7: "retailer type",
        8: "age group",
        9: "industry; revenue band",
        10: "industry",
        11: "country",
        12: "income band",
        13: "category",
        14: "region",
        15: "role",
    }
    studies = [
        study(1, 1, "Fall 2025", "2025-10-15", 1800, "Confidence fell among renters before the 2026 rebound.", "income band", "US adults"),
        study(2, 1, "Fall 2026", "2026-10-15", 2000, findings[1], cuts[1], "US adults"),
    ]
    samples = {
        2: 1500, 3: 900, 4: 600, 5: 1100, 6: 800, 7: 1400, 8: 2000,
        9: 1200, 10: 700, 11: 4000, 12: 1600, 13: 2500, 14: 450, 15: 900,
    }
    for series_id in range(2, 16):
        row = next(item for item in series_rows if item["series_id"] == series_id)
        studies.append(
            study(
                series_id + 1,
                series_id,
                row["name"],
                row["last_p"],
                samples[series_id],
                findings[series_id],
                cuts[series_id],
                "Latest published edition",
            )
        )
    # Series 3 also keeps an older edition that the human seed drops.
    studies.append(
        study(20, 3, "AI Operations Survey 2025", "2025-06-01", 640, "Early adopters were still running pilots.", "industry", "technology leaders")
    )
    people = [
        person(1, 1, 1, "Maya Ellison", "Director of Consumer Research", "A", "credited author"),
        person(2, 1, 1, "Jonah Briggs", "Editorial Director", "B", "editor"),
        person(3, 1, 1, "Helen Cho", "Partner, Consumer", "Context", "executive"),
        person(4, 1, 2, "Priya Nandak", "Insights Operations Lead", "C", "operations"),
        person(5, 1, 2, "Jonah Briggs", "Editorial Director", "B", "editor"),
        person(6, 1, 3, "Maya Ellison", "Director of Consumer Research", "A", "credited author"),
        person(7, 2, 5, "Owen Clarke", "Head of Research", "A", "credited author"),
        person(8, 2, 4, "Owen Clarke", "Head of Research", "A", "credited author"),
        person(9, 2, 15, "Owen Clarke", "Head of Research", "A", "credited author"),
        person(10, 2, 4, "Lena Voss", "Content Director", "B", "editor"),
        person(11, 2, 5, "Lena Voss", "Content Director", "B", "editor"),
        person(12, 2, 6, "Lena Voss", "Content Director", "B", "editor"),
        person(13, 2, 6, "Samir Patel", "Marketing Director", "D", "marketing"),
        person(14, 2, 5, "Ruth Adeyemi", "Managing Director", "Context", "executive"),
        person(15, 3, 7, "Nora Blake", "Senior Manager, Research", "A", "credited author"),
        person(16, 3, 8, "Victor Lang", "Partner", "Context", "executive"),
        person(17, 4, 9, "Caleb Ortiz", "Research Director", "A", "credited author"),
        person(18, 4, 10, "Caleb Ortiz", "Research Director", "A", "credited author"),
        person(19, 4, 14, "Caleb Ortiz", "Research Director", "A", "credited author"),
        person(20, 4, 9, "Iris Feldman", "Editor", "B", "editor"),
        person(21, 4, 10, "Iris Feldman", "Editor", "B", "editor"),
        person(22, 4, 14, "Iris Feldman", "Editor", "B", "editor"),
        person(23, 4, 9, "Hugh Pell", "Senior Partner", "Context", "executive"),
        person(24, 5, 11, "Wendy Shao", "Research Lead", "A", "credited author"),
        person(25, 5, 12, "Wendy Shao", "Research Lead", "A", "credited author"),
        person(26, 5, 12, "Felix Moreau", "Editor", "B", "editor"),
        person(27, 5, 11, "Greta Holm", "Director", "Context", "executive"),
        person(28, 6, 13, "Tess Marin", "Analyst", "A", "analyst"),
    ]
    opportunities = [
        opportunity(
            1, 1, 1, "Weevr", "contact now",
            "Income cut on the Consumer Confidence Tracker",
            "Hello Maya,\n\nThe October tracker says higher-income households are carrying spending while lower-income households pull back. That income cut is the one readers will ask for before the December edition.\n\nWould a 20-minute look at how to publish it be useful?\n\nYiannis Antypas\nWeevr",
            "Maya — the October income split looks like the cut to publish before December. Happy to compare notes.",
            "2026-11-01", "2026-12-15",
        ),
        opportunity(
            2, 1, 2, "Arachne", "contact now",
            "A chart for the Consumer Confidence Tracker",
            "Hello Jonah,\n\nThe October tracker has a clean income split that would carry a single chart. We help editorial teams publish the cut without a new fieldwork round.\n\nWorth a short call before the December edition?\n\nArachne",
            "Jonah — one chart from the October income split, before the December edition. Open to a short call.",
            "2026-11-01", "2026-12-15",
        ),
        opportunity(
            3, 5, 7, "Weevr", "contact now",
            "The missing program cut in Cyber Resilience",
            "Hello Owen,\n\nTwo-thirds of your respondents rank integrated risk management as a priority, and fewer than half have a program. That gap is the line a buyer remembers.\n\nCan we look at the company-size cut before the December edition?\n\nRiley Chen",
            "Owen — the program gap in the resilience study is the line I would put on the cover. Company size is the cut still missing.",
            "2026-11-01", "2026-12-20",
        ),
        opportunity(
            4, 9, 17, "Weevr", "scheduled",
            "Who owns AI productivity in the CEO Agenda",
            "Hello Caleb,\n\nHalf of the CEOs in the agenda survey name AI as their largest productivity lever, and few name an owner. That is the finding a strategy team can brief.\n\nHappy to share how other research leads have published the industry cut.\n\nYiannis Antypas\nWeevr",
            "Caleb — the CEO Agenda finding on AI ownership is the one I would brief. The industry cut is still open.",
            "2027-02-01", "2027-04-01",
        ),
        opportunity(
            5, 12, 25, "Weevr", "contact now",
            "Holiday spending cut for the Health Consumer Index",
            "Hello Wendy,\n\nShoppers in the new index expect to spend more and are using search to compare. The income cut is the one still missing from the write-up.\n\nDo you have 20 minutes this week?\n\nYiannis Antypas\nWeevr",
            "Wendy — the holiday spending line needs the income cut before this edition goes quiet. Free for 20 minutes?",
            "2026-11-10", "2026-12-05",
        ),
    ]
    return {
        "companies": companies,
        "series": series_rows,
        "studies": studies,
        "people": people,
        "opportunities": opportunities,
        "seed": {
            "first_run_series_ids": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 15],
            "first_run_series_overrides": {"1": {"confidence": "Low"}},
            "human": {
                "pipeline": [
                    {
                        "series_id": 1,
                        "business": "Weevr",
                        "stage": "Meeting",
                        "owner": "Yiannis Antypas",
                        "notes": "Ask for the regional cut before the December edition.",
                        "contacted_date": "2026-11-12",
                        "meeting_date": "2026-11-24",
                    },
                    {
                        "series_id": 5,
                        "business": "Weevr",
                        "stage": "Contacted",
                        "owner": "Riley Chen",
                        "notes": "Sent the resilience note.",
                        "contacted_date": "2026-11-10",
                    },
                    {
                        "series_id": 4,
                        "business": "Weevr",
                        "stage": "Replied",
                        "owner": "Riley Chen",
                        "notes": "They asked for a UK cut.",
                        "contacted_date": "2026-11-08",
                        "replied_date": "2026-11-18",
                    },
                    {
                        "series_id": 10,
                        "business": "Weevr",
                        "stage": "Not now",
                        "owner": "Yiannis Antypas",
                        "notes": "Revisit after the February barometer.",
                    },
                ],
                "contact_log": [
                    {
                        "person_id": 7,
                        "series_id": 5,
                        "company_id": 2,
                        "name": "Owen Clarke",
                        "company": "Harbor & Pine",
                        "contact_date": "2026-11-10",
                        "business": "Weevr",
                        "source": "Lead Desk",
                        "note": "Sent the resilience note.",
                    }
                ],
                "drops": [
                    {
                        "entity_type": "series",
                        "entity_id": 15,
                        "reason": "Not relevant",
                        "note": "They field this with an in-house team.",
                        "dropped_by": "Riley Chen",
                    },
                    {
                        "entity_type": "study",
                        "entity_id": 20,
                        "reason": "Lapsed",
                        "note": "Superseded by the 2026 edition.",
                        "dropped_by": "Yiannis Antypas",
                    },
                ],
            },
        },
    }


def main() -> int:
    payload = build()
    target = ROOT / "data" / "sample-data.json"
    target.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"Wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
