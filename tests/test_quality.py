"""Ready-to-contact rules, company rollup, and the sample file."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from lead_desk.logic import pick_contact
from lead_desk.quality import (
    assess_desk,
    assess_series,
    classify_sample,
    classify_text,
    drilldown_csv,
    filter_series,
    has_working_linkedin_contact,
    latest_edition,
)

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "sample-data.json"


def _study(study_id, p_date, **extra):
    row = {
        "study_id": study_id,
        "p_date": p_date,
        "title": f"Edition {study_id}",
        "key_finding": "A real finding",
        "sample_n": 100,
        "sample_size": "100",
        "respondent_type": "executives",
        "cuts_missing": "income",
    }
    row.update(extra)
    return row


def _lead(name="Pulse", company="Acme", studies=None, next_p="2026-12-01", status="active", people=None, archived=False):
    return {
        "series_id": 1,
        "company": company,
        "name": name,
        "status": status,
        "archived": archived,
        "next_p": next_p,
        "studies": studies if studies is not None else [_study(1, "2026-05-01")],
        "people": people or [],
    }


def _person(group, title="Head of Research", linkedin="https://linkedin.com/in/example", status="current", person_id=1):
    return {
        "person_id": person_id,
        "name": f"Person {person_id}",
        "contact_group": group,
        "title": title,
        "linkedin_url": linkedin,
        "status": status,
    }


def test_not_published_counts_as_answered_and_blank_does_not():
    assert classify_text(None) == "missing"
    assert classify_text("  ") == "missing"
    assert classify_text("Not Published") == "not_published"
    assert classify_text("NOT PUBLISHED") == "not_published"
    assert classify_text("A real finding") == "filled"
    assert classify_sample(None) == "missing"
    assert classify_sample({"sample_n": None, "sample_size": ""}) == "missing"
    assert classify_sample({"sample_n": None, "sample_size": "not published"}) == "not_published"
    assert classify_sample({"sample_n": 0, "sample_size": ""}) == "filled"
    assert classify_sample({"sample_n": None, "sample_size": "1,200"}) == "filled"
    # A real sample count wins over a not-published label.
    assert classify_sample({"sample_n": 50, "sample_size": "not published"}) == "filled"
    # A blank count with a unit, as on KF S87 where the sample is companies.
    assert classify_sample({"sample_n": None, "sample_size": "", "sample_unit": "companies"}) == "filled"
    assert classify_sample({"sample_n": None, "sample_size": None, "sample_unit": "not published"}) == "not_published"


def test_latest_edition_ignores_an_older_complete_study():
    older = _study(1, "2026-01-01", title="Old")
    newer = _study(2, "2026-09-01", title="New", key_finding=None)
    assert latest_edition([older, newer])["study_id"] == 2
    # Same date: the higher id wins.
    assert latest_edition([_study(4, "2026-09-01"), _study(3, "2026-09-01")])["study_id"] == 4
    # KF S39: the newest row is a cut, and that row is still the latest edition.
    cut = _study(9, "2026-11-01", title="Financial services cut", sample_n=None, sample_size=None, sample_unit="companies")
    assessed = assess_series(_lead(studies=[older, cut]))
    assert assessed["edition_title"] == "Financial services cut"
    assert assessed["marks"]["sample"] == "filled"
    assessed = assess_series(_lead(studies=[older, newer]))
    assert assessed["edition_title"] == "New"
    assert assessed["marks"]["key_finding"] == "missing"
    assert assessed["ready"] is False


def test_ready_requires_every_field_and_not_published_is_enough():
    ready = assess_series(_lead())
    assert ready["ready"] is True
    assert all(mark == "filled" for mark in ready["marks"].values())

    missing_next = assess_series(_lead(next_p=None))
    assert missing_next["marks"]["next_p"] == "missing"
    assert missing_next["ready"] is False

    not_published = assess_series(
        _lead(studies=[_study(1, "2026-05-01", key_finding="not published", cuts_missing="Not Published")])
    )
    assert not_published["marks"]["key_finding"] == "not_published"
    assert not_published["marks"]["cuts_missing"] == "not_published"
    assert not_published["ready"] is True

    no_edition = assess_series(_lead(studies=[]))
    assert no_edition["ready"] is False
    assert no_edition["marks"]["sample"] == "missing"


def test_company_percentages_keep_not_published_separate():
    complete = assess_series(_lead(name="Complete", company="Acme"))
    partial = assess_series(
        _lead(
            name="Partial",
            company="Acme",
            studies=[_study(1, "2026-05-01", respondent_type="not published", key_finding="")],
        )
    )
    other = assess_series(_lead(name="Other", company="Northwind"))
    report = assess_desk(
        [
            _lead(name="Complete", company="Acme"),
            _lead(
                name="Partial",
                company="Acme",
                studies=[_study(1, "2026-05-01", respondent_type="not published", key_finding="")],
            ),
            _lead(name="Other", company="Northwind"),
            _lead(name="Archived", company="Acme", archived=True, next_p=None, studies=[]),
        ]
    )
    assert [row["series"] for row in report["series"]] == ["Complete", "Partial", "Other"]
    acme = report["companies"][0]
    assert acme["company"] == "Acme"
    assert acme["series_count"] == 2
    assert acme["ready_count"] == 1
    assert acme["ready_pct"] == 50
    assert acme["fields"]["key_finding"]["fill_pct"] == 50
    assert acme["fields"]["respondent_type"]["answered"] == 2
    assert acme["fields"]["respondent_type"]["not_published"] == 1
    assert acme["fields"]["respondent_type"]["fill_pct"] == 100
    assert complete["ready"] and not partial["ready"] and other["ready"]

    only_gaps = filter_series(report["series"], company="Acme", only_not_ready=True)
    assert [row["series"] for row in only_gaps] == ["Partial"]
    csv_text = drilldown_csv(only_gaps)
    assert csv_text.splitlines()[0].startswith("Company,Series,Edition")
    assert "n/p" in csv_text
    assert ",No\n" in csv_text or csv_text.endswith(",No\n") or ",No" in csv_text.splitlines()[1]


def test_people_check_wants_an_a_or_b_contact_and_counts_guesses():
    assert has_working_linkedin_contact([_person("A")]) is True
    assert has_working_linkedin_contact([_person("B", title="", linkedin="https://linkedin.com/in/x")]) is False
    assert has_working_linkedin_contact([_person("C"), _person("Context", person_id=2)]) is False
    assert has_working_linkedin_contact([_person("A", linkedin="")]) is False
    assert has_working_linkedin_contact([_person("A", status="moved")]) is False

    leads = [
        _lead(name="Covered", company="Acme", people=[_person("A", person_id=1)]),
        _lead(
            name="Missing",
            company="Acme",
            people=[_person("C", person_id=2, status="guess"), _person("D", person_id=3, status="Guess")],
        ),
        _lead(name="Quiet", company="Acme", status="below threshold", people=[]),
        _lead(name="Other", company="Northwind", people=[_person("B", person_id=4, status="guess")]),
        _lead(name="Moved", company="Acme", people=[_person("A", person_id=5, status="Moved")]),
    ]
    people = assess_desk(leads)["people"]
    assert [row["series"] for row in people["missing_contacts"]] == ["Missing", "Moved"]
    by_company = {row["company"]: row["guess_contacts"] for row in people["guess_by_company"]}
    assert by_company == {"Acme": 2, "Northwind": 1}


def test_moved_person_is_not_the_chosen_contact():
    people = [_person("A", status="moved", person_id=1), _person("B", person_id=2)]
    chosen = pick_contact(people, "Weevr")
    assert chosen["person_id"] == 2
    assert pick_contact([_person("A", status="moved")], "Weevr") is None


def test_sample_file_is_ready_to_contact():
    data = json.loads(SAMPLE.read_text())
    companies = {row["company_id"]: row["name"] for row in data["companies"]}
    studies: dict[int, list] = {}
    for study in data["studies"]:
        studies.setdefault(study["series_id"], []).append(study)
    people: dict[int, list] = {}
    for person in data["people"]:
        people.setdefault(person.get("series_id"), []).append(person)
    leads = []
    for series in data["series"]:
        leads.append(
            {
                "series_id": series["series_id"],
                "company": companies[series["company_id"]],
                "name": series["name"],
                "status": series.get("status") or "active",
                "archived": False,
                "next_p": series.get("next_p"),
                "studies": studies.get(series["series_id"], []),
                "people": people.get(series["series_id"], []),
            }
        )
    report = assess_desk(leads)
    assert len(report["series"]) == 15
    assert all(row["ready"] for row in report["series"])
    assert all(row["ready_pct"] == 100 for row in report["companies"])
    assert report["people"]["missing_contacts"] == []
    assert report["people"]["guess_by_company"] == []
    # The latest edition is the one with the greatest publication date.
    first = next(row for row in report["series"] if row["series_id"] == 1)
    editions = studies[1]
    newest = max(editions, key=lambda study: (study["p_date"], study["study_id"]))
    assert first["edition_title"] == newest["title"]
    assert first["edition_date"] == date.fromisoformat(newest["p_date"])
