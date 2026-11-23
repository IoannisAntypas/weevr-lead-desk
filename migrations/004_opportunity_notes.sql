-- Human notes on an opportunity. Sync lists only radar columns, so an
-- upsert never writes this one. Safe to run more than once.

ALTER TABLE opportunities ADD COLUMN IF NOT EXISTS notes TEXT;
