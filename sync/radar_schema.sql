CREATE TABLE companies (
  company_id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  tier TEXT,
  segment TEXT,
  hq_country TEXT,
  census_date TEXT
);

CREATE TABLE sources (
  source_id INTEGER PRIMARY KEY,
  company_id INTEGER NOT NULL REFERENCES companies(company_id),
  url TEXT NOT NULL,
  type TEXT,
  practice TEXT,
  region TEXT,
  works TEXT,
  last_read TEXT,
  UNIQUE(company_id, url)
);

CREATE TABLE series (
  series_id INTEGER PRIMARY KEY,
  company_id INTEGER NOT NULL REFERENCES companies(company_id),
  name TEXT NOT NULL,
  practice TEXT,
  region TEXT,
  type TEXT,
  cycle_months INTEGER,
  last_p TEXT,
  next_p TEXT,
  confidence TEXT,
  status TEXT NOT NULL,
  landing_url TEXT
, last_p_precision TEXT, next_p_precision TEXT, repeatable TEXT, tier TEXT, new_in_2026 TEXT);

CREATE TABLE studies (
  study_id INTEGER PRIMARY KEY,
  series_id INTEGER NOT NULL REFERENCES series(series_id),
  title TEXT,
  p_date TEXT,
  sample_size TEXT,
  respondent_type TEXT,
  markets TEXT,
  fieldwork_dates TEXT,
  partner TEXT,
  key_finding TEXT,
  url TEXT,
  gated TEXT
, cuts_shown TEXT, cuts_missing TEXT, questionnaire TEXT, date_precision TEXT, sample_n INTEGER, sample_qualifier TEXT, sample_unit TEXT, sample_note TEXT);

CREATE TABLE people (
  person_id INTEGER PRIMARY KEY,
  company_id INTEGER NOT NULL REFERENCES companies(company_id),
  series_id INTEGER REFERENCES series(series_id),
  name TEXT,
  title TEXT,
  role_in_study TEXT,
  budget_holder TEXT,
  source_url TEXT,
  linkedin_url TEXT,
  last_checked TEXT,
  status TEXT
, contact_group TEXT);

CREATE TABLE opportunities (
  opp_id INTEGER PRIMARY KEY,
  series_id INTEGER NOT NULL REFERENCES series(series_id),
  business TEXT,
  window_start TEXT,
  window_end TEXT,
  person_id INTEGER REFERENCES people(person_id),
  status TEXT,
  owner TEXT,
  contacted_date TEXT,
  outcome TEXT,
  notes TEXT,
  email_subject TEXT,
  email_body TEXT,
  linkedin_note TEXT
);

CREATE TABLE person_location (
  person_id INTEGER PRIMARY KEY REFERENCES people(person_id),
  location_bucket TEXT NOT NULL CHECK (location_bucket IN ('US','UK','EU','Other','Unclear')),
  country TEXT,
  location_text TEXT,
  source_url TEXT,
  evidence TEXT,
  checked_at TEXT NOT NULL
);

CREATE TABLE contact_log (
  contact_id INTEGER PRIMARY KEY,
  name TEXT,
  company TEXT,
  date TEXT,
  business TEXT,
  source TEXT
);

CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE log (
  log_id INTEGER PRIMARY KEY,
  date TEXT,
  company TEXT,
  url TEXT,
  message TEXT
);
