"""Read draft JSONL into row dicts. Does not insert and does not write the file."""

from __future__ import annotations

import json
from pathlib import Path


def draft_rows(path: Path | None) -> list[dict]:
    """Tag each object with rules_version v6.1. Refuses when the file is missing."""
    if path is None or not Path(path).is_file():
        raise FileNotFoundError("source file is missing")
    rows = []
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip():
            continue
        row = dict(json.loads(line))
        row["rules_version"] = "v6.1"
        row["superseded"] = bool(row.get("superseded", False))
        rows.append(row)
    return rows
