"""Data quality screen. Read-only."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from lead_desk.logic import format_date
from lead_desk.quality import FIELD_LABELS, FIELDS, assess_desk, drilldown_csv, filter_series

MARK = {"filled": "✓", "missing": "✗", "not_published": "n/p"}


def _field_cell(field: dict) -> str:
    text = f"{field['fill_pct']}%"
    if field["not_published"]:
        text += f" ({field['not_published']} n/p)"
    return text


def render_quality(model: dict) -> None:
    report = assess_desk(model["leads"])
    st.caption(
        "A series is ready to contact when its latest edition has a finding, a sample size, "
        "a respondent type, and cuts missing, and the series has a next edition. "
        "\"Not published\" counts as answered and is marked n/p. A blank is missing."
    )
    companies = report["companies"]
    if not companies:
        st.info("No series to check yet.")
        return
    st.subheader("By company")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Company": row["company"],
                    "Series": row["series_count"],
                    "Ready": row["ready_count"],
                    "Ready %": f"{row['ready_pct']}%",
                    **{FIELD_LABELS[key]: _field_cell(row["fields"][key]) for key in FIELDS},
                }
                for row in companies
            ]
        ),
        hide_index=True,
        width="stretch",
    )
    st.subheader("By series")
    firms = ["All", *sorted({row["company"] for row in report["series"]})]
    left, right = st.columns([2, 1])
    with left:
        company = st.selectbox("Company", firms, key="quality_company")
    with right:
        only_missing = st.toggle("Only not ready", key="quality_not_ready")
    shown = filter_series(report["series"], company=company, only_not_ready=only_missing)
    st.caption(f"{len(shown)} series.")
    if not shown:
        st.info("Every series in this filter is ready to contact.")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Company": row["company"],
                        "Series": row["series"],
                        "Edition": row["edition_title"],
                        "Edition date": format_date(row["edition_date"]) if row["edition_date"] else "",
                        **{FIELD_LABELS[key]: MARK[row["marks"][key]] for key in FIELDS},
                        "Ready": "✓" if row["ready"] else "✗",
                    }
                    for row in shown
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    st.download_button(
        "Download series (CSV)",
        data=drilldown_csv(shown).encode("utf-8"),
        file_name="lead-desk-data-quality.csv",
        mime="text/csv",
    )
    people = report["people"]
    st.subheader("People")
    st.caption(
        "Active series with no group A or B contact who has both a title and a LinkedIn URL, "
        "and how many contacts are still marked guess."
    )
    missing = people["missing_contacts"]
    if not missing:
        st.caption("Every active series has an A or B contact with a title and a LinkedIn URL.")
    else:
        st.dataframe(
            pd.DataFrame(
                [{"Company": row["company"], "Series": row["series"]} for row in missing]
            ),
            hide_index=True,
            width="stretch",
        )
    guesses = people["guess_by_company"]
    if not guesses:
        st.caption("No guess contacts.")
    else:
        st.dataframe(
            pd.DataFrame(
                [{"Company": row["company"], "Guess contacts": row["guess_contacts"]} for row in guesses]
            ),
            hide_index=True,
            width="stretch",
        )
