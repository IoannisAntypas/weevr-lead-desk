"""G2 rules for task cards. In memory only. No database connection.

Dates are calendar dates. "Today" is Europe/London when the caller does not
pass a date. Due dates for a cold start on day D come from the step table:
S0 is D, S2 is D+4, S3 is D+8, S4 is D+12, S5 is D+21. S1 has no date until
Accepted, then it is due the next day.

"The later card moves back a day" is read as postponed by one day, and
repeated until two open cards no longer share a due date. Sent does not
recalculate the step-table dates. S1's date comes from Accepted.

person_id stays optional. Nothing here looks up a person by name.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import lint

LONDON = ZoneInfo("Europe/London")

COLD_STEPS = (
    ("S0", "Gurpreet", "connection request", 0),
    ("S1", "Gurpreet", "DM", None),
    ("S2", "Yiannis", "email", 4),
    ("S3", "Gurpreet", "DM", 8),
    ("S4", "Yiannis", "email", 12),
    ("S5", "Yiannis", "email", 21),
)
WARM_STEPS = (
    ("W1", "Yiannis", "email", 0),
    ("W2", "Gurpreet", "DM", 5),
)
STEP_ORDER = ("S0", "S1", "S2", "S3", "S4", "S5", "W1", "W2", "Reply")
STATUSES = ("active", "replied", "meeting", "not now", "closed", "dropped", "do not send")
TASK_STATUSES = ("waiting", "due", "done", "skipped", "cancelled")
TONES = ("positive", "neutral", "negative", "referral")
OUTCOMES = ("meeting booked", "not now", "close")
OPEN = ("waiting", "due")
NOT_ACCEPTED_REASON = "Not accepted by day 5"
ALREADY_CONNECTED_REASON = "Already connected"


class StartRefused(Exception):
    """The prospect must not be started."""


@dataclass
class Prospect:
    name: str
    batch: str
    kind: str = "cold"
    status: str = ""
    person_id: int | None = None
    series_id: int | None = None
    opp_id: int | None = None
    company_id: int | None = None
    company: str = ""
    linkedin_mismatch: bool = False
    known: str = ""
    together: str = ""
    trigger: str = ""
    study: str = ""
    sample: str = ""
    markets: str = ""
    partner: str = ""
    cuts_missing: str = ""
    study_link: str = ""
    email: str = ""
    linkedin_url: str = ""
    connected_yiannis: bool = False
    connected_gurpreet: bool = False
    lock_date: date | None = None
    business: str = "Weevr"
    prospect_id: int | None = None
    started_on: date | None = None
    sleep_until: date | None = None
    closed_on: date | None = None
    pending_known: list = field(default_factory=list)


@dataclass
class Task:
    prospect_id: int
    step: str
    owner: str
    channel: str
    due_on: date | None
    status: str
    draft: str = ""
    version_sent: str | None = None
    text_sent: str = ""
    time_sent: datetime | None = None
    sent_by: str | None = None
    reason_skipped: str = ""
    task_id: int | None = None
    draft_due_on: date | None = None
    lint_fail_count: int = 0
    show_template: bool = False
    accepted: bool = False
    came_in: str = ""
    tone: str = ""


@dataclass
class DeskEvent:
    prospect_id: int | None
    kind: str
    actor: str
    happened_at: datetime
    task_id: int | None = None
    detail: str = ""
    event_id: int | None = None


class Desk:
    """The six new tables, held in lists. Existing tables are not stored here.

    Contact-log, contact-history, and lock-date checks are off unless
    ``enforce_contact_locks`` is true. This first build treats the list as
    not yet messaged. Already active, closed in 60 days, Do not send, and
    Arachne still refuse a start.
    """

    def __init__(self, *, enforce_contact_locks: bool = False) -> None:
        self.enforce_contact_locks = enforce_contact_locks
        self.prospects: list[Prospect] = []
        self.tasks: list[Task] = []
        self.drafts: list[dict] = []
        self.events: list[DeskEvent] = []
        self.contact_history: list[dict] = []
        self.connections: list[dict] = []
        self.people_rows: list[dict] = []
        self.linkedin_mismatches: list[dict] = []
        self._next_id = 1
        self._last_stamp: datetime | None = None

    def _id(self) -> int:
        value = self._next_id
        self._next_id += 1
        return value

    def tasks_for(self, prospect: Prospect) -> list[Task]:
        rows = [task for task in self.tasks if task.prospect_id == prospect.prospect_id]
        rows.sort(key=lambda task: STEP_ORDER.index(task.step) if task.step in STEP_ORDER else 99)
        return rows

    def task(self, prospect: Prospect, step: str) -> Task | None:
        """The open card for this step, or the latest card if none is open."""
        matches = [
            item
            for item in self.tasks
            if item.prospect_id == prospect.prospect_id and item.step == step
        ]
        if not matches:
            return None
        matches.sort(key=lambda item: item.task_id or 0)
        open_cards = [item for item in matches if item.status in OPEN]
        if open_cards:
            return open_cards[-1]
        return matches[-1]

    def current_sequence(self, prospect: Prospect) -> list[Task]:
        """The latest S0–S5 cards. An earlier finished sequence stays in history."""
        latest: dict[str, Task] = {}
        for task in self.tasks:
            if task.prospect_id != prospect.prospect_id or task.step not in {row[0] for row in COLD_STEPS}:
                continue
            previous = latest.get(task.step)
            if previous is None or (task.task_id or 0) >= (previous.task_id or 0):
                latest[task.step] = task
        return [latest[step] for step, _owner, _channel, _offset in COLD_STEPS if step in latest]

    def start(
        self,
        prospect: Prospect,
        *,
        on: date,
        by: str,
        contact_log: list[dict] | None = None,
    ) -> Prospect:
        self._refuse_start(prospect, on, contact_log or [])
        if prospect.prospect_id is None:
            prospect.prospect_id = self._id()
            self.prospects.append(prospect)
        self._note_linkedin(prospect, by, on)
        prospect.status = "active"
        prospect.started_on = on
        if prospect.kind != "warm":
            prospect.kind = "cold"
        self._schedule_s0_s5(prospect, on, by, reset=False)
        if prospect.connected_yiannis or prospect.connected_gurpreet:
            self._skip_s0_for_connection(prospect, on, by)
        self._resolve_days(prospect)
        self._write_study_drafts(prospect, by)
        detail = "warm; S0-S5 from study" if prospect.kind == "warm" else prospect.batch
        self._event(prospect, "start", by, self._stamp(), detail=detail)
        return prospect

    def advance(self, on: date, *, by: str = "Lead Desk") -> bool:
        """Apply the day. Returns whether anything changed, including a wake."""
        changed = False
        for prospect in list(self.prospects):
            if self._wake_if_due(prospect, on, by):
                changed = True
            if self._skip_unaccepted(prospect, on, by):
                changed = True
            if self._enforce_one_due(prospect, on):
                changed = True
        return changed

    def accept(self, prospect: Prospect, *, on: date, by: str) -> Task:
        s0 = self._require(prospect, "S0")
        if s0.status == "skipped":
            raise StartRefused(s0.reason_skipped or "S0 is skipped")
        s0.accepted = True
        s1 = self._require(prospect, "S1")
        if s1.status in ("skipped", "cancelled", "done"):
            raise StartRefused(f"S1 is {s1.status}")
        s1.due_on = on + timedelta(days=1)
        s1.draft_due_on = s1.due_on - timedelta(days=1)
        s1.status = "waiting"
        self._resolve_days(prospect)
        self._enforce_one_due(prospect, on)
        self._event(prospect, "accept", by, _at(on), task_id=s0.task_id, detail="S0 accepted")
        return s1

    def mark_sent(
        self,
        prospect: Prospect,
        step: str,
        *,
        on: date,
        by: str,
        text: str | None = None,
        version: str | None = None,
    ) -> Task:
        if step == "Reply":
            raise StartRefused("A Reply card needs Meeting booked, Not now, or Close")
        self.advance(on, by=by)
        task = self._require(prospect, step)
        if task.status in ("skipped", "cancelled", "done"):
            raise StartRefused(f"{step} is {task.status}")
        task.text_sent = task.draft if text is None else text
        task.version_sent = version
        task.sent_by = by
        task.time_sent = self._stamp()
        task.status = "done"
        self._event(
            prospect,
            "sent",
            by,
            task.time_sent,
            task_id=task.task_id,
            detail=f"{step} version {version or ''}".strip(),
        )
        self._release_next(prospect, task, on)
        self._enforce_one_due(prospect, on)
        return task

    def reply(
        self,
        prospect: Prospect,
        step: str,
        *,
        on: date,
        by: str,
        received_by: str,
        how: str,
        tone: str,
    ) -> Task:
        if tone not in TONES:
            raise StartRefused(f"tone must be one of {TONES}")
        existing = self.task(prospect, "Reply")
        if existing is not None and existing.status in OPEN:
            raise StartRefused("this prospect already has a Reply card")
        self.advance(on, by=by)
        tapped = self._require(prospect, step)
        for task in self.tasks_for(prospect):
            if task.status in OPEN:
                task.status = "cancelled"
        reply = self._add_task(prospect, "Reply", received_by, how, on, "due", by)
        reply.came_in = how
        reply.tone = tone
        prospect.status = "replied"
        self._event(
            prospect,
            "reply",
            by,
            self._stamp(),
            task_id=tapped.task_id,
            detail=f"{how}; {tone}; received by {received_by}",
        )
        return reply

    def choose_reply(
        self,
        prospect: Prospect,
        outcome: str,
        *,
        on: date,
        by: str,
        sleep_until: date | None = None,
    ) -> None:
        if outcome not in OUTCOMES:
            raise StartRefused(f"outcome must be one of {OUTCOMES}")
        reply = self.task(prospect, "Reply")
        if reply is None or reply.status not in OPEN:
            raise StartRefused("no open Reply card")
        if outcome == "meeting booked":
            prospect.status = "meeting"
            kind = "meeting"
            detail = "Meeting booked"
        elif outcome == "close":
            prospect.status = "closed"
            prospect.closed_on = on
            kind = "close"
            detail = "Close"
        else:
            if sleep_until is None:
                raise StartRefused("Not now needs a date")
            prospect.status = "not now"
            prospect.sleep_until = sleep_until
            kind = "not now"
            detail = sleep_until.isoformat()
        reply.status = "done"
        reply.time_sent = self._stamp()
        reply.sent_by = by
        self._event(prospect, kind, by, reply.time_sent, task_id=reply.task_id, detail=detail)

    def save_opener(
        self,
        prospect: Prospect,
        *,
        known: str,
        together: str,
        trigger: str,
        on: date,
        by: str,
    ) -> None:
        prospect.known = known
        prospect.together = together
        prospect.trigger = trigger
        self._event(prospect, "note", by, self._stamp(), detail="opener saved")

    def skip(self, prospect: Prospect, step: str, *, reason: str, on: date, by: str) -> Task:
        if not (reason or "").strip():
            raise StartRefused("Skip needs a reason")
        task = self._require(prospect, step)
        task.status = "skipped"
        task.reason_skipped = reason.strip()
        self._event(prospect, "note", by, self._stamp(), task_id=task.task_id, detail=f"skip {step}: {task.reason_skipped}")
        self._release_next(prospect, task, on)
        self._enforce_one_due(prospect, on)
        return task

    def drop(self, prospect: Prospect, *, on: date, by: str) -> None:
        prospect.status = "dropped"
        for task in self.tasks_for(prospect):
            if task.status in OPEN:
                task.status = "cancelled"
        self._event(prospect, "drop", by, self._stamp(), detail="dropped")

    def record_draft(
        self,
        prospect: Prospect,
        step: str,
        body: str,
        *,
        on: date,
        by: str,
        version: str | None = None,
        subject: str | None = None,
        key_finding: str | None = None,
    ) -> dict:
        task = self._require(prospect, step)
        payload = {
            "channel": task.channel,
            "body": body,
            "business": prospect.business,
        }
        if subject is not None:
            payload["subject"] = subject
        if key_finding:
            payload["key_finding"] = key_finding
        result = lint.lint_draft(payload)
        task.draft = body
        if not result["lint_pass"]:
            task.lint_fail_count += 1
        if task.lint_fail_count >= 2:
            task.show_template = True
        self.drafts.append(
            {
                "prospect_id": prospect.prospect_id,
                "task_id": task.task_id,
                "step": step,
                "version": version,
                "channel": task.channel,
                "subject": subject,
                "body": body,
                "hook_type": None,
                "fear": None,
                "word_count": result["word_count"],
                "lint_pass": result["lint_pass"],
                "lint_failures": list(result["lint_failures"]),
                "rules_version": "v6.1",
                "superseded": False,
                "draft_id": self._id(),
                "created_by": by,
                "created_at": self._stamp(),
                "show_template": task.show_template,
            }
        )
        return result

    def progress(self, prospect: Prospect) -> dict:
        sequence = self.current_sequence(prospect)
        sent = [task for task in sequence if task.status == "done"]
        last = None
        if sent:
            last_task = max(
                sent,
                key=lambda task: (task.time_sent or datetime.min.replace(tzinfo=LONDON), task.task_id or 0),
            )
            last = {
                "step": last_task.step,
                "owner": last_task.owner,
                "channel": last_task.channel,
                "on": last_task.time_sent.date() if last_task.time_sent else None,
            }
        upcoming = [task for task in sequence if task.status in OPEN and task.due_on is not None]
        nxt = None
        if upcoming:
            next_task = min(upcoming, key=lambda task: (task.due_on, STEP_ORDER.index(task.step)))
            nxt = {"step": next_task.step, "owner": next_task.owner, "channel": next_task.channel, "on": next_task.due_on}
        return {
            "steps": [
                {"step": task.step, "owner": task.owner, "sent": task.status == "done", "status": task.status}
                for task in sequence
            ],
            "sent": len(sent),
            "total": len(sequence),
            "last": last,
            "next": nxt,
        }

    def is_overdue(self, task: Task, on: date) -> bool:
        """Missed from the next morning. needs_reminder stays unused."""
        return _days_late(task, on) >= 1

    def needs_reminder(self, task: Task, on: date) -> bool:
        return _days_late(task, on) >= 5

    def _refuse_start(self, prospect: Prospect, on: date, contact_log: list[dict]) -> None:
        if (prospect.business or "").strip().casefold() == "arachne":
            raise StartRefused("Arachne is blocked")
        if prospect.status == "do not send":
            raise StartRefused("Do not send")
        if prospect.status == "active":
            raise StartRefused("already active")
        for other in self.prospects:
            if other.status == "active" and same_id(other.person_id, prospect.person_id):
                raise StartRefused("already active")
        if self._closed_recently(prospect, on):
            raise StartRefused("closed in the last 60 days")
        if not self.enforce_contact_locks:
            return
        lock_date = as_date(prospect.lock_date)
        if lock_date is not None and on <= lock_date:
            raise StartRefused("messaged in the last 60 days")
        if self._messaged(prospect, on):
            raise StartRefused("messaged in the last 60 days")
        window = on - timedelta(days=60)
        for row in contact_log:
            if not same_id(row.get("person_id"), prospect.person_id):
                continue
            contacted = as_date(row.get("contact_date"))
            if contacted is not None and contacted >= window and contacted <= on:
                raise StartRefused("messaged in the last 60 days")

    def _messaged(self, prospect: Prospect, on: date) -> bool:
        window = on - timedelta(days=60)
        for row in self.contact_history:
            sent = as_date(row.get("sent_on"))
            if sent is None or sent < window or sent > on:
                continue
            if same_id(row.get("person_id"), prospect.person_id):
                return True
            row_url = row.get("linkedin_url") or ""
            if any(_same_url(url, row_url) for url in self.match_urls(prospect)):
                return True
        return False

    def match_urls(self, prospect: Prospect) -> list[str]:
        """URLs used for matching. Does not write prospects.linkedin_url or people."""
        return resolve_linkedin(prospect, self.people_rows)["urls"]

    def _note_linkedin(self, prospect: Prospect, by: str, on: date) -> None:
        info = resolve_linkedin(prospect, self.people_rows)
        if not info["mismatch"]:
            return
        kept = prospect.linkedin_url
        prospect.linkedin_mismatch = True
        self.linkedin_mismatches.append(
            {
                "prospect_id": prospect.prospect_id,
                "person_id": prospect.person_id,
                "prospect_linkedin_url": kept,
                "people_linkedin_url": info["people_url"],
            }
        )
        if prospect.linkedin_url != kept:
            prospect.linkedin_url = kept
        self._event(prospect, "note", by, _at(on), detail="linkedin_url mismatch")

    def _skip_s0_for_connection(self, prospect: Prospect, on: date, by: str) -> None:
        s0 = self._require(prospect, "S0")
        s0.status = "skipped"
        s0.reason_skipped = ALREADY_CONNECTED_REASON
        s1 = self._require(prospect, "S1")
        if prospect.connected_gurpreet:
            s1.owner = "Gurpreet"
        elif prospect.connected_yiannis:
            s1.owner = "Yiannis"
        s1.status = "waiting"
        self._event(prospect, "skip", by, _at(on), task_id=s0.task_id, detail=ALREADY_CONNECTED_REASON)

    def _skip_unaccepted(self, prospect: Prospect, on: date, by: str) -> bool:
        if prospect.started_on is None:
            return False
        if on < prospect.started_on + timedelta(days=5):
            return False
        s0 = self.task(prospect, "S0")
        if s0 is None or s0.accepted or s0.status == "skipped":
            return False
        changed = False
        for step in ("S1", "S3"):
            task = self.task(prospect, step)
            if task is None or task.status not in OPEN:
                continue
            task.status = "skipped"
            task.reason_skipped = NOT_ACCEPTED_REASON
            self._event(prospect, "skip", by, _at(on), task_id=task.task_id, detail=NOT_ACCEPTED_REASON)
            changed = True
        return changed

    def _wake_if_due(self, prospect: Prospect, on: date, by: str) -> bool:
        wake_on = as_date(prospect.sleep_until)
        if prospect.status != "not now" or wake_on is None or on < wake_on:
            return False
        prospect.status = "active"
        prospect.kind = "warm"
        prospect.sleep_until = None
        prospect.started_on = on
        self._schedule_s0_s5(prospect, on, by, reset=True)
        self._resolve_days(prospect)
        self._write_study_drafts(prospect, by)
        self._event(prospect, "wake", by, self._stamp(), detail="warm; S0-S5 from study")
        return True

    def _closed_recently(self, prospect: Prospect, on: date) -> bool:
        rows = [prospect]
        for other in self.prospects:
            if other is prospect:
                continue
            if same_id(other.person_id, prospect.person_id):
                rows.append(other)
        for row in rows:
            closed_on = as_date(row.closed_on)
            if row.status == "closed" and closed_on is not None and on - closed_on <= timedelta(days=60):
                return True
        return False

    def _schedule_s0_s5(self, prospect: Prospect, on: date, by: str, *, reset: bool) -> None:
        existing = {}
        for task in self.tasks_for(prospect):
            if task.step in ("S0", "S1", "S2", "S3", "S4", "S5") and task.step not in existing:
                existing[task.step] = task
        for step, owner, channel, offset in COLD_STEPS:
            due = None if offset is None else on + timedelta(days=offset)
            status = "due" if step == "S0" else "waiting"
            task = existing.get(step) if reset else None
            if task is None:
                self._add_task(prospect, step, owner, channel, due, status, by)
                continue
            task.owner = owner
            task.channel = channel
            task.due_on = due
            task.draft_due_on = None if due is None else due - timedelta(days=1)
            task.status = status
            task.accepted = False
            task.reason_skipped = ""

    def _write_study_drafts(self, prospect: Prospect, by: str) -> None:
        study = (prospect.study or "").strip()
        if not study:
            return
        for task in self.tasks_for(prospect):
            if task.step not in ("S0", "S1", "S2", "S3", "S4", "S5"):
                continue
            if any(row.get("task_id") == task.task_id and (row.get("version") or "A") == "A" for row in self.drafts):
                continue
            task.draft = study
            self.drafts.append(
                {
                    "draft_id": self._id(),
                    "prospect_id": prospect.prospect_id,
                    "task_id": task.task_id,
                    "step": task.step,
                    "version": "A",
                    "channel": task.channel,
                    "subject": None,
                    "body": study,
                    "hook_type": "study",
                    "fear": None,
                    "word_count": len(study.split()),
                    "lint_pass": None,
                    "lint_failures": [],
                    "rules_version": "v6.1",
                    "superseded": False,
                    "created_by": by,
                    "created_at": self._stamp(),
                }
            )

    def _stamp(self) -> datetime:
        """A real London time, later than the previous stamp in this desk."""
        moment = datetime.now(LONDON)
        if self._last_stamp is not None and moment <= self._last_stamp:
            moment = self._last_stamp + timedelta(microseconds=1)
        self._last_stamp = moment
        return moment

    def _s0_card(self, prospect: Prospect) -> Task | None:
        for task in self.current_sequence(prospect):
            if task.step == "S0":
                return task
        return None

    def _s1_accepted(self, prospect: Prospect) -> bool:
        s0 = self._s0_card(prospect)
        return bool(s0 and s0.accepted)

    def _s0_settled(self, prospect: Prospect) -> bool:
        s0 = self._s0_card(prospect)
        return bool(s0 and s0.status in ("done", "skipped"))

    def _enforce_one_due(self, prospect: Prospect, on: date) -> bool:
        """Only the earliest open S0–S5 step may be due. Later steps stay waiting."""
        changed = False
        open_steps = [task for task in self.current_sequence(prospect) if task.status in OPEN]
        earliest = open_steps[0] if open_steps else None
        can = False
        if earliest is not None and earliest.due_on is not None and earliest.due_on <= on:
            if earliest.step == "S1":
                can = self._s1_accepted(prospect) and self._s0_settled(prospect)
            else:
                can = True
        for task in open_steps:
            want = "due" if can and task is earliest else "waiting"
            if task.status != want:
                task.status = want
                changed = True
        return changed

    def _release_next(self, prospect: Prospect, closed: Task, on: date) -> None:
        """After Sent or Skip, the next open step keeps a future date or moves to the next day."""
        sequence = self.current_sequence(prospect)
        seen = False
        earlier_open = False
        nxt = None
        for task in sequence:
            if task.task_id == closed.task_id:
                seen = True
                continue
            if not seen and task.status in OPEN:
                earlier_open = True
            if seen and task.status in OPEN and nxt is None:
                nxt = task
        if earlier_open or nxt is None:
            return
        if nxt.step == "S1" and not self._s1_accepted(prospect):
            return
        earliest = on + timedelta(days=1)
        if nxt.due_on is None or nxt.due_on < earliest:
            nxt.due_on = earliest
        nxt.draft_due_on = None if nxt.due_on is None else nxt.due_on - timedelta(days=1)
        nxt.status = "waiting"
        self._resolve_days(prospect)

    def _add_task(
        self,
        prospect: Prospect,
        step: str,
        owner: str,
        channel: str,
        due: date | None,
        status: str,
        by: str,
    ) -> Task:
        task = Task(
            prospect_id=prospect.prospect_id,
            step=step,
            owner=owner,
            channel=channel,
            due_on=due,
            status=status,
            task_id=self._id(),
            draft_due_on=None if due is None else due - timedelta(days=1),
        )
        self.tasks.append(task)
        when = due or prospect.started_on or london_today()
        self._event(prospect, "task", by, _at(when), task_id=task.task_id, detail=step)
        return task

    def _require(self, prospect: Prospect, step: str) -> Task:
        task = self.task(prospect, step)
        if task is None:
            raise StartRefused(f"no {step} card")
        return task

    def _resolve_days(self, prospect: Prospect) -> None:
        guard = 0
        while guard < 40:
            guard += 1
            dated = [
                task
                for task in self.tasks_for(prospect)
                if task.due_on is not None and task.status not in ("skipped", "cancelled")
            ]
            buckets: dict[date, list[Task]] = {}
            for task in dated:
                buckets.setdefault(task.due_on, []).append(task)
            clash = next((group for group in buckets.values() if len(group) > 1), None)
            if clash is None:
                return
            clash.sort(key=lambda task: STEP_ORDER.index(task.step) if task.step in STEP_ORDER else 99)
            later = clash[-1]
            later.due_on = later.due_on + timedelta(days=1)
            later.draft_due_on = later.due_on - timedelta(days=1)

    def _event(
        self,
        prospect: Prospect,
        kind: str,
        actor: str,
        when: datetime,
        *,
        task_id: int | None = None,
        detail: str = "",
    ) -> None:
        self.events.append(
            DeskEvent(
                prospect_id=prospect.prospect_id,
                kind=kind,
                actor=actor,
                happened_at=when,
                task_id=task_id,
                detail=detail,
                event_id=self._id(),
            )
        )


def london_today(now: datetime | None = None) -> date:
    moment = now or datetime.now(LONDON)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=LONDON)
    return moment.astimezone(LONDON).date()


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 9, 0, tzinfo=LONDON)


def _days_late(task: Task, on: date) -> int:
    if task.due_on is None or task.status not in OPEN:
        return 0
    return (on - task.due_on).days


def same_id(left, right) -> bool:
    """True when two ids are the same value, including int 226 and str '226'."""
    if left is None or right is None:
        return False
    left_text = str(left).strip()
    right_text = str(right).strip()
    if not left_text or not right_text:
        return False
    return left_text == right_text


def as_date(value):
    """Date from a date, datetime, or an ISO string such as '2026-11-20'."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])


def _same_url(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return left.strip().rstrip("/").casefold() == right.strip().rstrip("/").casefold()


def resolve_linkedin(prospect: Prospect, people_rows: list[dict]) -> dict:
    """How to match a LinkedIn URL. Does not write either side.

    When person_id is set and prospects.linkedin_url is empty, the people
    row's linkedin_url is used for matching only. When both are set and they
    differ, both are used and mismatch is true. Email is not read from people.
    """
    people_url = ""
    if prospect.person_id is not None:
        for row in people_rows:
            if row.get("person_id") == prospect.person_id:
                people_url = (row.get("linkedin_url") or "").strip()
                break
    own = (prospect.linkedin_url or "").strip()
    if own and people_url and not _same_url(own, people_url):
        return {"urls": [own, people_url], "mismatch": True, "people_url": people_url, "used_people_url": False}
    if not own and people_url:
        return {"urls": [people_url], "mismatch": False, "people_url": people_url, "used_people_url": True}
    if own:
        return {"urls": [own], "mismatch": False, "people_url": people_url, "used_people_url": False}
    return {"urls": [], "mismatch": False, "people_url": "", "used_people_url": False}
