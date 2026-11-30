-- Drafts written outside the app. Additive only. The v2 app applies this on its own database.

CREATE TABLE IF NOT EXISTS prepared_drafts (
    prepared_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_key TEXT NOT NULL,
    series_id BIGINT,
    step TEXT NOT NULL,
    version TEXT NOT NULL,
    subject TEXT,
    body TEXT NOT NULL,
    rules_version TEXT,
    written_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE UNIQUE INDEX IF NOT EXISTS prepared_drafts_one_active
    ON prepared_drafts (person_key, step, version) WHERE active;
