-- Human-owned outreach state, one row per person (firm + name).
-- Sync never writes this table. Safe to run more than once.

CREATE TABLE IF NOT EXISTS outreach (
    company_id BIGINT NOT NULL REFERENCES companies (company_id),
    name_key TEXT NOT NULL,
    person_name TEXT NOT NULL,
    chosen_contact_id BIGINT REFERENCES people (person_id),
    fallback_contact_id BIGINT REFERENCES people (person_id),
    contact_stage INTEGER NOT NULL DEFAULT 0 CHECK (contact_stage BETWEEN 0 AND 5),
    li_sent_at TIMESTAMPTZ,
    last_touch_at TIMESTAMPTZ,
    next_action TEXT,
    next_action_at DATE,
    snooze_until DATE,
    linkedin_draft_edit TEXT,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, name_key)
);

ALTER TABLE outreach ADD COLUMN IF NOT EXISTS person_name TEXT;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS chosen_contact_id BIGINT REFERENCES people (person_id);
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS fallback_contact_id BIGINT REFERENCES people (person_id);
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS contact_stage INTEGER NOT NULL DEFAULT 0;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS li_sent_at TIMESTAMPTZ;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS last_touch_at TIMESTAMPTZ;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS next_action TEXT;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS next_action_at DATE;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS snooze_until DATE;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS linkedin_draft_edit TEXT;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS updated_by TEXT;
ALTER TABLE outreach ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE INDEX IF NOT EXISTS outreach_stage_idx ON outreach (contact_stage);
