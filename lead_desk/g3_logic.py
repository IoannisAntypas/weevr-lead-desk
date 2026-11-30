"""Which cards a founder sees. No database and no sending."""

from __future__ import annotations

from datetime import date, timedelta

from lead_desk.g2_engine import Desk, Prospect, Task

COLD_STEPS = ("S0", "S1", "S2", "S3", "S4", "S5")
PIPELINE_COLUMNS = (
    "Not started",
    "S0",
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "Replied",
    "Meeting",
    "Closed",
)


def founder_name(user_name: str) -> str:
    text = (user_name or "").strip().casefold()
    if text == "yiannis":
        return "Yiannis"
    if text == "gurpreet":
        return "Gurpreet"
    return (user_name or "").strip()


def other_founder(user_name: str) -> str:
    name = founder_name(user_name)
    if name == "Yiannis":
        return "Gurpreet"
    if name == "Gurpreet":
        return "Yiannis"
    return ""


def _mine(task: Task, user_name: str) -> bool:
    return task.owner == founder_name(user_name)


def _open(task: Task) -> bool:
    return task.status in ("due", "waiting")


def do_today(desk: Desk, user_name: str, on: date) -> list[tuple[Prospect, Task]]:
    rows = []
    for prospect in desk.prospects:
        for task in desk.tasks_for(prospect):
            if not _mine(task, user_name) or task.status != "due" or task.due_on is None:
                continue
            if task.step == "Reply":
                continue
            if task.due_on <= on:
                rows.append((prospect, task))
    rows.sort(key=lambda item: (0 if desk.is_overdue(item[1], on) else 1, item[1].due_on, item[1].step))
    return rows


def replies(desk: Desk, user_name: str) -> list[tuple[Prospect, Task]]:
    rows = []
    for prospect in desk.prospects:
        for task in desk.tasks_for(prospect):
            if task.step == "Reply" and _mine(task, user_name) and _open(task):
                rows.append((prospect, task))
    return rows


def waiting_on(desk: Desk, user_name: str, on: date) -> list[tuple[Prospect, Task]]:
    other = other_founder(user_name)
    if not other:
        return []
    shared = set()
    for prospect in desk.prospects:
        owners = {task.owner for task in desk.tasks_for(prospect)}
        if founder_name(user_name) in owners and other in owners:
            shared.add(prospect.prospect_id)
    rows = []
    for prospect in desk.prospects:
        if prospect.prospect_id not in shared:
            continue
        for task in desk.tasks_for(prospect):
            if task.owner != other or task.status != "due" or task.due_on is None:
                continue
            if task.due_on <= on:
                rows.append((prospect, task))
    rows.sort(key=lambda item: (0 if desk.is_overdue(item[1], on) else 1, item[1].due_on))
    return rows


def coming_up(desk: Desk, user_name: str, on: date) -> list[tuple[Prospect, Task]]:
    last = on + timedelta(days=7)
    rows = []
    for prospect in desk.prospects:
        for task in desk.tasks_for(prospect):
            if not _mine(task, user_name) or not _open(task) or task.due_on is None:
                continue
            if on < task.due_on <= last:
                rows.append((prospect, task))
    rows.sort(key=lambda item: (item[1].due_on, item[1].step))
    return rows


def contact_panels(desk: Desk, user_name: str, on: date) -> dict:
    """Do now is overdue. Do today is due today and not overdue. Coming up is the next 7 days."""
    due = do_today(desk, user_name, on)
    return {
        "do_now": [item for item in due if desk.is_overdue(item[1], on)],
        "do_today": [item for item in due if not desk.is_overdue(item[1], on)],
        "coming_up": coming_up(desk, user_name, on),
        "replies": replies(desk, user_name),
        "waiting": waiting_on(desk, user_name, on),
    }


def counts(desk: Desk, user_name: str, on: date) -> dict:
    today = do_today(desk, user_name, on)
    overdue = [item for item in today if desk.is_overdue(item[1], on)]
    return {
        "due": len(today),
        "overdue": len(overdue),
        "replies": len(replies(desk, user_name)),
        "waiting": len(waiting_on(desk, user_name, on)),
    }


def why_line(prospect: Prospect) -> str:
    if (prospect.known or "").strip():
        return f"Knows {prospect.known.strip()}"
    if (prospect.together or "").strip():
        return prospect.together.strip()
    if (prospect.trigger or "").strip():
        return prospect.trigger.strip()
    study = (prospect.study or "").strip()
    if not study:
        return "No study recorded"
    return study.split("\n", 1)[0][:140]


def opener_used(prospect: Prospect) -> str:
    if (prospect.known or "").strip():
        return "known"
    if (prospect.together or "").strip():
        return "together"
    if (prospect.trigger or "").strip():
        return "trigger"
    if (prospect.study or "").strip():
        return "study"
    return "none"


def format_due(day: date | None) -> str:
    if day is None:
        return ""
    return f"{day.strftime('%a')} {day.day} {day.strftime('%b')}"


def progress_line(desk: Desk, prospect: Prospect) -> tuple[str, str]:
    info = desk.progress(prospect)
    parts = []
    for task in desk.tasks_for(prospect):
        if task.step not in COLD_STEPS:
            continue
        letter = "G" if task.owner == "Gurpreet" else "Y"
        mark = "●" if task.status == "done" else "○"
        parts.append(f"{task.step}·{letter} {mark}")
    last = info["last"]
    nxt = info["next"]
    last_bit = "none yet"
    if last and last["on"]:
        last_bit = f"{last['owner']}, {last['channel']}, {format_due(last['on'])}"
    next_bit = "none"
    if nxt and nxt["on"]:
        next_bit = f"{nxt['owner']}, {nxt['channel']}, {format_due(nxt['on'])}"
    summary = f"{info['sent']} of {info['total']} sent · last: {last_bit} · next: {next_bit}"
    return " ".join(parts), summary


def handoff_note(desk: Desk, prospect: Prospect, task: Task) -> str:
    """Note on the next card after the other founder marks Sent."""
    sent = [
        event
        for event in desk.events
        if event.kind == "sent" and event.prospect_id == prospect.prospect_id and event.actor != task.owner
    ]
    if not sent or task.status == "done":
        return ""
    last = max(sent, key=lambda event: (event.happened_at, event.event_id or 0))
    sent_task = next((item for item in desk.tasks_for(prospect) if item.task_id == last.task_id), None)
    if sent_task is None:
        return ""
    return (
        f"{last.actor} sent {sent_task.step} to {prospect.name}. "
        f"Your {task.step} is due {format_due(task.due_on)}."
    )


def pipeline_column(prospect: Prospect, tasks: list[Task]) -> str:
    if prospect.status == "replied":
        return "Replied"
    if prospect.status == "meeting":
        return "Meeting"
    if prospect.status == "closed":
        return "Closed"
    sequence = [task for task in tasks if task.step in COLD_STEPS]
    if not sequence or prospect.status not in ("active", "not now", "dropped"):
        if not sequence:
            return "Not started"
    open_steps = [task for task in sequence if task.status in ("due", "waiting")]
    if open_steps:
        return open_steps[0].step
    done = [task for task in sequence if task.status == "done"]
    if done:
        return done[-1].step
    return "Not started"


def pilot_table(desk: Desk, batch: str = "pilot-1") -> dict:
    prospects = [item for item in desk.prospects if item.batch == batch]
    tasks = [task for prospect in prospects for task in desk.tasks_for(prospect)]
    sent = [task for task in tasks if task.status == "done" and task.step != "Reply"]
    replies = [prospect for prospect in prospects if prospect.status in ("replied", "meeting", "closed")]
    meetings = [prospect for prospect in prospects if prospect.status == "meeting"]

    def replied_ids(prospect: Prospect) -> set:
        """The card Reply was tapped on. Other sends to that prospect are not replies."""
        return {
            event.task_id
            for event in desk.events
            if event.kind == "reply" and event.prospect_id == prospect.prospect_id and event.task_id is not None
        }

    def rate(group: list[Task]) -> str:
        count = len(group)
        replied = 0
        for task in group:
            prospect = next(item for item in prospects if item.prospect_id == task.prospect_id)
            if task.task_id in replied_ids(prospect):
                replied += 1
        return f"decide at 40 sends ({count} sent, {replied} replied)" if count < 40 else (
            f"{round(100 * replied / count)}% of {count} sends ({replied} replied)" if count else "decide at 40 sends (0 sent, 0 replied)"
        )

    by_step = {step: rate([task for task in sent if task.step == step]) for step in COLD_STEPS}
    by_opener: dict[str, list[Task]] = {}
    for task in sent:
        prospect = next(item for item in prospects if item.prospect_id == task.prospect_id)
        by_opener.setdefault(opener_used(prospect), []).append(task)
    return {
        "batch": batch,
        "started": len([item for item in prospects if item.started_on]),
        "sent": len(sent),
        "replies": len(replies),
        "meetings": len(meetings),
        "by_step": by_step,
        "by_sender": {
            name: rate([task for task in sent if task.sent_by == name]) for name in ("Yiannis", "Gurpreet")
        },
        "by_version": {
            version: rate([task for task in sent if (task.version_sent or "") == version]) for version in ("A", "B")
        },
        "by_opener": {name: rate(group) for name, group in sorted(by_opener.items())},
    }
