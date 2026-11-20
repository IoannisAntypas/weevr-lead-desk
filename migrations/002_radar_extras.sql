-- Radar tables that sit beside the sales tables, plus the auto-archive reason.

CREATE TABLE sources (
    source_id BIGINT PRIMARY KEY,
    company_id BIGINT NOT NULL REFERENCES companies (company_id),
    url TEXT NOT NULL,
    type TEXT,
    practice TEXT,
    region TEXT,
    works TEXT,
    last_read DATE,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, url)
);

CREATE TABLE log (
    log_id BIGINT PRIMARY KEY,
    date TEXT,
    company TEXT,
    url TEXT,
    message TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE meta (
    "key" TEXT PRIMARY KEY,
    value TEXT,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE drops DROP CONSTRAINT IF EXISTS drops_reason_check;

ALTER TABLE drops ADD CONSTRAINT drops_reason_check CHECK (
    reason IN (
        'Not relevant',
        'Wrong contact',
        'Lapsed',
        'Already a client',
        'Other',
        'Lapsed (auto)'
    )
);
