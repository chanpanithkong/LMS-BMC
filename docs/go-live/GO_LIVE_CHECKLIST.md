# Go-live checklist — LMS (SRS §21.7, gate = §24 acceptance criteria AC-01 … AC-20)

Go-live is approved only when every row below is **Met** and signed by its owner. "System check" rows are verified
live on the **Go-live → Readiness checks** page (`GET /api/v1/go-live/readiness`); run it again on the cut-over day.

Status values: Met · Open · N/A (with reason). Evidence lives in this folder unless stated otherwise.

| AC | Criterion (short) | How it is shown | System check | Owner | Status | Signed / date |
|---|---|---|---|---|---|---|
| AC-01 | All Must requirements implemented; Should/Could done or deferred | `docs/TRACEABILITY.md` (RTM) with test names | — | Product Owner | Open | |
| AC-02 | Test cases §19.3 pass with the exact expected values | `pytest -q` report (schedule examples E1–E14, AT-* acceptance tests) | — | QA Lead, Finance | Open | |
| AC-03 | Schedules reproduced by finance for ≥ 3 loans per active product version | Signed comparison sheets (UAT script FIN-02) | Holiday calendar confirmed (CALENDAR) | Finance | Open | |
| AC-04 | Σ principal = contractual principal; final balance zero | Engine property tests in `tests/test_engine*.py` | — | QA Lead | Open | |
| AC-05 | No floating-point type for money or rates | `tests/test_hardening.py::test_no_float_columns_for_money`; code review | — | Development Lead | Open | |
| AC-06 | Zero duplicate payments/disbursements, zero unbalanced journals under concurrency | AT-PAY-03, AT-DISB-02 tests; k6 repayment scenario (`loadtest/w1.js`) | — | QA Lead | Open | |
| AC-07 | Ledger = GL = caches on 40,000 synthetic loans after 90 days | `backend/scripts/simulate_portfolio.py --loans 40000 --days 90` report; small version in `tests/test_migration.py` | RECONCILIATION | Accountant | Open | |
| AC-08 | Posted transactions/journals cannot be changed through the app or the DB role | Database triggers (`app/core/integrity.py`); `tests/test_hardening.py::test_ac08_*` | TRIGGERS | Auditor | Open | |
| AC-09 | Maker-checker, limits, branch scope, SoD verified | Permission and SoD tests (`test_platform`, `test_origination`, `test_servicing*`) | — | Auditor | Open | |
| AC-10 | Administrators have no financial permissions by default | TC-AUTH-003 test; RBAC matrix | BOOTSTRAP (installation account disabled) | Auditor | Open | |
| AC-11 | Every financial transaction and approval audited with before/after and reason | Sample audit review (UAT script AUD-01) | AUDIT_CHAIN | Auditor | Open | |
| AC-12 | Product changes never alter existing loans; schedule changes only via versions | Phase 3–5 tests (terms snapshot, schedule versions) | — | Head of Credit | Open | |
| AC-13 | Reversals keep originals, mirror entries, recalculate DPD | AT-PAY-04 test; UAT script CSH-04 | — | Accountant | Open | |
| AC-14 | DPD, buckets, PAR match manual calculation on ≥ 50 loans | Comparison sheet from RPT-12/RPT-17 exports (UAT COL-03) | — | Head of Collections | Open | |
| AC-15 | Agreements, receipts, statements correct in KM and EN on branch printers | Printed samples per branch printer (UAT BR-05) | — | Branch Manager | Open | |
| AC-16 | NFR-PERF targets met under Workload W1 | `LOAD_TEST_REPORT.md` (k6 on staging) | — | Development Lead | Open | |
| AC-17 | No open high/critical security findings; MFA enforced for privileged roles | `SECURITY_ASSESSMENT.md` | CONFIG, MFA, DEMO_PASSWORDS | System Administrator | Open | |
| AC-18 | Restore test within RTO (4 h) with ledger reconciliation | `restore_report.md` from `scripts/restore_verify.py`; `BACKUP_RESTORE_RUNBOOK.md` | BACKUP | Operations | Open | |
| AC-19 | Pilot-branch migration reconciled to legacy and accounting | Signed-off migration batch + exported reconciliation (`MIGRATION_RUNBOOK.md`) | MIGRATION | Finance | Open | |
| AC-20 | Legal/regulatory/accounting items answered by advisers; reports labelled | V-item log (SRS §25.1) with adviser answers; report label on every report | — | Owner, Compliance | Open | |

## Cut-over day (in order)

1. Freeze legacy postings for the pilot branch at the agreed time; export the legacy files (loans, schedule, GL trial balance).
2. Production settings: `ENVIRONMENT=production`, strong `JWT_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, PostgreSQL `DATABASE_URL`,
   HTTPS-only `CORS_ORIGINS`, `PUBLIC_APP_URL`, SMTP settings. The API refuses to start if any is unsafe.
3. `alembic upgrade head` (creates tables, the append-only triggers and the trigram search indexes).
4. Change or disable every seeded demo account; disable the installation (`admin`) account after creating real administrators.
5. Every privileged user enrols an authenticator app at first sign-in (enforced).
6. Run end of day up to the cut-over date; confirm the holiday calendar for the year; configure SMS/e-mail providers.
7. Upload the migration file (dry run), fix errors and review items, post, reconcile, clear the suspense with the legacy
   GL opening journal, finance sign-off (`MIGRATION_RUNBOOK.md`).
8. Take a backup and run the restore test the same day.
9. Readiness page: no **Fail**; every **Warning** explained in writing.
10. Owner gives the written go-live approval below.

## Approval

| Role | Name | Decision | Signature | Date |
|---|---|---|---|---|
| Business Owner | | | | |
| Finance reviewer | | | | |
| Head of Credit | | | | |
| System Administrator | | | | |
| Auditor (observer) | | | | |

## Phase 7 additions to check before go-live
- Payment gateway: switch the TEST provider off (`/gateway` Providers); create each real provider, give it its signing
  secret over a secure channel, and test one small payment end to end. Reconcile the first settlement statement.
- Borrower portal: configure the SMS provider (`settings.extra.notifications.sms_provider`); in production the sign-in
  code is never shown on screen. Enrol pilot borrowers only after checking their phone numbers.
- Pawn: keep the module off until the pawn product, LTV and the legal disposal process are confirmed; set
  `settings.extra.pawn.legal_process_verified` only on the adviser's written answer.
- Scheduled end of day (`EOD_SCHEDULE_ENABLED`) and `RATE_LIMIT_BACKEND=database` when more than one API process runs.
- Write-off method (`settings.extra.write_off.method`: ALLOWANCE or DIRECT) agreed with finance.

## Phase 8 additions to check before go-live
- Database migration `0005_phase8` applied (`alembic upgrade head`) and the new account mappings present (1115, 1125, 1126,
  2110, 5000) in Accounting -> Mappings.
- Provisioning policy: replace the illustrative classes and rates with the approved methodology (V-09); accountant prepares,
  a second user approves; post the first run at month end and compare RPT-38 with the allowance account.
- Recognition settings (Provisioning -> Recognition settings): suspension DPD and fee treatment confirmed by the accountant
  (V-10) before go-live; changing them later affects only future postings.
- Approval limits: Owner sets per-action limits for each approver; check delegations are revoked after pilot cover ends.
- Bank reconciliation: map each bank account (BANK mapping) and reconcile the first month's statement before cut-over sign-off.

## Phase 9 additions to check before go-live
- Database migration `0006_phase9` applied and the REFINANCE mapping (2190 Refinancing clearing) present in Accounting -> Mappings.
- Capitalisation and refinancing stay off (Organisation -> Feature modules) until the legal review (V-01) and the
  accountant (V-09) confirm the treatment.
- Variable-rate products: create each rate index (`/rate-indexes`) with its current value before activating a VARIABLE
  product version that names it; check the repricing preview before approving a new value.
- Tranche products: set the maximum tranches on the product version; confirm the 2190 balance is zero at each month end.
