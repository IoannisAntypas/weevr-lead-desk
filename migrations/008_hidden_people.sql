-- Hidden people. Additive only. The v2 app applies this on its own database.
-- Unhide sets active to false. This file does not change radar rows or G2 rows.

CREATE TABLE IF NOT EXISTS hidden_people (
    hidden_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    person_key TEXT NOT NULL,
    person_id BIGINT,
    name TEXT NOT NULL,
    company TEXT,
    hidden_by TEXT,
    hidden_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE UNIQUE INDEX IF NOT EXISTS hidden_people_one_active
    ON hidden_people (person_key) WHERE active;
