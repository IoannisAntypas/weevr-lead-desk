-- UNAPPLIED
-- G2 tables only. The migration runner does not apply a file marked UNAPPLIED.
-- Foreign keys below are the ones in g2-map-2026-11-29. They point at existing
-- primary keys and at the new tables. This file does not change those existing
-- tables. Apply it only on Neon branch v2-dev (br-polished-thunder-zae5b7dq)
-- after review. person_id stays nullable: a test prospect has no person_id.

CREATE TABLE prospects (
    prospect_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id BIGINT REFERENCES people (person_id),
    series_id BIGINT REFERENCES series (series_id),
    opp_id BIGINT REFERENCES opportunities (opp_id),
    company_id BIGINT REFERENCES companies (company_id),
    name TEXT NOT NULL,
    company TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('cold', 'warm')),
    status TEXT NOT NULL CHECK (status IN (
        'active', 'replied', 'meeting', 'not now', 'closed', 'dropped', 'do not send'
    )),
    known TEXT,
    together TEXT,
    trigger TEXT,
    study TEXT,
    email TEXT,
    linkedin_url TEXT,
    connected_yiannis BOOLEAN NOT NULL DEFAULT FALSE,
    connected_gurpreet BOOLEAN NOT NULL DEFAULT FALSE,
    lock_date DATE,
    batch TEXT,
    business TEXT,
    sleep_until DATE,
    closed_on DATE,
    started_on DATE,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX prospects_person_id_unique ON prospects (person_id) WHERE person_id IS NOT NULL;

CREATE TABLE tasks (
    task_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prospect_id BIGINT NOT NULL REFERENCES prospects (prospect_id),
    draft_id BIGINT,
    step TEXT NOT NULL,
    owner TEXT NOT NULL,
    channel TEXT NOT NULL,
    due_on DATE,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'due', 'done', 'skipped', 'cancelled')),
    draft TEXT,
    version_sent TEXT,
    text_sent TEXT,
    time_sent TIMESTAMPTZ,
    sent_by TEXT,
    reason_skipped TEXT,
    draft_due_on DATE,
    lint_fail_count INTEGER NOT NULL DEFAULT 0,
    show_template BOOLEAN NOT NULL DEFAULT FALSE,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE drafts (
    draft_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prospect_id BIGINT NOT NULL REFERENCES prospects (prospect_id),
    task_id BIGINT,
    step TEXT,
    version TEXT,
    channel TEXT,
    subject TEXT,
    body TEXT,
    hook_type TEXT,
    fear TEXT,
    word_count INTEGER,
    lint_pass BOOLEAN,
    lint_failures TEXT,
    rules_version TEXT,
    superseded BOOLEAN NOT NULL DEFAULT FALSE,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE tasks ADD CONSTRAINT tasks_draft_id_fkey FOREIGN KEY (draft_id) REFERENCES drafts (draft_id);

ALTER TABLE drafts ADD CONSTRAINT drafts_task_id_fkey FOREIGN KEY (task_id) REFERENCES tasks (task_id);

CREATE TABLE events (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prospect_id BIGINT NOT NULL REFERENCES prospects (prospect_id),
    task_id BIGINT REFERENCES tasks (task_id),
    kind TEXT NOT NULL,
    detail TEXT,
    actor TEXT NOT NULL,
    happened_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE contact_history (
    contact_history_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id BIGINT REFERENCES people (person_id),
    prospect_id BIGINT REFERENCES prospects (prospect_id),
    company_id BIGINT REFERENCES companies (company_id),
    linkedin_url TEXT,
    person_name TEXT,
    company TEXT,
    founder TEXT,
    channel TEXT,
    body TEXT,
    sent_on DATE,
    source TEXT,
    match_status TEXT NOT NULL CHECK (match_status IN ('url', 'needs_confirm', 'confirmed')),
    outcome TEXT,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE connections (
    connection_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_id BIGINT REFERENCES people (person_id),
    prospect_id BIGINT REFERENCES prospects (prospect_id),
    company_id BIGINT REFERENCES companies (company_id),
    founder TEXT NOT NULL,
    linkedin_url TEXT,
    person_name TEXT,
    company TEXT,
    position TEXT,
    email TEXT,
    connected_on DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
