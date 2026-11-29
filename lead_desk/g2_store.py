"""Read and write only the six G2 tables.

The statements name prospects, tasks, drafts, and events. They do not name
the sixteen existing tables.
"""

from __future__ import annotations

from sqlalchemy import text

import json

from lead_desk.g2_engine import Desk, DeskEvent, Prospect, Task, as_date


def load_g2_desk(conn) -> Desk:
    desk = Desk()
    for row in conn.execute(
        text(
            """
            SELECT prospect_id, name, company, kind, status, known, together, trigger, study,
                   email, linkedin_url, connected_yiannis, connected_gurpreet, lock_date, batch,
                   business, sleep_until, closed_on, started_on, person_id, series_id, opp_id,
                   company_id
            FROM prospects
            ORDER BY prospect_id
            """
        )
    ).mappings():
        prospect = Prospect(
            name=row["name"],
            batch=row["batch"] or "",
            kind=row["kind"] or "cold",
            status=row["status"] or "",
            person_id=row["person_id"],
            series_id=row["series_id"],
            opp_id=row["opp_id"],
            company_id=row["company_id"],
            company=row["company"] or "",
            known=row["known"] or "",
            together=row["together"] or "",
            trigger=row["trigger"] or "",
            study=_finding(row["study"]),
            sample=_detail(row["study"], "sample"),
            markets=_detail(row["study"], "markets"),
            partner=_detail(row["study"], "partner"),
            cuts_missing=_detail(row["study"], "cuts_missing"),
            study_link=_detail(row["study"], "study_link"),
            email=row["email"] or "",
            linkedin_url=row["linkedin_url"] or "",
            connected_yiannis=bool(row["connected_yiannis"]),
            connected_gurpreet=bool(row["connected_gurpreet"]),
            lock_date=as_date(row["lock_date"]),
            business=row["business"] or "Weevr",
            prospect_id=row["prospect_id"],
            started_on=as_date(row["started_on"]),
            sleep_until=as_date(row["sleep_until"]),
            closed_on=as_date(row["closed_on"]),
        )
        prospect.stored = True
        desk.prospects.append(prospect)
    for row in conn.execute(
        text(
            """
            SELECT task_id, prospect_id, draft_id, step, owner, channel, due_on, status, draft,
                   version_sent, text_sent, time_sent, sent_by, reason_skipped, draft_due_on,
                   lint_fail_count, show_template
            FROM tasks
            ORDER BY task_id
            """
        )
    ).mappings():
        task = Task(
            prospect_id=row["prospect_id"],
            step=row["step"],
            owner=row["owner"],
            channel=row["channel"],
            due_on=as_date(row["due_on"]),
            status=row["status"],
            draft=row["draft"] or "",
            version_sent=row["version_sent"],
            text_sent=row["text_sent"] or "",
            time_sent=row["time_sent"],
            sent_by=row["sent_by"],
            reason_skipped=row["reason_skipped"] or "",
            task_id=row["task_id"],
            draft_due_on=as_date(row["draft_due_on"]),
            lint_fail_count=row["lint_fail_count"] or 0,
            show_template=bool(row["show_template"]),
        )
        task.stored = True
        desk.tasks.append(task)
    for row in conn.execute(
        text(
            """
            SELECT draft_id, prospect_id, task_id, step, version, channel, subject, body,
                   hook_type, fear, word_count, lint_pass, lint_failures, rules_version, superseded,
                   created_by, created_at
            FROM drafts
            ORDER BY draft_id
            """
        )
    ).mappings():
        failures = row["lint_failures"]
        if isinstance(failures, str) and failures:
            try:
                failures = json.loads(failures)
            except json.JSONDecodeError:
                failures = [failures]
        desk.drafts.append(
            {
                "draft_id": row["draft_id"],
                "prospect_id": row["prospect_id"],
                "task_id": row["task_id"],
                "step": row["step"],
                "version": row["version"],
                "channel": row["channel"],
                "subject": row["subject"],
                "body": row["body"] or "",
                "hook_type": row["hook_type"],
                "fear": row["fear"],
                "word_count": row["word_count"],
                "lint_pass": row["lint_pass"],
                "lint_failures": failures or [],
                "rules_version": row["rules_version"],
                "superseded": bool(row["superseded"]),
                "created_by": row["created_by"],
                "created_at": row["created_at"],
                "stored": True,
            }
        )
    for row in conn.execute(
        text(
            """
            SELECT event_id, prospect_id, task_id, kind, detail, actor, happened_at
            FROM events
            ORDER BY event_id
            """
        )
    ).mappings():
        event = DeskEvent(
            prospect_id=row["prospect_id"],
            kind=row["kind"],
            actor=row["actor"],
            happened_at=row["happened_at"],
            task_id=row["task_id"],
            detail=row["detail"] or "",
            event_id=row["event_id"],
        )
        event.stored = True
        desk.events.append(event)
        if event.kind == "accept":
            for task in desk.tasks:
                if task.prospect_id == event.prospect_id and task.step == "S0":
                    task.accepted = True
    used = [item.prospect_id or 0 for item in desk.prospects]
    used += [item.task_id or 0 for item in desk.tasks]
    used += [item.event_id or 0 for item in desk.events]
    used += [int(item.get("draft_id") or 0) for item in desk.drafts]
    desk._next_id = max(used or [0]) + 1
    return desk


def save_g2_desk(conn, desk: Desk) -> None:
    """Insert new rows and update prospects and tasks. Events are append-only."""
    id_map: dict[int, int] = {}
    for prospect in desk.prospects:
        if getattr(prospect, "stored", False):
            conn.execute(
                text(
                    """
                    UPDATE prospects SET
                        status = :status, kind = :kind, known = :known, together = :together,
                        trigger = :trigger, study = :study, email = :email, linkedin_url = :linkedin_url,
                        lock_date = :lock_date, sleep_until = :sleep_until, closed_on = :closed_on,
                        started_on = :started_on, batch = :batch, business = :business,
                        updated_at = now()
                    WHERE prospect_id = :prospect_id
                    """
                ),
                _prospect_params(prospect),
            )
            continue
        new_id = conn.execute(
            text(
                """
                INSERT INTO prospects (
                    name, company, kind, status, known, together, trigger, study, email, linkedin_url,
                    connected_yiannis, connected_gurpreet, lock_date, batch, business, sleep_until,
                    closed_on, started_on, person_id, series_id, opp_id, company_id, created_by
                ) VALUES (
                    :name, :company, :kind, :status, :known, :together, :trigger, :study, :email,
                    :linkedin_url, :connected_yiannis, :connected_gurpreet, :lock_date, :batch,
                    :business, :sleep_until, :closed_on, :started_on, :person_id, :series_id,
                    :opp_id, :company_id, :created_by
                )
                RETURNING prospect_id
                """
            ),
            _prospect_params(prospect),
        ).scalar_one()
        id_map[prospect.prospect_id] = new_id
        prospect.prospect_id = new_id
        prospect.stored = True
    task_map: dict[int, int] = {}
    for task in desk.tasks:
        if task.prospect_id in id_map:
            task.prospect_id = id_map[task.prospect_id]
        if getattr(task, "stored", False):
            conn.execute(
                text(
                    """
                    UPDATE tasks SET
                        status = :status, due_on = :due_on, draft = :draft, version_sent = :version_sent,
                        text_sent = :text_sent, time_sent = :time_sent, sent_by = :sent_by,
                        reason_skipped = :reason_skipped, draft_due_on = :draft_due_on,
                        lint_fail_count = :lint_fail_count, show_template = :show_template,
                        updated_at = now()
                    WHERE task_id = :task_id
                    """
                ),
                _task_params(task),
            )
            continue
        previous = task.task_id
        new_id = conn.execute(
            text(
                """
                INSERT INTO tasks (
                    prospect_id, step, owner, channel, due_on, status, draft, version_sent, text_sent,
                    time_sent, sent_by, reason_skipped, draft_due_on, lint_fail_count, show_template,
                    created_by
                ) VALUES (
                    :prospect_id, :step, :owner, :channel, :due_on, :status, :draft, :version_sent,
                    :text_sent, :time_sent, :sent_by, :reason_skipped, :draft_due_on,
                    :lint_fail_count, :show_template, :created_by
                )
                RETURNING task_id
                """
            ),
            _task_params(task),
        ).scalar_one()
        if previous is not None:
            task_map[previous] = new_id
        task.task_id = new_id
        task.stored = True
    for event in desk.events:
        if getattr(event, "stored", False):
            continue
        if event.prospect_id in id_map:
            event.prospect_id = id_map[event.prospect_id]
        if event.task_id in task_map:
            event.task_id = task_map[event.task_id]
        new_id = conn.execute(
            text(
                """
                INSERT INTO events (prospect_id, task_id, kind, detail, actor, happened_at)
                VALUES (:prospect_id, :task_id, :kind, :detail, :actor, :happened_at)
                RETURNING event_id
                """
            ),
            {
                "prospect_id": event.prospect_id,
                "task_id": event.task_id,
                "kind": event.kind,
                "detail": event.detail,
                "actor": event.actor,
                "happened_at": event.happened_at,
            },
        ).scalar_one()
        event.event_id = new_id
        event.stored = True
    for draft in desk.drafts:
        if draft.get("stored"):
            continue
        if draft.get("prospect_id") in id_map:
            draft["prospect_id"] = id_map[draft["prospect_id"]]
        if draft.get("task_id") in task_map:
            draft["task_id"] = task_map[draft["task_id"]]
        failures = draft.get("lint_failures") or []
        new_id = conn.execute(
            text(
                """
                INSERT INTO drafts (
                    prospect_id, task_id, step, version, channel, subject, body, hook_type, fear,
                    word_count, lint_pass, lint_failures, rules_version, superseded, created_by
                ) VALUES (
                    :prospect_id, :task_id, :step, :version, :channel, :subject, :body, :hook_type,
                    :fear, :word_count, :lint_pass, :lint_failures, :rules_version, :superseded,
                    :created_by
                )
                RETURNING draft_id
                """
            ),
            {
                "prospect_id": draft.get("prospect_id"),
                "task_id": draft.get("task_id"),
                "step": draft.get("step"),
                "version": draft.get("version"),
                "channel": draft.get("channel"),
                "subject": draft.get("subject"),
                "body": draft.get("body"),
                "hook_type": draft.get("hook_type"),
                "fear": draft.get("fear"),
                "word_count": draft.get("word_count"),
                "lint_pass": draft.get("lint_pass"),
                "lint_failures": json.dumps(failures),
                "rules_version": draft.get("rules_version") or "v6.1",
                "superseded": bool(draft.get("superseded")),
                "created_by": draft.get("created_by"),
            },
        ).scalar_one()
        draft["draft_id"] = new_id
        draft["stored"] = True


def _prospect_params(prospect: Prospect) -> dict:
    return {
        "prospect_id": prospect.prospect_id,
        "name": prospect.name,
        "company": prospect.company,
        "kind": prospect.kind or "cold",
        "status": prospect.status or "active",
        "known": prospect.known,
        "together": prospect.together,
        "trigger": prospect.trigger,
        "study": _pack_study(prospect),
        "email": prospect.email,
        "linkedin_url": prospect.linkedin_url,
        "connected_yiannis": prospect.connected_yiannis,
        "connected_gurpreet": prospect.connected_gurpreet,
        "lock_date": prospect.lock_date,
        "batch": prospect.batch,
        "business": prospect.business,
        "sleep_until": prospect.sleep_until,
        "closed_on": prospect.closed_on,
        "started_on": prospect.started_on,
        "person_id": prospect.person_id,
        "series_id": prospect.series_id,
        "opp_id": prospect.opp_id,
        "company_id": prospect.company_id,
        "created_by": "Lead Desk",
    }


def _pack_study(prospect: Prospect) -> str:
    extras = {
        key: getattr(prospect, key)
        for key in ("sample", "markets", "partner", "cuts_missing", "study_link")
        if getattr(prospect, key)
    }
    if not extras:
        return prospect.study or ""
    return json.dumps({"v": 1, "finding": prospect.study or "", **extras})


def _finding(stored: str | None) -> str:
    data = _unpack(stored)
    return data.get("finding") or ""


def _detail(stored: str | None, key: str) -> str:
    return _unpack(stored).get(key) or ""


def _unpack(stored: str | None) -> dict:
    text = stored or ""
    if text.startswith('{"v":'):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {"finding": text}
        if isinstance(data, dict) and data.get("v") == 1:
            return data
    return {"finding": text}


def _task_params(task: Task) -> dict:
    return {
        "task_id": task.task_id,
        "prospect_id": task.prospect_id,
        "step": task.step,
        "owner": task.owner,
        "channel": task.channel,
        "due_on": task.due_on,
        "status": task.status,
        "draft": task.draft,
        "version_sent": task.version_sent,
        "text_sent": task.text_sent,
        "time_sent": task.time_sent,
        "sent_by": task.sent_by,
        "reason_skipped": task.reason_skipped,
        "draft_due_on": task.draft_due_on,
        "lint_fail_count": task.lint_fail_count,
        "show_template": task.show_template,
        "created_by": task.owner,
    }
