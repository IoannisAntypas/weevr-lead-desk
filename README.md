# Weevr Lead Desk

Private sales desk for leads found by Study Radar. Two people share one Postgres database: Yiannis Antypas and a sales partner. The app is a Streamlit screen. The database is Neon, so a reboot of Streamlit Cloud does not wipe the work.

People records are work details only: name, title, firm, and a public profile link. The sample file in this repo is synthetic.

## What you can do

- **Today.** Contact now, coming up, overdue, new this run, and series that still need a working-level contact. The action list is sorted by the next publication date.
- **Leads.** Filter by firm, tier, practice, region, status, and business (Weevr or Arachne), then open a series. The detail shows the latest edition, sample, finding, missing cuts, people in groups A–D and Context, and the imported email draft.
- **Pipeline.** New, Contacted, Replied, Meeting, Won, Lost, Not now. Owner, notes, and dates save immediately.
- **People.** One row per person across every series, with a 60-day contact lock taken from the contact log.
- **Archive.** Drop a lead (a series) or an edition (a study). Nothing is deleted. Restore puts it back with the same stage, owner, notes, and dates.
- **Exports and runs.** CSV or Excel of the filtered leads, or of the whole desk, plus every sync run.

A change history on each lead records who changed which field, the old value, the new value, and when.

## Local development

You need Python 3.12 and Postgres 14 or newer. Neon itself is Postgres 18. The SQL in this repo stays on features both versions share.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Example local databases. Use any role that can create tables.
createdb weevr_lead_desk
createdb weevr_lead_desk_test
```

Copy the secrets example and fill it in. The file is gitignored.

```bash
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
python scripts/hash_password.py   # paste each hash into password_hash
```

Point both URLs at the local database while you are developing:

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@127.0.0.1:5432/weevr_lead_desk"
DATABASE_URL_UNPOOLED = "postgresql://USER:PASSWORD@127.0.0.1:5432/weevr_lead_desk"
session_timeout_minutes = 120
```

`DATABASE_URL` is the pooled connection. The Streamlit app uses it. `DATABASE_URL_UNPOOLED` is the direct connection. Migrations use it. On a laptop, both can be the same string.

Create the tables and load the synthetic sample (two sync runs, so Today shows a mix of new and already-seen series):

```bash
python scripts/migrate.py
python scripts/seed_sample.py
streamlit run streamlit_app.py --server.port 8765
```

That local command listens on port 8765. Sample dates are anchored to 20 November 2026, which is why the Today buckets line up when you run it around that day. Later, the same dates simply move between Contact now, Coming up, and Overdue.

The desk reads users only from secrets. The real accounts are `yiannis@weevr.io` (Yiannis, admin) and `gurpreet@weevr.io` (Gurpreet, member). Paste bcrypt hashes into `.streamlit/secrets.toml`. Nothing in git contains a hash or a password.

For a laptop database, start from `.streamlit/secrets.local.example.toml`, which uses `yiannis@weevr.example` and `gurpreet@weevr.example`. Generate the hashes locally and do not reuse that password on Neon.

Tests need the second database:

```bash
TEST_DATABASE_URL=postgresql://USER:PASSWORD@127.0.0.1:5432/weevr_lead_desk_test pytest
```

The default test URL is `postgresql://lead_desk:lead_desk@127.0.0.1:5432/weevr_lead_desk_test`.

## Secrets

Streamlit Cloud: open the app, then Settings → Secrets, and paste the same TOML. You can also export the two URLs in the environment; environment variables win over the file.

```toml
DATABASE_URL = "postgresql://USER:PASSWORD@ep-EXAMPLE-pooler.eu-west-2.aws.neon.tech/neondb?sslmode=require"
DATABASE_URL_UNPOOLED = "postgresql://USER:PASSWORD@ep-EXAMPLE.eu-west-2.aws.neon.tech/neondb?sslmode=require"
session_timeout_minutes = 120

[[users]]
email = "yiannis@weevr.io"
name = "Yiannis"
password_hash = "PASTE_BCRYPT_HASH"
role = "admin"

[[users]]
email = "gurpreet@weevr.io"
name = "Gurpreet"
password_hash = "PASTE_BCRYPT_HASH"
role = "member"
```

`python scripts/hash_password.py` prompts twice and prints a bcrypt hash. It does not print the password. Idle sessions end after `session_timeout_minutes` (120 by default). Any click or edit resets the clock.

There are two locks, and both stay:

1. Streamlit Community Cloud viewer allowlist. The owner turns on **private app** access and invites viewers. There is no code for that.
2. This login. Email and bcrypt hash from the `[[users]]` table.

## Neon

1. Create a project on the Neon free tier (Postgres 18, AWS eu-west-2 is the one this desk uses).
2. Create a database, or use `neondb`.
3. Copy the **pooled** connection string into `DATABASE_URL` and the **direct** string into `DATABASE_URL_UNPOOLED`. Both need `sslmode=require`.
4. From your laptop, with those variables exported:

```bash
python scripts/migrate.py
python scripts/migrate.py --transport neon-http
```

The runner applies every file in `migrations/` once and records it in `schema_migrations`. It takes an advisory lock, so two copies starting together do not collide. `--transport neon-http` sends that same SQL as one HTTPS batch, for a machine that cannot finish a Postgres handshake. The app also applies pending migrations on startup with psycopg on the unpooled URL, and retries while the compute is waking up.

Neon scale-to-zero: the app shows **Waking the database…**, retries with backoff, and uses SQLAlchemy `pool_pre_ping` so a slept connection is not reused. The sync commands print the same waking line on retry.

## Streamlit Community Cloud

1. Push this repo to a **private** GitHub repository.
2. In [share.streamlit.io](https://share.streamlit.io), create an app from that repo. Main file: `streamlit_app.py`.
3. Paste the secrets TOML before the first boot.
4. Under app settings, set sharing to **private** and invite the two viewers by the Google or GitHub accounts they will use. Viewers who are not on the list never see the app. Viewers who are on the list still have to sign in with the email and password above.

Cloud rebuilds the container on reboot. Do not store the desk in local files. Postgres is the only store.

## Sync contract

Study Radar has no HTTP API. A run is a SQLite file, `radar.db`, opened read-only. Human edits go back as JSON or CSV before the next run.

### Who owns which table

| Owner | Tables | What sync does |
| --- | --- | --- |
| Study Radar | `companies`, `series`, `studies`, `people`, `opportunities` (drafts and windows only) | Insert new ids. Update radar columns when the values differ. |
| The desk | `pipeline`, `contact_log`, `drops`, `audit_log` | Never read, never written by sync. |
| The desk | `sync_runs` | One row per upsert: when, source path, and counts of new, updated, and unchanged rows. |

Primary keys are the Study Radar ids (`company_id`, `series_id`, `study_id`, `person_id`, `opp_id`).

`opportunities.radar_status` is the radar window status (`scheduled`, `coming up`, `contact now`, `missed`). If an older SQLite file stores a pipeline word such as `Contacted` in `status`, that value is left alone. `owner`, `contacted_date`, `outcome`, and `notes` on the SQLite `opportunities` table are ignored. So is the SQLite `contact_log`. Those live in the human tables here.

Rows that disappear from `radar.db` are not deleted. A dropped lead stays in `drops` until someone restores it. Sync does not touch that table, so a later run cannot bring it back.

**New in 2026** on Today is the Study Radar column `new_in_2026`. **New this run** on a lead means `first_seen_run_id` equals the latest finished `sync_runs.run_id`.

Series more than six months past `next_p` are filed in the Archive as Lapsed (auto) by Study Radar (auto). Restoring one leaves a drop row, so the next sync and the next page load do not file it again.

Urgency uses `series.next_p`: 0–60 days is Contact now, 61–120 is Coming up, a past date inside six months is Overdue, and older than that is Overdue (likely lapsed). The desk does not auto-archive those. Someone drops them, with a reason, if they should leave the list. Opportunity windows are shown on the lead; they do not sort Today.

The 60-day lock uses the latest `contact_log.contact_date` for that person (same name and `company_id`). The person is locked through the 60th day, and clear the day after.

### Commands

```bash
# Wire protocol. Default. Fine on a normal network.
python -m sync.upsert path/to/radar.db

# Laptop whose network accepts TCP to port 5432 but never finishes the Postgres handshake.
# Uses DATABASE_URL_UNPOOLED when it is set. One HTTPS POST, one transaction.
python -m sync.upsert path/to/radar.db --transport neon-http

python -m sync.readback -o readback.json
python -m sync.readback --format csv -o readback/
python -m sync.readback --transport neon-http -o readback.json
```

`--database-url` overrides the environment for either command.

### Neon HTTPS transport

`POST https://<direct-host>/sql`

Header: `Neon-Connection-String: <direct connection string>`

Body for one statement: `{"query": "SELECT ...", "params": []}`

Body for a transaction: `{"queries": [{"query": "...", "params": [...]}, ...]}`

The Neon proxy runs a `queries` array as a single transaction. Upsert sends the whole plan that way: stage the incoming rows, insert missing ids, update radar columns only where `IS DISTINCT FROM` says they changed, then write the `sync_runs` counts. Readback sends its three SELECTs as one read-only batch (`Neon-Batch-Read-Only: true`).

A pooled host (`-pooler` in the name) is rewritten to the direct host, because the HTTPS route is on the compute host. Pass `DATABASE_URL_UNPOOLED` when you can. Placeholders are `$1`, `$2`, with an explicit cast (`$1::date`). The same SQL runs through psycopg.

Running the same file twice is safe. The second run reports new 0, updated 0, and unchanged equal to the row count.

### Readback shape

```json
{
  "generated_at": "2026-11-20T00:00:00+00:00",
  "contact_log": [
    {"contact_id": 1, "person_id": 7, "series_id": 5, "company_id": 2, "name": "Owen Clarke", "company": "Harbor & Pine", "contact_date": "2026-11-10", "business": "Weevr", "source": "Lead Desk", "note": "", "logged_by": "Riley Chen", "created_at": "..."}
  ],
  "pipeline": [
    {"series_id": 1, "business": "Weevr", "stage": "Meeting", "owner": "Yiannis Antypas", "notes": "...", "contacted_date": "2026-11-12", "replied_date": null, "meeting_date": "2026-11-24", "outcome": null, "updated_by": "Yiannis Antypas", "updated_at": "..."}
  ],
  "drops": [
    {"drop_id": 1, "entity_type": "series", "entity_id": 15, "reason": "Not relevant", "note": "...", "dropped_by": "Riley Chen", "dropped_at": "...", "active": true, "restored_by": null, "restored_at": null}
  ]
}
```

`entity_type` is `series` or `study`. `entity_id` is the radar id. `active: false` means someone restored it. Study Radar should keep treating inactive drops as live.

CSV output is a directory with `contact_log.csv`, `pipeline.csv`, and `drops.csv`.

## Tests

```bash
pytest
```

Covered:

- Upsert updates radar fields and leaves pipeline, contact log, and archive rows alone. A second identical run is all unchanged. SQLite sales columns and `contact_log` are not imported.
- A drop is still active after another sync.
- Drop then restore returns the same stage and notes, and writes an audit row.
- The 60-day lock: locked on day 60, clear on day 61, latest contact wins.
- bcrypt check, including a wrong password and a bad hash.
- The same upsert plan through psycopg and through `--transport neon-http`, with the HTTP layer mocked and applied to local Postgres as one batch.

## Layout notes

The approved mockup is a canvas. Streamlit does not have its per-row buttons or property grid, so navigation is a segmented control, the lead list is a selectable dataframe, and the detail sits above the list in two columns. Today’s “new this run” count is the sync flag; “New in 2026” is still on the lead, because Study Radar fills that column separately. Exports list Postgres sync runs, not the old `study-radar_*.xlsx` files from the research machine.
