"""Pass or fail badge for a writing-rules v6 lint result.

Display only. Nothing here is written to a database.
"""

from __future__ import annotations

import streamlit as st

import lint


def show_lint_badge(result: dict) -> None:
    """Show lint.badge for the draft on screen, plus the failures to fix."""
    label = lint.badge(bool(result.get("lint_pass")))
    st.badge(label, color="green" if label == "pass" else "red")
    bits = []
    words = result.get("word_count")
    if isinstance(words, int):
        bits.append(f"{words} words")
    failures = [str(item) for item in result.get("lint_failures") or []]
    if failures:
        bits.append("Fix before sending: " + "; ".join(failures))
    if bits:
        st.caption(" · ".join(bits))
