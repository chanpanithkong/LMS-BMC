# Loan Management System (LMS)

Implementation of **LMS SRS**. Built from the SRS with the `srs-app-builder` skill; see
`docs/TRACEABILITY.md` for the requirement → code → test map and `docs/BUILD_PLAN.md` for delivery phases.

## Architecture
- **Frontend (`frontend/`)**: Next.js App Router, TypeScript, Tailwind CSS, Lucide icons, Recharts, EN/KM bilingual dictionary.
- **Backend (`backend/`)**: FastAPI, async SQLAlchemy 2.0, Pydantic v2, Alembic, Argon2id, JWT access + refresh tokens, role × module RBAC, PDF (fpdf2) & Excel (openpyxl) exports.
- **Database**: PostgreSQL 16 in Docker/production; SQLite for zero-config local development and tests.
- **Storage & edge**: MinIO (S3-compatible) object storage with local-disk fallback, Nginx reverse proxy with rate limits.

## Quick start (Docker Compose)
```bash
cp .env.example .env
docker compose up --build
# open http://localhost:8080
```

## Local development
### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest            # foundation + SRS acceptance tests
```

### Frontend
```bash
cd frontend
pnpm install      # or: npm install
pnpm dev          # http://localhost:3000 (proxies /api/v1 to the backend on :8000)
```

## Default seed accounts
- Super Admin: `admin` / `Admin@2026!`
- System Administrator: `sysadmin` / `Sysadmin@2026!`
- Business Owner: `owner` / `Owner@2026!`
- Branch Manager (PP1): `brmgr` / `Brmgr@2026!`
- Loan Officer (PP1): `loanoff` / `Loanoff@2026!`
- Loan Officer (SRP): `loanoff2` / `Loanoff@2026!`
- Credit Analyst: `cranalyst` / `Cranalyst@2026!`
- Credit Approver: `credappr` / `Credappr@2026!`
- Cashier: `cashier` / `Cashier@2026!`
- Accountant: `acct` / `Acct@2026!`
- Collections Officer: `colloff` / `Colloff@2026!`
- Collateral Officer: `cltoff` / `Cltoff@2026!`
- Auditor: `auditor` / `Auditor@2026!`
- Read-only: `readonly` / `Readonly@2026!`

Seed data: branches PP1, SRP, BTB, KCM; USD/KHR rates; KH-DEFAULT holiday calendar (2026–2027 confirmed);
7 sample borrowers (C-00001 … C-00007); products PL, BL, MKT, AGR (PL has v2 waiting for approval).

## Delivered so far
Phases 1–8 of the SRS: see `docs/BUILD_PLAN.md`. Pages: Dashboard, Borrowers, Documents, Loan Applications, Approvals,
Loans, Collateral & Guarantors, Disbursements, Repayments, Cashier Sessions, Collections, Accounting, Reports,
Document Templates, Communications, Loan Products, Loan Calculator, Users & Roles, Organisation, Audit Log,
Notifications, Settings, Go-live, Pawn, Write-offs, Payment gateway, Borrower portal (staff), Provisioning, Bank
reconciliation, Approval limits and the borrower-facing
`/portal`. Backend tests: `pytest -q` (131 passing, including SRS schedule examples E1–E14 and the
acceptance tests AT-APP, AT-CRA, AT-AGR, AT-CLT, AT-DISB, AT-PAY, AT-LOAN, AT-ACC, AT-COLL, AT-PEN, AT-CLS,
AT-RST, AT-RPT, AT-DSH, AT-NTF and AT-PWN).

Phase 3 notes:
- Seed adds approved v1 document templates (EN, KM and bilingual) for the loan agreement, repayment schedule,
  guarantor agreement, collateral pledge, disclosure and acceptance acknowledgement. New versions need a second user
  to approve them (`/templates`).
- Agreement PDFs use fpdf2 with HarfBuzz (`uharfbuzz`) for Khmer shaping and the Noto Sans Khmer font
  (`fonts-noto-core` in the Docker image; on Windows the built-in Khmer UI font is used, or drop
  `NotoSansKhmer-Regular.ttf` into `backend/app/assets/`).
- Approval limits come from each user's `approval_limit_usd` / `approval_limit_khr` and the product approval matrix.
- The credit bureau is not connected, so the credit history panel shows internal data only.

Phase 4 notes:
- Financial commands (disbursement request/confirm, repayment, reversal approval, manual journal) need an
  `Idempotency-Key` header; the same key and body replays the first response. The web app sends one per action.
- Flow: loan officer requests a disbursement → a different user (branch manager) authorises → cashier pays out cash
  from an open cashier session (or a bank transfer is sent and confirmed). Fees marked DEDUCTED reduce the net payout.
- End of day (accrual, billing, applying held credit, snapshots, application expiry, reconciliation) runs from
  Accounting → End of day or `POST /api/v1/accounting/eod`; missed days are caught up in order. It is not scheduled
  automatically yet; call the endpoint from cron in production.
- The chart of accounts and posting rules are seeded; a missing posting rule blocks the transaction
  (`ACCOUNT_MAPPING_MISSING`).
Phase 5 notes:
- End of day now also recalculates penalties, closes fully paid loans, executes accepted reschedules on their
  effective date, evaluates promises to pay, raises follow-ups, and queues and sends reminders.
- Penalty rules come from the loan's approved terms (daily rate, base, grace days, cap); waivers need a second user
  within their limit (`settings.extra.charges.waiver_limits_usd`, default BRMGR $100, OWNER unlimited).
- Collection settings (`settings.extra.collections`): DPD tolerance, buckets, PAR thresholds, escalation days,
  contact hours 7–20 (Phnom Penh time) and at most 3 contacts a day.
- SMS / email providers are set in `settings.extra.notifications` (`sms_provider`, `email_provider`: `SMTP`, `TEST_OK`,
  `TEST_FAIL`). With none set, messages are kept as BLOCKED and can be queued again once a provider is configured.
- Capitalising overdue amounts on reschedule is refused (`CAPITALISATION_NOT_VERIFIED`) until a verified rule exists;
  refinancing is not executed; write-off (RPT-30) is a placeholder; bank statement matching stays manual.
- New columns are added to existing databases at start-up (`sync_columns`); Alembic revision `0002_phase5` does the same.
Phase 6 notes (hardening and go-live — see `docs/go-live/README.md`):
- `ENVIRONMENT=production` turns on: MFA for privileged roles (OWNER, BRMGR, ACCT, CREDAPPR, AUDITOR, SYSADMIN,
  SUPER_ADMIN), reset tokens sent by e-mail only, API docs off, HSTS, and a start-up refusal if the JWT secret,
  database, CORS origins, `FIELD_ENCRYPTION_KEY` or MFA settings are unsafe. `MFA_ENFORCED=true` tests MFA in development.
- Rate limits (per API process): login 10/min/IP, reset 5/15 min/IP, exports 20/h/user, payments 120/min/user.
- Posted loan transactions, journals, repayments and allocations are append-only in the database (triggers).
- Backups: `python scripts/backup.py`; restore test: `python scripts/restore_verify.py backups/<folder>`.
- Go-live page: readiness checks, legacy data migration (template, dry run, post, reconciliation, sign-off), backups.
- Synthetic portfolio + simulated days (staging only): `python scripts/simulate_portfolio.py --loans 40000 --days 90`.
- Load tests: `loadtest/w1.js` (k6, Workload W1) and `loadtest/bench.py`.
Phase 7 notes:
- Pawn lending (`/pawn`): switch the module on in Organisation -> Feature modules (Owner). Flow: collateral officer
  inspects -> branch manager values -> cashier issues the ticket and pays out (seal, vault location, second custodian)
  -> redemption with identity check, renewal, or notice -> holding period -> disposal approval -> sale. Disposal is
  blocked until `settings.extra.pawn.legal_process_verified` is true (after legal advice).
- Write-off: Loan -> Write-off and recovery (accountant proposes, Owner approves); `/write-offs` lists proposals.
- End of day can run itself: `EOD_SCHEDULE_ENABLED=true`, `EOD_SCHEDULE_TIME=23:30` (local `TZ`), `EOD_RUN_AS=acct`.
- Shared rate limits across API processes: `RATE_LIMIT_BACKEND=database`. The refresh token is now an HttpOnly cookie.
- Documents -> Retention lists documents past their retention date; disposal destroys the files and keeps the record.
- Payment gateway (`/gateway`): providers post signed events to `POST /api/v1/gateway/webhooks/{CODE}` (contract on the
  Providers tab). Matching payments are posted automatically as user `GATEWAY_RUN_AS` (default `acct`); the rest wait
  in the unmatched queue. The seeded TEST provider has a simulator (not in production; switch it off before go-live).
- Borrower portal: staff enrol borrowers on `/borrower-portal`; borrowers open `/portal`, enter their phone and the SMS
  code. Outside production the code is also shown on screen (no SMS provider needed for testing).
- Existing databases: run Alembic `0004_phase7` (or start the API once), then grant new flags on existing roles in
  Users & Roles if wanted (e.g. Owner documents delete for retention disposal).
Phase 8 notes:
- Provisioning (`/provisioning`): create a policy version (illustrative template), submit, and have another user approve it;
  then preview and post a provision run as of a date. RPT-38 lists the classification per loan.
- Recognition settings (same page): accrual suspension DPD and fee treatment per fee code. End of day applies them.
- Bank reconciliation (`/bank-reconciliation`): import a CSV statement (date, description, reference, amount), match
  automatically or by hand, book bank-only items through an approved journal, then mark the statement reconciled.
- Approval limits (`/approval-limits`, Owner): per-action limits and time-bound delegation.
- Product versions: Payment in advance (hold until due, or prepay principal).
- Existing databases: run Alembic `0005_phase8` (or start the API once).
Phase 9 notes:
- Rate indexes (`/rate-indexes`, Accountant proposes, Owner approves): loans on VARIABLE product versions naming the
  index are repriced to index + margin on the same due dates.
- Product versions: "Disburse in tranches" and maximum tranches; later tranches re-amortise until the first repayment.
- Refinancing and capitalisation are off by default (Organisation -> Feature modules). With refinancing on, a new
  application can name an active loan of the same borrower; its disbursement pays that loan off.
- Existing databases: run Alembic `0006_phase9` (or start the API once).
<!-- __SEED_ACCOUNTS__ -->
