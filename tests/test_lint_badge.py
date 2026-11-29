"""The on-screen badge uses lint.badge and follows edits. No database."""

from streamlit.testing.v1 import AppTest

SCRIPT = """
import streamlit as st
from lint import lint_draft
from lead_desk.lint_badge import show_lint_badge

text = st.text_area("LinkedIn draft", value="Harvey, the gap is the story.", key="draft")
show_lint_badge(lint_draft({"channel": "connection note", "body": text, "business": "Weevr"}))
"""


def _markdown(at: AppTest) -> list[str]:
    return [item.value for item in at.markdown]


def test_badge_passes_then_fails_when_the_draft_is_edited():
    app = AppTest.from_string(SCRIPT).run()
    assert not app.exception
    assert ":green-badge[pass]" in _markdown(app)
    assert any(item.value == "6 words" for item in app.caption)

    app.text_area[0].set_value("I wanted to reach out. See https://example.com").run()
    assert not app.exception
    assert ":red-badge[fail]" in _markdown(app)
    caption = " ".join(item.value for item in app.caption)
    assert "first word after greeting is I or We" in caption
    assert "banned phrase: 'I wanted to reach out'" in caption
    assert "no links or video until they have replied: link" in caption


def test_empty_connection_note_badge_passes():
    app = AppTest.from_string(SCRIPT).run()
    app.text_area[0].set_value("").run()
    assert not app.exception
    assert ":green-badge[pass]" in _markdown(app)
    assert any(item.value == "0 words" for item in app.caption)
