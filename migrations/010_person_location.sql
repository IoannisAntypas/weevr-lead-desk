-- Person location from Study Radar. Additive only. The v2 app applies this on its own database.
-- Sync upserts these rows. This file does not change existing tables or human-owned fields.

CREATE TABLE IF NOT EXISTS person_location (
    person_id BIGINT PRIMARY KEY REFERENCES people (person_id),
    location_bucket TEXT NOT NULL CHECK (location_bucket IN ('US', 'UK', 'EU', 'Other', 'Unclear')),
    country TEXT,
    location_text TEXT,
    source_url TEXT,
    evidence TEXT,
    checked_at TIMESTAMPTZ NOT NULL,
    first_seen_run_id BIGINT,
    last_seen_run_id BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS person_location_bucket_idx ON person_location (location_bucket);
