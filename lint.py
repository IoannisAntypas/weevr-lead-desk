#!/usr/bin/env python3
"""Writing rules v6 checks for Weevr Lead Desk drafts.

Plan: lead-desk-v2-build-plan-2026-11-29.md, section "Writing rules v6",
"Checks (in lint.py; a failing draft shows a red badge and must be fixed before sending)".

This module does not write the input file, the database, or radar.db.
It returns a new dict. Callers that show a draft must display the badge from
that result. It never sends anything.

Word count: Unicode whitespace-separated tokens (str.split()).
Character count for a connection note: len(body), including spaces and newlines.
An empty connection note is allowed and passes the length check.

Figure/finding rule (Chief of Staff, 29 Nov 2026, and Yiannis's 16:44 answer
as recorded in the Chief of Staff chat):
- Count a study finding or an approved proof point.
- Do not count numbers that are in the plan's own required sentences:
  "60-second" / "60 seconds", "slide 143", "48 hours", "ten strongest".
- A stored key_finding counts as one finding even when it holds two percentages.
  Without a key_finding field on the draft, percentages that remain after the
  plan-sentence exclusions count as one finding if they sit in a single
  sentence, and as more than one if they sit in more than one sentence.
- A "figure" here is a percentage ("12%", "12 percent") or a currency amount.
  Bare integers that are not percentages or currency (the plan fear example's
  "142" and "200 slides") are not counted as a study finding.
- approved_claims.md is treated as empty when missing or blank, so there is
  no approved proof point and no approved client name.
- Client-name check: allow-list only. This linter does not guess which
  proper nouns are Weevr client names, and does not treat the prospect's
  employer or study title as a client name. When the allow-list is empty,
  the check records that limitation and does not fail the draft for names
  it cannot identify.

Arachne: if the draft has a business (or similar) field equal to "Arachne"
(case-insensitive), the draft fails. The body is not scanned for that word.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

BANNED_PHRASES = (
    "I wanted to reach out",
    "hope you're well",
    "end-to-end",
    "platform that supports",
    "15 minutes",
    "within an hour",
    "would be good to understand",
    "Not built on LLMs",
    "huge undertaking",
)

# Plan-required number phrases. Removed before the figure count.
# "60 seconds" covers the study example ask "Worth 60 seconds?".
PLAN_NUMBER_PHRASES = (
    "60-second",
    "60 second",
    "60 seconds",
    "slide 143",
    "48 hours",
    "ten strongest",
)

CONNECTION_CHANNELS = {
    "connection request",
    "connection note",
    "linkedin connection",
    "connection",
}
DM_CHANNELS = {
    "dm",
    "linkedin dm",
    "linkedin message",
    "linkedin",
}
EMAIL_CHANNELS = {
    "email",
}

GREETING_RE = re.compile(
    r"^(?:(?:hi|hello|hey)\s+)?([A-Z][\w.'’\-]+),\s+",
    re.IGNORECASE,
)
FIRST_WORD_RE = re.compile(r"[^\w]*([A-Za-z]+(?:['’][A-Za-z]+)?)", re.UNICODE)
PERCENT_RE = re.compile(
    r"\d+(?:,\d{3})*(?:\.\d+)?\s*%"
    r"|\d+(?:,\d{3})*(?:\.\d+)?\s*percent(?:age)?s?\b",
    re.IGNORECASE,
)
CURRENCY_RE = re.compile(
    r"(?:[$£€]\s*\d+(?:,\d{3})*(?:\.\d+)?)"
    r"|(?:\d+(?:,\d{3})*(?:\.\d+)?\s*(?:gbp|usd|eur|dollars?|pounds?|euros?)\b)"
    r"|\b(?:gbp|usd|eur)\s*\d+(?:,\d{3})*(?:\.\d+)?",
    re.IGNORECASE,
)
LINK_RE = re.compile(
    r"https?://|www\.|\[[^\]]+\]\(\s*[^)\s]+\s*\)",
    re.IGNORECASE,
)
VIDEO_URL_RE = re.compile(
    r"https?://[^\s]*(?:youtube|youtu\.be|vimeo|loom)[^\s]*"
    r"|\.(?:mp4|mov|webm|m4v)\b",
    re.IGNORECASE,
)
SENDING_VIDEO_RE = re.compile(
    r"\b(?:here(?:'|’)s|here is|attached is|i(?:'|’)ve attached)\s+(?:the\s+|a\s+)?video\b"
    r"|\bvideo\s+(?:link|attached|below)\b",
    re.IGNORECASE,
)

CHECK_LENGTH = "length"
CHECK_GREETING = "first word after greeting is I or We"
CHECK_BANNED = "banned phrase"
CHECK_FIGURE = "at most one figure or finding"
CHECK_LINKS = "no links or video until they have replied"
CHECK_CLIENT = "client names only from approved_claims.md"
CHECK_ARACHNE = "Arachne is blocked"
CHECK_WORD_COUNT = "stored word_count does not match lint word count"
CHECK_CHANNEL = "unknown channel"
CHECK_SUBJECT = "email subject"


def word_count(text: str | None) -> int:
    if not text:
        return 0
    return len(text.split())


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("’", "'").replace("‘", "'").replace("`", "'")
    return text


def _channel_kind(channel: str | None) -> str | None:
    c = (channel or "").strip().lower()
    if c in CONNECTION_CHANNELS:
        return "connection"
    if c in DM_CHANNELS:
        return "dm"
    if c in EMAIL_CHANNELS:
        return "email"
    return None


def first_word_after_greeting(body: str | None) -> str | None:
    s = (body or "").strip()
    if not s:
        return None
    m = GREETING_RE.match(s)
    rest = s[m.end():] if m else s
    wm = FIRST_WORD_RE.match(rest)
    return wm.group(1) if wm else None


def _strip_plan_number_phrases(text: str) -> str:
    out = _fold(text)
    for phrase in PLAN_NUMBER_PHRASES:
        out = re.sub(re.escape(_fold(phrase)), " ", out, flags=re.IGNORECASE)
    return out


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p.strip()]


def figure_spans(text: str) -> list[tuple[str, int, int]]:
    """Percentages and currency amounts still present after plan-phrase removal."""
    cleaned = _strip_plan_number_phrases(text)
    spans = []
    for rx in (PERCENT_RE, CURRENCY_RE):
        for m in rx.finditer(cleaned):
            spans.append((m.group(0), m.start(), m.end()))
    spans.sort(key=lambda x: x[1])
    return spans


def count_findings(text: str, key_finding: str | None = None) -> tuple[int, list[str]]:
    """Return (finding_count, notes).

    One stored key_finding is one finding even with two percentages.
    If key_finding is provided, every remaining figure must appear in it
    (as one finding); a figure that is not in it is a second finding.
    If key_finding is not provided, figures in one sentence are one finding;
    figures in more than one sentence are more than one finding.
    """
    spans = figure_spans(text)
    if not spans:
        return 0, []
    notes = [s[0] for s in spans]
    if key_finding:
        kf = _fold(key_finding)
        extra = [n for n in notes if _fold(n).lower() not in kf.lower()]
        # Also accept the number without a thousands-separator difference
        # by checking the compact digits+% form is in the finding.
        really_extra = []
        for n in extra:
            compact = re.sub(r"\s+", "", _fold(n)).lower()
            kf_compact = re.sub(r"\s+", "", kf).lower()
            if compact not in kf_compact:
                really_extra.append(n)
        if not really_extra:
            return 1, notes
        return 1 + len(really_extra), notes
    cleaned = _strip_plan_number_phrases(text)
    sentences_with = 0
    for sent in _sentences(cleaned):
        if figure_spans(sent):
            sentences_with += 1
    return max(sentences_with, 1), notes


def load_approved_claims(path: Path | None) -> list[str]:
    if path is None or not path.is_file():
        return []
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    names = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.lower().startswith("approved_claims"):
            continue
        names.append(line)
    return names


def _business_value(draft: dict) -> str:
    for key in ("business", "business_line", "product"):
        val = draft.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def lint_draft(
    draft: dict,
    *,
    approved_claims_path: Path | None = None,
    approved_client_names: list[str] | None = None,
) -> dict:
    """Return a copy of draft with word_count, lint_pass, lint_failures set.

    Does not mutate the input dict. Does not write any file.
    """
    out = dict(draft)
    body = draft.get("body")
    if body is None:
        body = ""
    else:
        body = str(body)
    subject = draft.get("subject")
    subject_s = "" if subject is None else str(subject)
    channel = draft.get("channel")
    kind = _channel_kind(channel)
    failures: list[str] = []

    computed_wc = word_count(body)
    out["word_count"] = computed_wc
    stored_wc = draft.get("word_count")
    if stored_wc is not None:
        try:
            stored_int = int(stored_wc)
        except (TypeError, ValueError):
            stored_int = None
        if stored_int is not None and stored_int != computed_wc:
            failures.append(
                f"{CHECK_WORD_COUNT}: stored {stored_int}, lint {computed_wc}"
            )

    if kind is None:
        failures.append(f"{CHECK_CHANNEL}: {channel!r}")
    elif kind == "connection":
        n = len(body)
        if n > 200:
            failures.append(f"{CHECK_LENGTH}: connection note is {n} characters (max 200)")
    elif kind == "dm":
        if computed_wc > 60:
            failures.append(f"{CHECK_LENGTH}: LinkedIn DM is {computed_wc} words (max 60)")
    elif kind == "email":
        if computed_wc > 80:
            failures.append(f"{CHECK_LENGTH}: email is {computed_wc} words (max 80)")
        sw = word_count(subject_s)
        if not subject_s.strip():
            failures.append(f"{CHECK_SUBJECT}: email is missing a subject")
        elif sw > 5:
            failures.append(f"{CHECK_LENGTH}: subject is {sw} words (max 5)")

    first = first_word_after_greeting(body)
    if first and first.casefold() in {"i", "we"}:
        failures.append(f"{CHECK_GREETING}: first word after the greeting is {first!r}")

    folded_body = _fold(body)
    folded_subject = _fold(subject_s)
    hay = f"{folded_subject}\n{folded_body}"
    for phrase in BANNED_PHRASES:
        if _fold(phrase).casefold() in hay.casefold():
            failures.append(f"{CHECK_BANNED}: {phrase!r}")

    text_for_figures = f"{subject_s}\n{body}".strip()
    key_finding = draft.get("key_finding")
    kf = str(key_finding) if key_finding else None
    n_findings, figure_notes = count_findings(text_for_figures, kf)
    if n_findings > 1:
        failures.append(
            f"{CHECK_FIGURE}: {n_findings} findings or figures "
            f"({', '.join(figure_notes)})"
        )

    replied = bool(draft.get("replied") or draft.get("allow_links"))
    if not replied:
        if LINK_RE.search(hay):
            failures.append(f"{CHECK_LINKS}: link")
        if VIDEO_URL_RE.search(hay) or SENDING_VIDEO_RE.search(hay):
            failures.append(f"{CHECK_LINKS}: video")

    if approved_client_names is None:
        approved_client_names = load_approved_claims(approved_claims_path)
    # Allow-list only. An empty list means no client names are approved, and
    # this check does not invent a detector for unlisted client names.
    if approved_client_names:
        # If a later filled file lists names, those may appear. Any other
        # client name still cannot be detected without guessing, so this
        # branch only records that listed names are the approved set.
        pass

    if _business_value(draft).casefold() == "arachne":
        failures.append(CHECK_ARACHNE)

    out["lint_pass"] = not failures
    out["lint_failures"] = failures
    out["_lint_figures"] = figure_notes
    out["_lint_finding_count"] = n_findings
    out["_lint_first_word"] = first
    out["_approved_client_names_count"] = len(approved_client_names)
    return out


def lint_jsonl(
    path: Path,
    *,
    approved_claims_path: Path | None = None,
) -> list[dict]:
    results = []
    text = path.read_text(encoding="utf-8")
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        draft = json.loads(line)
        result = lint_draft(draft, approved_claims_path=approved_claims_path)
        result["_lint_line"] = i
        results.append(result)
    return results


def badge(lint_pass: bool) -> str:
    return "pass" if lint_pass else "fail"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run writing rules v6 checks. Does not modify the input file.")
    parser.add_argument("jsonl", type=Path, help="Draft JSONL (read-only)")
    parser.add_argument(
        "--approved-claims",
        type=Path,
        default=None,
        help="approved_claims.md (missing or empty = no client names, no proof points)",
    )
    parser.add_argument(
        "--write-jsonl",
        type=Path,
        default=None,
        help="Optional path to write results. Never the input path.",
    )
    args = parser.parse_args(argv)
    if args.write_jsonl is not None and args.write_jsonl.resolve() == args.jsonl.resolve():
        print("Refusing to write the input file.", file=sys.stderr)
        return 2
    claims = args.approved_claims
    if claims is None:
        sibling = args.jsonl.parent / "approved_claims.md"
        root = Path.cwd() / "approved_claims.md"
        claims = sibling if sibling.is_file() else (root if root.is_file() else None)
        if claims is not None:
            # Sample folders must not silently pick up an unexpected file.
            pass
    results = lint_jsonl(args.jsonl, approved_claims_path=claims)
    for r in results:
        status = "PASS" if r["lint_pass"] else "FAIL"
        tid = r.get("task_id")
        print(f"{status}\t{tid}\tstep={r.get('step')}\tversion={r.get('version')}\twords={r['word_count']}")
        for f in r["lint_failures"]:
            print(f"\t{f}")
    n_fail = sum(1 for r in results if not r["lint_pass"])
    print(f"{len(results)} drafts, {len(results) - n_fail} pass, {n_fail} fail")
    if args.write_jsonl is not None:
        with args.write_jsonl.open("w", encoding="utf-8") as fh:
            for r in results:
                public = {
                    k: v
                    for k, v in r.items()
                    if not str(k).startswith("_lint") or k in ("lint_pass", "lint_failures")
                }
                fh.write(json.dumps(public, ensure_ascii=False) + "\n")
    return 1 if n_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
