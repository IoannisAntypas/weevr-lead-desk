"""Writing rules v6 lint checks."""

from pathlib import Path

import lint

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / "writing_rules_v6.md").is_file():
    ROOT = Path(__file__).resolve().parent
RULES = ROOT / "writing_rules_v6.md"


def _example_bodies():
    text = RULES.read_text(encoding="utf-8")
    study = text.split("sample of 534): ", 1)[1].split("\n")[0]
    fear = text.split("S1, opener fear: ", 1)[1].split("\n")[0]
    return study, fear


def test_rules_file_stops_before_dashboard():
    text = RULES.read_text(encoding="utf-8")
    assert text.startswith("Writing rules v6\n")
    assert "How the dashboard works" not in text
    assert "Want the 60-second walkthrough?" in text.splitlines()[-1]


def test_plan_s1_study_example_passes_as_one_finding():
    study, _ = _example_bodies()
    r = lint.lint_draft({"channel": "DM", "body": study})
    assert r["lint_pass"], r["lint_failures"]
    assert r["_lint_finding_count"] == 1
    assert r["_lint_figures"] == ["98%", "64%"]
    assert r["word_count"] <= 60


def test_plan_s1_fear_example_passes():
    _, fear = _example_bodies()
    r = lint.lint_draft({"channel": "DM", "body": fear})
    assert r["lint_pass"], r["lint_failures"]
    assert r["_lint_figures"] == []


def test_empty_connection_note_passes():
    r = lint.lint_draft({"channel": "connection request", "body": ""})
    assert r["lint_pass"]
    assert r["word_count"] == 0


def test_connection_note_over_200_chars_fails():
    r = lint.lint_draft({"channel": "connection request", "body": "x" * 201})
    assert not r["lint_pass"]
    assert any(f.startswith("length") for f in r["lint_failures"])


def test_dm_over_60_words_fails():
    r = lint.lint_draft({"channel": "DM", "body": " ".join(["word"] * 61)})
    assert not r["lint_pass"]


def test_email_over_80_words_fails():
    r = lint.lint_draft(
        {"channel": "email", "subject": "one two", "body": "Sam, " + " ".join(["word"] * 80)}
    )
    assert not r["lint_pass"]


def test_subject_over_5_words_fails():
    r = lint.lint_draft(
        {
            "channel": "email",
            "subject": "one two three four five six",
            "body": "Sam, the offer stands.",
        }
    )
    assert not r["lint_pass"]


def test_email_missing_subject_fails():
    r = lint.lint_draft({"channel": "email", "body": "Sam, the offer stands."})
    assert not r["lint_pass"]


def test_first_word_i_or_we_fails():
    assert not lint.lint_draft({"channel": "DM", "body": "Sam, I think this matters."})["lint_pass"]
    assert not lint.lint_draft({"channel": "DM", "body": "Sam, We should talk."})["lint_pass"]


def test_i_built_engine_is_not_the_first_word():
    body = "Roger, Gurpreet mentioned he'd been in touch. I built the engine."
    r = lint.lint_draft({"channel": "email", "subject": "the survey", "body": body})
    assert r["lint_pass"], r["lint_failures"]


def test_banned_phrases_fail():
    for phrase in lint.BANNED_PHRASES:
        r = lint.lint_draft({"channel": "DM", "body": f"Sam, also {phrase} today."})
        assert not r["lint_pass"], phrase
        assert any("banned phrase" in f for f in r["lint_failures"])


def test_within_48_hours_is_not_within_an_hour():
    body = (
        "Sam, within 48 hours I will send the ten strongest findings "
        "that never made the report."
    )
    r = lint.lint_draft({"channel": "email", "subject": "the file", "body": body})
    assert r["lint_pass"], r["lint_failures"]


def test_two_percentages_one_sentence_is_one_finding():
    r = lint.lint_draft(
        {"channel": "DM", "body": "Sam, 98% said rethink, yet only 64% track usage."}
    )
    assert r["lint_pass"], r["lint_failures"]
    assert r["_lint_finding_count"] == 1


def test_two_percentages_two_sentences_fail_without_key_finding():
    r = lint.lint_draft({"channel": "DM", "body": "Sam, 10% said yes. Later, 20% said no."})
    assert not r["lint_pass"]


def test_two_sentence_finding_passes_when_key_finding_contains_both():
    r = lint.lint_draft(
        {
            "channel": "DM",
            "body": "Sam, 98% said rethink. Yet only 64% track usage.",
            "key_finding": "98% said rethink, yet only 64% track usage.",
        }
    )
    assert r["lint_pass"], r["lint_failures"]


def test_plan_number_phrases_are_not_figures():
    body = (
        "Sam, every big study has a slide 143. "
        "Want the 60-second walkthrough? "
        "Within 48 hours I'll send back the ten strongest findings that never made the report."
    )
    r = lint.lint_draft({"channel": "email", "subject": "the file", "body": body})
    assert r["_lint_figures"] == []
    assert r["lint_pass"], r["lint_failures"]


def test_link_fails_until_replied():
    r = lint.lint_draft({"channel": "DM", "body": "Sam, see https://example.com today."})
    assert not r["lint_pass"]
    r2 = lint.lint_draft(
        {"channel": "DM", "body": "Sam, see https://example.com today.", "replied": True}
    )
    assert r2["lint_pass"], r2["lint_failures"]


def test_walkthrough_ask_is_not_a_link_or_video():
    r = lint.lint_draft(
        {
            "channel": "DM",
            "body": "Sam, every big study has a slide 143. Want the 60-second walkthrough?",
        }
    )
    assert r["lint_pass"], r["lint_failures"]


def test_arachne_business_fails():
    r = lint.lint_draft({"channel": "DM", "body": "Sam, hello there today.", "business": "Arachne"})
    assert not r["lint_pass"]


def test_cli_does_not_write_input(tmp_path):
    p = tmp_path / "drafts.jsonl"
    p.write_text(
        '{"task_id": "x", "channel": "DM", "body": "Sam, hello there today.", "word_count": 4}\n',
        encoding="utf-8",
    )
    before = p.read_bytes()
    rc = lint.main([str(p)])
    assert rc == 0
    assert p.read_bytes() == before
