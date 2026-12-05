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
Phases 1–3 of the SRS: see `docs/BUILD_PLAN.md`. Pages: Borrowers, Documents, Loan Applications, Approvals, Loans,
Collateral & Guarantors, Document Templates, Loan Products, Loan Calculator, Users & Roles, Organisation, Audit Log,
Notifications, Settings. Backend tests: `pytest -q` (67 passing, including SRS schedule examples E1–E14 and the
phase 3 acceptance tests AT-APP, AT-CRA, AT-AGR, AT-CLT).

Phase 3 notes:
- Seed adds approved v1 document templates (EN, KM and bilingual) for the loan agreement, repayment schedule,
  guarantor agreement, collateral pledge, disclosure and acceptance acknowledgement. New versions need a second user
  to approve them (`/templates`).
- Agreement PDFs use fpdf2 with HarfBuzz (`uharfbuzz`) for Khmer shaping and the Noto Sans Khmer font
  (`fonts-noto-core` in the Docker image; on Windows the built-in Khmer UI font is used, or drop
  `NotoSansKhmer-Regular.ttf` into `backend/app/assets/`).
- Approval limits come from each user's `approval_limit_usd` / `approval_limit_khr` and the product approval matrix.
- `POST /api/v1/loan-applications/run-expiry` expires idle files; the daily scheduler arrives with phase 4 end of day.
- Disbursement is phase 4. The credit bureau is not connected, so the credit history panel shows internal data only.
<!-- __SEED_ACCOUNTS__ -->
