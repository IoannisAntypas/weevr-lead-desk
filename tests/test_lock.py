from datetime import date, timedelta

from lead_desk.logic import lock_until, urgency


TODAY = date(2026, 11, 20)


def test_lock_window():
    assert lock_until([], TODAY) is None
    assert lock_until([date(2026, 11, 10)], TODAY) == date(2026, 11, 10) + timedelta(days=60)
    # Still locked on day 60, clear on day 61.
    assert lock_until([TODAY - timedelta(days=60)], TODAY) == TODAY
    assert lock_until([TODAY - timedelta(days=61)], TODAY) is None
    # The latest contact wins.
    latest = date(2026, 11, 18)
    assert lock_until([date(2026, 10, 1), latest], TODAY) == latest + timedelta(days=60)
    # ISO strings are accepted, same as rows coming back from Postgres text.
    assert lock_until(["2026-11-10"], TODAY) == date(2026, 11, 10) + timedelta(days=60)


def test_urgency_buckets():
    assert urgency("2026-12-01", TODAY)["label"] == "Contact now"
    assert urgency("2027-02-01", TODAY)["label"] == "Coming up"
    assert urgency("2026-08-01", TODAY)["label"] == "Overdue"
    assert urgency("2025-11-01", TODAY)["label"] == "Overdue (likely lapsed)"
    assert urgency("2027-06-01", TODAY)["label"] == "Later"
    assert urgency(None, TODAY)["label"] == "No date"
    assert urgency("2026-11-20", TODAY)["days"] == 0
