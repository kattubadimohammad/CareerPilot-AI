# CareerPilot AI — Cloud & Production Deployment Guide

## 1. Overview
CareerPilot AI is packaged for zero-dependency local execution, Docker containers, and Streamlit Community Cloud.

---

## 2. Streamlit Community Cloud Deployment

### Prerequisites
* A GitHub repository containing the CareerPilot AI source code.
* A free account on [share.streamlit.io](https://share.streamlit.io).

### Steps
1. Push your repository to GitHub.
2. Sign in to **Streamlit Community Cloud** and select your app settings.
3. In **App Settings** > **Secrets**, enter your Gemini API Key in valid TOML format:
   ```toml
   GEMINI_API_KEY = "your-key"
   ```
   > The app accepts common Gemini secret names, including `GEMINI_API_KEY`, `gemini_api_key`, `GOOGLE_API_KEY`, or `[gemini] api_key`.
4. Click **Save**.
5. In the app sidebar, click **Sync Secrets** or **Test API** to verify connectivity.

### Gemini model availability
The application uses model discovery through the Google GenAI SDK. Available models depend on the Google AI Studio project and account; verify the selected model in the app rather than assuming a model is available on every account.

### Storage limitation
Streamlit Community Cloud uses ephemeral container storage. Records in `data/careerpilot.db` may be lost when the container restarts or is rebuilt. A configured file path alone does not make storage durable. This release still uses SQLite; it does not yet implement a remote PostgreSQL or hosted SQLite adapter.

**Do not enable account authentication on Streamlit Community Cloud based on this backup utility alone.** A persistent, access-controlled database service and verified restore process are still required.

---

## 3. Docker deployment with persistent SQLite storage

For a single-host Docker deployment, mount a durable host directory at `/app/data`. Keep the host directory access-controlled and include it in the host's backup plan.

```bash
mkdir -p ./data ./backups
docker build -t careerpilot-ai .
docker run -d \
  -p 8501:8501 \
  -v "$(pwd)/data:/app/data" \
  -e CAREERPILOT_DB_PATH=/app/data/careerpilot.db \
  -e GEMINI_API_KEY="your-key" \
  --name careerpilot careerpilot-ai
```

The host volume must reside on durable storage. Do not place the database on an ephemeral container filesystem or an unsupported network filesystem. SQLite is intended here for a single application host, not multiple independent app replicas sharing one database file.

### Create a verified backup

Stop writes during backup if practical, then run:

```bash
CAREERPILOT_DB_PATH=./data/careerpilot.db \
  python scripts/backup_database.py ./backups/careerpilot-manual.db
```

The script uses SQLite's online backup API, runs `PRAGMA integrity_check`, refuses to overwrite an existing backup, and attempts to restrict backup permissions to the owner (0600).

### Restore procedure

1. Stop the application so no process is writing to the database.
2. Preserve a copy of the current database and its SQLite sidecar files, if present.
3. Verify the backup with `sqlite3 backup.db "PRAGMA integrity_check;"` (expected output: `ok`).
4. Copy the verified backup to the configured database path.
5. Start the app and verify login plus user-owned records before reopening access.

A backup is not proven recoverable until a restore has been tested in a separate environment. Store backups encrypted and separately from the application host; the script does not encrypt backups or upload them off-host.

---

## 4. Production Security & Reliability Checklist

* [x] XSS sanitization for dynamic HTML.
* [x] PDF/DOCX magic-byte validation and DOCX ZIP-bomb limits.
* [x] SQLite WAL mode, foreign keys, and busy timeout.
* [x] Owner-scoped record access and deletion.
* [x] Argon2id password hashing (SEC-01).
* [ ] Hosted database adapter and migration tests.
* [ ] Encrypted off-host backups and a tested restore drill.
* [ ] Email verification, account recovery, and IP-aware abuse controls.
* [ ] Production security assessment.

## 8. PostgreSQL foundation (SEC-06)

SEC-06 introduces an opt-in PostgreSQL connection configuration and a versioned
initial schema migration. It requires CAREERPILOT_DATABASE_URL and enforces TLS
by default (sslmode=require); weak SSL modes are rejected. The migration creates
the account, login-attempt, resume, job-match, interview-session, and career
roadmap tables, with explicit user ownership fields and indexes.

Apply migrations only against a dedicated PostgreSQL database after taking a
backup. The migration runner is available through
`src.postgres_storage.apply_postgres_migrations`. Install dependencies from
requirements.txt before using it.

**Important scope boundary:** the Streamlit app still uses the SQLite
Database class. SEC-06 does not yet switch application reads/writes to
PostgreSQL, copy existing SQLite records, or make PostgreSQL a production-ready
authentication store. Do not configure authentication or deploy this foundation
until the PostgreSQL repository adapter, data migration, integration tests,
backup/restore, and operational controls are complete.

## 5. Optional account authentication (SEC-01)

Authentication remains disabled by default. It can be enabled using `CAREERPILOT_AUTH_ENABLED=true` or `AUTH_ENABLED=true` in Streamlit secrets.

When enabled:
- New accounts receive a stable random account ID.
- Passwords are stored as Argon2id hashes.
- Five failed attempts per account identifier in a 15-minute window trigger a 15-minute lock.
- Existing anonymous records are not automatically assigned to new accounts.
- Email ownership is not verified and password recovery is not implemented.
- A new browser session requires another sign-in.

**Production gate:** Do not enable authentication on Streamlit Community Cloud until a hosted database adapter, durable storage, backup/restore, and security controls have been implemented and verified.


## 6. Authentication hardening (SEC-03)

The optional authentication service now applies progressive per-email lockouts:
- Five failed attempts in the initial 15-minute window trigger a 15-minute lock.
- Repeated failures after a lock expires increase the lock duration (30, 60 minutes, then capped at 60 minutes).
- A successful login clears the failure history.
- Passwords must contain 12–128 characters; oversized login input is rejected before password verification.

**Known limitations:** this is still per-email throttling, not IP-aware rate limiting. The Streamlit application does not currently have a configured trusted-proxy client-IP source, so forwarded-IP headers must not be trusted or used as a security control. Email verification and password recovery are not implemented; both require a verified email-delivery workflow and secure single-use token storage. Do not describe SEC-03 as complete production authentication or enable authentication on Streamlit Community Cloud.


## 7. Storage readiness gate (SEC-05)

Account authentication now fails closed unless all three conditions are met:
- Authentication is explicitly requested with `CAREERPILOT_AUTH_ENABLED=true` (or `AUTH_ENABLED=true` in Streamlit secrets).
- `CAREERPILOT_DB_PATH` points to an explicitly configured database location.
- `CAREERPILOT_STORAGE_DURABLE=true` is set only after the operator has verified that the database location is durable and that backup/restore has been tested.

For a single-host Docker deployment, the database path should point inside the durable host-mounted volume (for example, `/app/data/careerpilot.db`). Do not set the durability acknowledgement for Streamlit Community Cloud's local filesystem.

**Important:** this is a fail-closed configuration guard, not an automatic durability detector. It cannot prove that a path is mounted, persistent, encrypted, backed up, or recoverable. A remote PostgreSQL/hosted database adapter, automated encrypted off-host backups, and a verified restore drill remain separate work and are not delivered by SEC-05.

## 9. PostgreSQL repository adapter (SEC-07)

SEC-07 adds `src.postgres_database.PostgresDatabase`, an opt-in repository
implementation matching the current persistence API for account, login-attempt,
resume, job-match, interview-session, roadmap, and dashboard operations. It
uses parameterized SQL, user-scoped record queries, parent-resume ownership
checks, JSONB payloads, and transactional resume deletion.

The adapter is not selected by `app.py`. The application continues to use
SQLite until the SQLite-to-PostgreSQL migration plan, real PostgreSQL integration
tests, account error handling, and controlled backend selection are completed.
The current tests use a fake DB-API connection; they do not prove connectivity
or behavior against a live PostgreSQL service. Do not enable authentication or
deploy based on SEC-07 alone.

## 10. SQLite-to-PostgreSQL migration utility (SEC-08)

A one-time migration utility is available at
`scripts/migrate_sqlite_to_postgres.py`. It copies accounts, login-attempt
records, resumes, job matches, interview sessions, and career roadmaps while
preserving record IDs, ownership values (including the quarantined
`ownerless` value), timestamps, and JSON payloads.

### Preconditions and safety behavior

- Stop application writes and take a separate, verified SQLite backup first.
- Configure `CAREERPILOT_DATABASE_URL` for a dedicated PostgreSQL database.
- Apply the PostgreSQL schema migrations before running the copy.
- The source SQLite file is opened read-only and checked with
  `PRAGMA integrity_check` and `PRAGMA foreign_key_check`.
- The destination must have all six data tables empty. Existing destination
  data is never merged or overwritten.
- All copied rows and the completion marker are written in one PostgreSQL
  transaction. A failure rolls back the destination transaction.
- JSON text is parsed strictly before insertion into JSONB. Malformed JSON or
  records without an owner abort the migration.
- Explicit record IDs are preserved and PostgreSQL identity sequences are
  advanced after copying.
- The utility verifies source and destination row counts and records a
  one-time completion marker. It refuses to run again after successful
  completion.

Example (run from the repository root):

```bash
CAREERPILOT_DATABASE_URL="postgresql://..." \
  python scripts/migrate_sqlite_to_postgres.py --sqlite ./data/careerpilot.db
```

Do not put a real database URL in shell history or commit it to source control;
use a protected environment variable or secret manager. The utility does not
delete, modify, or automatically switch away from the SQLite source.

**Scope boundary:** this phase provides the migration utility and unit tests
for source validation, JSON handling, and fail-closed destination checks. CI
does not connect to a real PostgreSQL service, so a staging migration and
post-migration application smoke test remain mandatory before any backend
switch. The Streamlit app continues to use SQLite; no live data has been
migrated and no deployment is included.


## 11. Explicit PostgreSQL application backend (SEC-09)

SEC-09 adds an explicit backend selector. SQLite remains the default. To select
PostgreSQL, configure `CAREERPILOT_STORAGE_BACKEND=postgresql` and provide
`CAREERPILOT_DATABASE_URL` through a protected environment variable or
Streamlit secret. The application uses the PostgreSQL repository adapter only
when that backend is explicitly selected; invalid configuration stops startup
rather than silently falling back to SQLite.

Before selecting PostgreSQL, provision a dedicated database and apply the
versioned schema migrations with the documented migration runner. Then run the
SQLite-to-PostgreSQL migration utility against a verified backup and an empty
destination. Do not run the data migration while the application is accepting
writes. Verify row counts and perform a staging smoke test before directing
users to the PostgreSQL-backed app.

Authentication remains disabled unless explicitly requested and the operator
sets `CAREERPILOT_STORAGE_DURABLE=true` after independently verifying database
durability and a tested recovery process. This acknowledgement is a guard, not
an automatic durability test. Do not enable authentication merely because the
backend selector is PostgreSQL.

SEC-09 does not connect to a live PostgreSQL service in CI, perform a live
migration, enable authentication, or deploy the application. The current
PostgreSQL adapter tests use fake connections; live PostgreSQL integration and
staging validation remain required.

## 12. PostgreSQL integration validation (SEC-10)

SEC-10 adds a real PostgreSQL 16 service to the GitHub Actions test matrix and
adds `tests/test_postgres_integration.py`. When
`CAREERPILOT_TEST_DATABASE_URL` is configured, these tests apply the versioned
schema and exercise repository round trips, JSONB payloads, dashboard
aggregations, user isolation, parent-resume ownership, login lockout storage,
and transactional resume/child-record deletion. The migration runner is also
checked for idempotency.

The integration tests use a dedicated disposable database and truncate only
the CareerPilot data tables before each test. Never point this variable at a
production or user-data database. The CI workflow provisions an isolated
PostgreSQL 16 service for each Python matrix job.

**Scope boundary:** this validates the PostgreSQL schema and repository adapter
against a real PostgreSQL engine in CI. It does not validate a production
provider, TLS/network configuration, concurrent abuse-rate limiting, an actual
SQLite-to-PostgreSQL data migration, backup/restore, or the live Streamlit
application against a hosted database. Those remain staging gates. SQLite
remains the default backend, and no deployment or authentication enablement
is included.

## 13. Real SQLite-to-PostgreSQL migration integration (SEC-11)

SEC-11 extends the disposable PostgreSQL 16 CI service to exercise the actual
SQLite-to-PostgreSQL copy utility, not only its validation helpers. The test
creates a temporary SQLite database using the application's current schema,
adds a synthetic account and related resume, job match, interview session, and
career roadmap, then migrates that fixture into the isolated PostgreSQL test
database. It verifies preserved IDs, account credentials hash, ownership,
JSONB payloads, dashboard aggregates, source integrity, row counts, and the
one-time completion marker (including refusal to repeat the migration).

This is automated migration-path coverage using synthetic test records. It is
not a staging migration of user data, does not validate a hosted database
provider or its network/TLS settings, and does not exercise backup/restore or
the deployed Streamlit app. Production or staging data must not be used in CI.
SQLite remains the default backend; no data has been migrated and no deployment
or authentication enablement is included.


## 14. PostgreSQL concurrent login-attempt serialization (SEC-12)

SEC-12 serializes PostgreSQL login-failure updates by normalized email using a
transaction-scoped advisory lock before reading or inserting the attempt row.
This closes the missing-row race that a `SELECT ... FOR UPDATE` alone cannot
prevent: simultaneous first failures for the same email now update one
consistent counter rather than overwriting each other. PostgreSQL releases the
lock automatically when the transaction ends. Hash collisions may serialize
unrelated email addresses, which affects throughput but not correctness.

A real PostgreSQL integration test starts 12 concurrent failure updates for a
previously unseen email and verifies that all 12 are retained and the lockout
escalation reaches its one-hour cap. This is a correctness test for concurrent
counter updates, not comprehensive abuse protection. IP-based rate limiting,
distributed request throttling, proxy-aware client identity, and broader
authentication security review remain separate work. SQLite remains the
default backend; this change does not enable authentication or deploy the app.
