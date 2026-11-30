"""G2 rules, unapplied SQL, and importers. No database."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from lead_desk.g2_apply import ApplyRefused, NEW_TABLES, review_g2_sql
from lead_desk.g2_drafts import draft_rows
from lead_desk.g2_engine import (
    Desk,
    Prospect,
    StartRefused,
)
from lead_desk.g2_import import SourceMissing, confirm_history, confirm_known, import_connections, import_history
from lead_desk.migrate import migration_paths, MIGRATIONS

D = date(2026, 12, 1)
PERSON_226_LOG = [
    {
        "person_id": 226,
        "series_id": 2,
        "company_id": 1,
        "contact_date": date(2026, 11, 20),
        "business": "Weevr",
    },
    {
        "person_id": 226,
        "series_id": 2,
        "company_id": 1,
        "contact_date": date(2026, 11, 20),
        "business": "Weevr",
    },
]


def _prospect(**extra) -> Prospect:
    fields = {"name": "G2 Test Prospect", "batch": "g2-test", "person_id": None}
    fields.update(extra)
    return Prospect(**fields)


def _by_step(desk: Desk, prospect: Prospect) -> dict:
    return {task.step: task for task in desk.tasks_for(prospect)}


def test_cold_schedule_dates_owners_and_sent_run():
    desk = Desk()
    prospect = _prospect()
    desk.start(prospect, on=D, by="Gurpreet")
    assert prospect.person_id is None
    assert prospect.status == "active"
    cards = _by_step(desk, prospect)
    assert list(cards) == ["S0", "S1", "S2", "S3", "S4", "S5"]
    assert (cards["S0"].owner, cards["S0"].channel, cards["S0"].due_on, cards["S0"].status) == (
        "Gurpreet",
        "connection request",
        D,
        "due",
    )
    assert cards["S1"].status == "waiting" and cards["S1"].due_on is None
    assert (cards["S2"].owner, cards["S2"].channel, cards["S2"].due_on) == ("Yiannis", "email", D + timedelta(days=4))
    assert (cards["S3"].owner, cards["S3"].channel, cards["S3"].due_on) == ("Gurpreet", "DM", D + timedelta(days=8))
    assert (cards["S4"].owner, cards["S4"].channel, cards["S4"].due_on) == ("Yiannis", "email", D + timedelta(days=12))
    assert (cards["S5"].owner, cards["S5"].channel, cards["S5"].due_on) == ("Yiannis", "email", D + timedelta(days=21))
    assert cards["S2"].draft_due_on == D + timedelta(days=3)

    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="Fixture send", version="A")
    assert cards["S1"].due_on == D + timedelta(days=1)
    assert cards["S1"].status == "waiting"
    assert cards["S1"].owner == "Gurpreet"
    for step in ("S1", "S2", "S3", "S4", "S5"):
        task = cards[step]
        desk.mark_sent(prospect, step, on=task.due_on, by=task.owner, text="Fixture send", version="A")
        assert task.status == "done"
        assert task.text_sent == "Fixture send"
        assert task.version_sent == "A"
    assert cards["S4"].due_on == D + timedelta(days=12)
    assert cards["S5"].due_on == D + timedelta(days=21)


def test_reply_cancels_the_rest_and_creates_one_card():
    desk = Desk()
    prospect = _prospect(name="G2 Reply Prospect")
    desk.start(prospect, on=D, by="Gurpreet")
    desk.accept(prospect, on=D, by="Gurpreet")
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="note", version="A")
    desk.mark_sent(prospect, "S1", on=D + timedelta(days=1), by="Gurpreet", text="dm", version="B")
    reply = desk.reply(
        prospect,
        "S1",
        on=D + timedelta(days=2),
        by="Gurpreet",
        received_by="Gurpreet",
        how="DM",
        tone="positive",
    )
    cards = _by_step(desk, prospect)
    replies = [task for task in desk.tasks_for(prospect) if task.step == "Reply"]
    assert replies == [reply]
    assert reply.owner == "Gurpreet"
    assert reply.status == "due"
    assert prospect.status == "replied"
    for step in ("S2", "S3", "S4", "S5"):
        assert cards[step].status == "cancelled"
    assert cards["S0"].status == "done"
    assert cards["S1"].status == "done"


def test_day_5_does_not_skip_s1_or_s3():
    desk = Desk()
    prospect = _prospect(name="G2 Unaccepted Prospect")
    desk.start(prospect, on=D, by="Gurpreet")
    desk.advance(D + timedelta(days=5), by="Gurpreet")
    cards = _by_step(desk, prospect)
    assert cards["S0"].status == "due"
    assert cards["S1"].status == "waiting"
    assert cards["S3"].status == "waiting"
    assert cards["S1"].reason_skipped == ""
    assert cards["S3"].reason_skipped == ""
    assert cards["S4"].due_on == D + timedelta(days=12)


def test_same_day_moves_the_later_card_forward_one_day():
    desk = Desk()
    prospect = _prospect(name="G2 Collision Prospect")
    desk.start(prospect, on=D, by="Gurpreet")
    desk.mark_sent(prospect, "S0", on=D, by="Gurpreet", text="note", version="A")
    desk.mark_sent(prospect, "S1", on=D + timedelta(days=6), by="Gurpreet", text="dm", version="A")
    cards = _by_step(desk, prospect)
    assert cards["S2"].due_on == D + timedelta(days=8)
    assert cards["S3"].due_on == D + timedelta(days=9)
    assert cards["S4"].due_on == D + timedelta(days=12)


def test_warm_start_and_not_now_use_s0_s5_from_the_study():
    desk = Desk()
    warm = _prospect(name="G2 Warm Prospect", kind="warm", study="Test study only.")
    desk.start(warm, on=D, by="Yiannis")
    assert warm.status == "active"
    assert warm.kind == "warm"
    assert [task.step for task in desk.tasks_for(warm)] == ["S0", "S1", "S2", "S3", "S4", "S5"]
    assert "W1" not in _by_step(desk, warm)
    assert desk.task(warm, "S0").draft == "Test study only."
    assert any(row["body"] == "Test study only." and row["version"] == "A" for row in desk.drafts)

    cold = _prospect(name="G2 Sleep Prospect", study="Test study only.")
    desk.start(cold, on=D, by="Gurpreet")
    desk.reply(cold, "S0", on=D, by="Yiannis", received_by="Yiannis", how="email", tone="neutral")
    desk.choose_reply(cold, "not now", on=D, by="Yiannis", sleep_until=D + timedelta(days=10))
    assert cold.status == "not now"
    desk.advance(D + timedelta(days=10), by="Yiannis")
    assert cold.status == "active"
    assert cold.kind == "warm"
    woken = _by_step(desk, cold)
    assert "W1" not in woken and "W2" not in woken
    assert woken["S0"].status == "due"
    assert woken["S0"].due_on == D + timedelta(days=10)
    assert woken["S0"].draft == "Test study only."


def test_missed_from_the_next_morning_and_reminder_stays_unused():
    desk = Desk()
    prospect = _prospect(name="G2 Overdue Prospect")
    desk.start(prospect, on=D, by="Gurpreet")
    card = _by_step(desk, prospect)["S0"]
    assert desk.is_overdue(card, D) is False
    assert desk.is_overdue(card, D + timedelta(days=1)) is True
    assert desk.needs_reminder(card, D + timedelta(days=1)) is False
    assert desk.needs_reminder(card, D + timedelta(days=5)) is True


def test_two_lint_failures_mark_the_step_template():
    desk = Desk()
    prospect = _prospect(name="G2 Template Prospect")
    desk.start(prospect, on=D, by="Gurpreet")
    desk.accept(prospect, on=D, by="Gurpreet")
    body = "I wanted to reach out about the file."
    first = desk.record_draft(prospect, "S1", body, on=D, by="Gurpreet", version="A")
    second = desk.record_draft(prospect, "S1", body, on=D, by="Gurpreet", version="A")
    task = _by_step(desk, prospect)["S1"]
    assert first["lint_pass"] is False
    assert second["lint_pass"] is False
    assert task.lint_fail_count == 2
    assert task.show_template is True
    assert task.draft == body


def test_locks_refuse_start():
    active = Desk()
    prospect = _prospect(name="G2 Active Prospect")
    active.start(prospect, on=D, by="Gurpreet")
    with pytest.raises(StartRefused, match="already active"):
        active.start(prospect, on=D, by="Gurpreet")

    closed = Desk()
    recent = _prospect(name="G2 Closed Prospect", status="closed", closed_on=D - timedelta(days=10))
    with pytest.raises(StartRefused, match="closed"):
        closed.start(recent, on=D, by="Yiannis")

    blocked = Desk()
    flagged = _prospect(name="G2 Do Not Send", status="do not send")
    with pytest.raises(StartRefused, match="Do not send"):
        blocked.start(flagged, on=D, by="Gurpreet")

    history = Desk()
    known = _prospect(name="G2 History Prospect", person_id=880001)
    history.contact_history.append(
        {"person_id": "880001", "sent_on": str(D - timedelta(days=3)), "linkedin_url": "", "person_name": "G2 fixture"}
    )
    history.start(known, on=D, by="Gurpreet")
    assert known.status == "active"

    locked_history = Desk(enforce_contact_locks=True)
    locked_history.contact_history.append(
        {"person_id": "880001", "sent_on": str(D - timedelta(days=3)), "linkedin_url": "", "person_name": "G2 fixture"}
    )
    with pytest.raises(StartRefused, match="60 days"):
        locked_history.start(_prospect(name="G2 History Prospect", person_id=880001), on=D, by="Gurpreet")

    other = Desk()
    other.contact_history.append(
        {"person_id": 880001, "sent_on": D - timedelta(days=3), "linkedin_url": "", "person_name": "G2 fixture"}
    )
    separate = _prospect(name="G2 fixture", person_id=880002)
    other.start(separate, on=D, by="Gurpreet")
    assert separate.status == "active"

    logged = Desk()
    row = _prospect(name="G2 Log Prospect", person_id=880003)
    logged.start(
        row,
        on=D,
        by="Gurpreet",
        contact_log=[{"person_id": "880003", "contact_date": str(D - timedelta(days=1))}],
    )
    assert row.status == "active"
    unnamed = _prospect(name="G2 No Person")
    logged.start(
        unnamed,
        on=D,
        by="Gurpreet",
        contact_log=[{"person_id": 880003, "contact_date": D - timedelta(days=1), "name": "G2 No Person"}],
    )
    assert unnamed.person_id is None
    assert unnamed.status == "active"


def test_person_226_strings_match_ints_only_when_the_contact_lock_is_on():
    from lead_desk.g2_engine import as_date, same_id

    assert same_id(226, "226")
    assert as_date("2026-11-20") == date(2026, 11, 20)
    string_log = [
        {"person_id": "226", "series_id": "2", "company_id": "1", "contact_date": "2026-11-20", "business": "Weevr"},
        {"person_id": "226", "series_id": "2", "company_id": "1", "contact_date": "2026-11-20", "business": "Weevr"},
    ]
    off = Desk()
    unlocked = _prospect(name="G2 lock check", person_id="226", series_id=2, company_id=1)
    off.start(unlocked, on=D, by="Gurpreet", contact_log=string_log)
    assert unlocked.status == "active"

    for log in (PERSON_226_LOG, string_log):
        locked_desk = Desk(enforce_contact_locks=True)
        locked = _prospect(name="G2 lock check", person_id=226 if log is PERSON_226_LOG else "226", series_id=2, company_id=1)
        with pytest.raises(StartRefused, match="60 days"):
            locked_desk.start(locked, on=D, by="Gurpreet", contact_log=log)
        assert locked.status != "active"

    other = Desk(enforce_contact_locks=True)
    not_226 = _prospect(name="G2 fixture", person_id="227")
    other.start(
        not_226,
        on=D,
        by="Gurpreet",
        contact_log=[{"person_id": "226", "contact_date": "2026-11-20", "name": "G2 fixture"}],
    )
    assert not_226.person_id == "227"
    assert not_226.status == "active"


def test_already_active_person_id_matches_int_and_string():
    desk = Desk()
    first = _prospect(name="G2 Active Id", person_id=42)
    desk.start(first, on=D, by="Gurpreet")
    second = _prospect(name="G2 Active Id Again", person_id="42")
    with pytest.raises(StartRefused, match="already active"):
        desk.start(second, on=D, by="Gurpreet")


def test_arachne_is_blocked():
    desk = Desk()
    prospect = _prospect(name="G2 Arachne Prospect", business="Arachne")
    with pytest.raises(StartRefused, match="Arachne"):
        desk.start(prospect, on=D, by="Gurpreet")


def test_linkedin_url_is_read_or_reported_and_not_overwritten():
    desk = Desk()
    desk.people_rows = [
        {"person_id": 50, "linkedin_url": "https://www.linkedin.com/in/fixture-a"},
        {"person_id": 51, "linkedin_url": "https://www.linkedin.com/in/fixture-c"},
    ]
    empty = _prospect(name="G2 Url Empty", person_id=50, linkedin_url="")
    desk.start(empty, on=D, by="Gurpreet")
    assert empty.linkedin_url == ""
    assert desk.match_urls(empty) == ["https://www.linkedin.com/in/fixture-a"]
    assert desk.people_rows[0]["linkedin_url"] == "https://www.linkedin.com/in/fixture-a"

    clash = _prospect(
        name="G2 Url Clash",
        person_id=51,
        linkedin_url="https://www.linkedin.com/in/fixture-b",
    )
    desk.start(clash, on=D, by="Gurpreet")
    assert clash.linkedin_url == "https://www.linkedin.com/in/fixture-b"
    assert clash.linkedin_mismatch is True
    assert desk.people_rows[1]["linkedin_url"] == "https://www.linkedin.com/in/fixture-c"
    assert set(desk.match_urls(clash)) == {
        "https://www.linkedin.com/in/fixture-b",
        "https://www.linkedin.com/in/fixture-c",
    }


def test_history_import_refuses_when_missing_and_does_not_auto_confirm(tmp_path: Path):
    desk = Desk()
    with pytest.raises(SourceMissing):
        import_history(desk, on=D, by="Gurpreet", linkedin_path=tmp_path / "missing.csv")
    assert desk.contact_history == []

    prospect = _prospect(
        name="Fixture One",
        company="Fixture Co",
        linkedin_url="https://www.linkedin.com/in/fixture-locked",
    )
    prospect.prospect_id = 1
    desk.prospects.append(prospect)
    same_name = _prospect(name="Fixture Two", company="Fixture Co", linkedin_url="https://www.linkedin.com/in/fixture-two")
    same_name.prospect_id = 2
    desk.prospects.append(same_name)
    path = tmp_path / "history.csv"
    path.write_text(
        "linkedin_url,name,company,founder,sent_on,kind,channel\n"
        "https://www.linkedin.com/in/fixture-locked,Fixture One,Fixture Co,Gurpreet,2026-11-25,message,DM\n"
        "https://www.linkedin.com/in/fixture-other,Fixture Two,Fixture Co,Gurpreet,2026-11-25,no,DM\n",
        encoding="utf-8",
    )
    counts = import_history(desk, on=D, by="Gurpreet", tracker_path=path)
    assert counts["url"] == 1
    assert counts["needs_confirm"] == 1
    assert prospect.lock_date == date(2026, 11, 25) + timedelta(days=60)
    assert same_name.status != "do not send"
    pending = next(row for row in desk.contact_history if row["match_status"] == "needs_confirm")
    assert pending["person_name"] == "Fixture Two"
    confirm_history(desk, pending["contact_history_id"], same_name, on=D, by="Gurpreet")
    assert same_name.status == "do not send"


def test_connections_import_skips_s0_and_waits_to_confirm_known(tmp_path: Path):
    desk = Desk()
    with pytest.raises(SourceMissing):
        import_connections(desk, tmp_path / "missing.csv", founder="Gurpreet", on=D, by="Gurpreet")
    prospect = _prospect(
        name="Fixture Connected",
        company="Fixture Co",
        linkedin_url="https://www.linkedin.com/in/fixture-connected",
    )
    desk.prospects.append(prospect)
    prospect.prospect_id = 7
    path = tmp_path / "connections.csv"
    path.write_text(
        "linkedin_url,name,company,connected_on\n"
        "https://www.linkedin.com/in/fixture-connected,Fixture Connected,Fixture Co,2026-01-02\n"
        "https://www.linkedin.com/in/fixture-colleague,Fixture Colleague,Fixture Co,2026-01-03\n",
        encoding="utf-8",
    )
    import_connections(desk, path, founder="Gurpreet", on=D, by="Gurpreet")
    assert prospect.connected_gurpreet is True
    assert prospect.connected_yiannis is False
    assert prospect.known == ""
    assert prospect.pending_known[0]["person_name"] == "Fixture Colleague"
    confirm_known(prospect, "https://www.linkedin.com/in/fixture-colleague")
    assert prospect.known == "Fixture Colleague"
    desk.start(prospect, on=D, by="Gurpreet")
    cards = _by_step(desk, prospect)
    assert cards["S0"].status == "skipped"
    assert cards["S1"].owner == "Gurpreet"
    assert cards["S1"].due_on == D + timedelta(days=1)
    assert cards["S1"].status == "waiting"


def test_migration_sql_creates_only_the_six_tables_and_is_not_scheduled():
    sql = review_g2_sql()
    assert sql.startswith("-- UNAPPLIED\n")
    names = [path.name for path in migration_paths(MIGRATIONS)]
    assert "007_g2_new_tables.sql" not in names
    assert names == [
        "001_init.sql",
        "002_radar_extras.sql",
        "003_outreach.sql",
        "004_opportunity_notes.sql",
        "005_dm_variants.sql",
        "006_variant_choice.sql",
        "008_hidden_people.sql",
        "009_prepared_drafts.sql",
        "010_person_location.sql",
    ]
    with pytest.raises(ApplyRefused, match="v2-dev"):
        review_g2_sql(apply=True, branch="production")
    with pytest.raises(ApplyRefused, match="already exist"):
        review_g2_sql(apply=True, branch="br-polished-thunder-zae5b7dq", existing_tables=["prospects"])
    with pytest.raises(ApplyRefused, match="refusing to connect"):
        review_g2_sql(apply=True, branch="br-polished-thunder-zae5b7dq", existing_tables=[])
    assert list(NEW_TABLES) == [
        "prospects",
        "tasks",
        "drafts",
        "events",
        "contact_history",
        "connections",
    ]


def test_draft_helper_does_not_write_and_refuses_a_missing_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        draft_rows(tmp_path / "missing.jsonl")
    path = tmp_path / "one.jsonl"
    original = '{"prospect_id": 1, "task_id": "t", "step": "S0", "body": "", "rules_version": "v6"}\n'
    path.write_text(original, encoding="utf-8")
    rows = draft_rows(path)
    assert path.read_text(encoding="utf-8") == original
    assert rows[0]["rules_version"] == "v6.1"
    assert rows[0]["prospect_id"] == 1
