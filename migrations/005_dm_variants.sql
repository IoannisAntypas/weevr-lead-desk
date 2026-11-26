-- Machine drafts on the opportunity, plus the human A/B record.
-- Safe to run more than once. Sync writes dm_a, dm_b, and draft_notes only.
-- outreach_variant is human-owned and is not in the upsert.

ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS dm_a TEXT;
ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS dm_b TEXT;
ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS draft_notes TEXT;
ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS draft_week DATE;

CREATE TABLE IF NOT EXISTS outreach_variant (
    company_id BIGINT NOT NULL REFERENCES companies (company_id),
    name_key TEXT NOT NULL,
    series_id BIGINT NOT NULL REFERENCES series (series_id),
    opp_id BIGINT REFERENCES opportunities (opp_id),
    variant_assigned TEXT CHECK (variant_assigned IN ('A', 'B')),
    variant_sent TEXT CHECK (variant_sent IS NULL OR variant_sent IN ('A', 'B', 'edited')),
    draft_text_sent TEXT,
    variant_choice TEXT CHECK (variant_choice IS NULL OR variant_choice IN ('A', 'B')),
    reply_outcome TEXT NOT NULL DEFAULT 'none'
        CHECK (reply_outcome IN ('none', 'reply', 'yes', 'not now', 'negative')),
    reply_at DATE,
    link_sent_at TIMESTAMPTZ,
    updated_by TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, name_key, series_id)
);

ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS opp_id BIGINT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS variant_assigned TEXT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS variant_sent TEXT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS draft_text_sent TEXT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS variant_choice TEXT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS reply_outcome TEXT NOT NULL DEFAULT 'none';
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS reply_at DATE;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS link_sent_at TIMESTAMPTZ;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS updated_by TEXT;
ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
