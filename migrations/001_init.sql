-- Weevr Lead Desk. Radar-owned tables are replaced field-by-field on sync.
-- Human-owned tables are never written by sync/upsert.py.

-- ---------- Radar-owned ----------

CREATE TABLE companies (
    company_id BIGINT PRIMARY KEY,
    name TEXT NOT NULL,
    tier TEXT,
    segment TEXT,
    hq_country TEXT,
    census_date DATE,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE series (
    series_id BIGINT PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (company_id),
    name TEXT NOT NULL,
    practice TEXT,
    region TEXT,
    type TEXT,
    cycle_months INTEGER,
    last_p DATE,
    last_p_precision TEXT,
    next_p DATE,
    next_p_precision TEXT,
    confidence TEXT,
    status TEXT,
    landing_url TEXT,
    repeatable TEXT,
    tier TEXT,
    new_in_2026 TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX series_company_idx ON series (company_id);

CREATE TABLE studies (
    study_id BIGINT PRIMARY KEY,
    series_id BIGINT NOT NULL REFERENCES series (series_id),
    title TEXT,
    p_date DATE,
    date_precision TEXT,
    sample_size TEXT,
    sample_n INTEGER,
    sample_qualifier TEXT,
    sample_unit TEXT,
    sample_note TEXT,
    respondent_type TEXT,
    markets TEXT,
    fieldwork_dates TEXT,
    partner TEXT,
    key_finding TEXT,
    cuts_shown TEXT,
    cuts_missing TEXT,
    questionnaire TEXT,
    url TEXT,
    gated TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX studies_series_idx ON studies (series_id);

CREATE TABLE people (
    person_id BIGINT PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (company_id),
    series_id BIGINT REFERENCES series (series_id),
    name TEXT NOT NULL,
    title TEXT,
    role_in_study TEXT,
    budget_holder TEXT,
    contact_group TEXT,
    source_url TEXT,
    linkedin_url TEXT,
    last_checked DATE,
    status TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX people_series_idx ON people (series_id);
CREATE INDEX people_company_idx ON people (company_id);

-- Drafts and contact windows only. Pipeline status, owner, notes, and dates
-- live in the human-owned pipeline table, not here.
CREATE TABLE opportunities (
    opp_id BIGINT PRIMARY KEY,
    series_id BIGINT NOT NULL REFERENCES series (series_id),
    person_id BIGINT REFERENCES people (person_id),
    business TEXT NOT NULL,
    window_start DATE,
    window_end DATE,
    radar_status TEXT,
    email_subject TEXT,
    email_body TEXT,
    linkedin_note TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (series_id, business)
);

CREATE TABLE sync_runs (
    run_id BIGSERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    source TEXT,
    new_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    detail JSONB
);

-- ---------- Human-owned ----------

CREATE TABLE pipeline (
    series_id BIGINT NOT NULL REFERENCES series (series_id),
    business TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'New'
        CHECK (stage IN ('New', 'Contacted', 'Replied', 'Meeting', 'Won', 'Lost', 'Not now')),
    owner TEXT,
    notes TEXT,
    contacted_date DATE,
    replied_date DATE,
    meeting_date DATE,
    outcome TEXT,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (series_id, business)
);

CREATE TABLE contact_log (
    contact_id BIGSERIAL PRIMARY KEY,
    person_id BIGINT REFERENCES people (person_id),
    series_id BIGINT REFERENCES series (series_id),
    company_id BIGINT REFERENCES companies (company_id),
    name TEXT NOT NULL,
    company TEXT,
    contact_date DATE NOT NULL,
    business TEXT,
    source TEXT,
    note TEXT,
    logged_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX contact_log_person_idx ON contact_log (company_id, name);

CREATE TABLE drops (
    drop_id BIGSERIAL PRIMARY KEY,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('series', 'study')),
    entity_id BIGINT NOT NULL,
    reason TEXT NOT NULL
        CHECK (reason IN ('Not relevant', 'Wrong contact', 'Lapsed', 'Already a client', 'Other')),
    note TEXT,
    dropped_by TEXT NOT NULL,
    dropped_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    restored_by TEXT,
    restored_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX drops_one_active ON drops (entity_type, entity_id) WHERE active;

CREATE TABLE audit_log (
    audit_id BIGSERIAL PRIMARY KEY,
    actor_email TEXT NOT NULL,
    actor_name TEXT,
    entity_type TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    series_id BIGINT,
    study_id BIGINT,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX audit_series_idx ON audit_log (series_id, changed_at);
