"""Weekly draft CSV, used only when radar.db left dm_a and dm_b empty.

The folder layout is weekly/<YYYY-MM-DD>/drafts.csv. The file is opened
read-only. A missing file or a missing column is an empty value, not an error.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path


def newest_drafts_csv(root: str | Path | None) -> tuple[date | None, Path | None]:
    """Newest drafts.csv under a weekly directory, or the file itself."""
    if root is None:
        return None, None
    path = Path(root)
    if not path.exists():
        return None, None
    if path.is_file():
        week = _week_name(path.parent.name)
        return week, path
    found: list[tuple[date, Path]] = []
    if not path.is_dir():
        return None, None
    for child in path.iterdir():
        if not child.is_dir():
            continue
        week = _week_name(child.name)
        csv_path = child / "drafts.csv"
        if week is None or not csv_path.is_file():
            continue
        found.append((week, csv_path))
    if not found:
        return None, None
    found.sort()
    return found[-1]


def load_drafts_csv(path: str | Path | None) -> list[dict]:
    """Rows of opp_id, dm_a, dm_b. Absent columns become None."""
    if path is None:
        return []
    file_path = Path(path)
    if not file_path.is_file():
        return []
    with file_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        rows = []
        for raw in reader:
            if not raw:
                continue
            opp = _clean(raw.get("opp_id"))
            if opp is None:
                continue
            try:
                opp_id = int(opp)
            except ValueError:
                continue
            rows.append(
                {
                    "opp_id": opp_id,
                    "dm_a": _clean(raw.get("dm_a")),
                    "dm_b": _clean(raw.get("dm_b")),
                }
            )
    return rows


def fallback_statements(rows: list[dict], week: date | None) -> list[tuple[str, list]]:
    """Fill dm_a and dm_b only where radar left both empty. Never touches human columns."""
    week_text = week.isoformat() if week else None
    statements = []
    sql = """
        UPDATE opportunities SET
            dm_a = $1::text,
            dm_b = $2::text,
            linkedin_note = CASE
                WHEN linkedin_note IS NULL OR btrim(linkedin_note) = '' THEN $3::text
                ELSE linkedin_note
            END,
            draft_week = $4::date,
            updated_at = now()
        WHERE opp_id = $5::bigint
          AND (dm_a IS NULL OR btrim(dm_a) = '')
          AND (dm_b IS NULL OR btrim(dm_b) = '')
    """
    for row in rows:
        if row.get("dm_a") is None and row.get("dm_b") is None:
            continue
        statements.append(
            (sql, [row.get("dm_a"), row.get("dm_b"), row.get("dm_a"), week_text, row["opp_id"]])
        )
    return statements


def _week_name(name: str) -> date | None:
    try:
        return date.fromisoformat(name)
    except ValueError:
        return None


def _clean(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
