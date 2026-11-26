-- The version the user picked to send. It does not replace variant_assigned.
-- Safe to run more than once.

ALTER TABLE outreach_variant ADD COLUMN IF NOT EXISTS variant_choice TEXT;
