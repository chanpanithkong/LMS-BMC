# Phase 6 — hardening and go-live (SRS §21.7)

| Activity (SRS §21.7) | What is in the system | Document |
|---|---|---|
| Load tests on Workload W1 | `loadtest/w1.js` (k6), `loadtest/bench.py`, `backend/scripts/simulate_portfolio.py`, trigram indexes (Alembic 0003) | `LOAD_TEST_PLAN.md`, `LOAD_TEST_REPORT.md` |
| Security assessment | MFA enforcement, rate limits, security headers, production guard, append-only triggers, permission-coverage test | `SECURITY_ASSESSMENT.md` |
| Restore test | `backend/scripts/backup.py`, `backend/scripts/restore_verify.py`, Go-live → Backups | `BACKUP_RESTORE_RUNBOOK.md` |
| Data migration with reconciliation | Go-live → Data migration (dry run, post, reconciliation, sign-off) | `MIGRATION_RUNBOOK.md` |
| UAT with finance sign-off | — | `UAT_SCRIPTS.md` |
| Staff training in Khmer and English | — | `TRAINING_GUIDE_EN.md`, `TRAINING_GUIDE_KM.md` |
| Pilot branch with parallel run | — | `PILOT_PARALLEL_RUN.md` |
| Go-live checklist (AC-01…AC-20 gate) | Go-live → Readiness checks | `GO_LIVE_CHECKLIST.md` |

The system-side work is done and tested. The activities themselves (running k6 on staging, the penetration test, UAT
sessions, training, the pilot month and the sign-offs) are carried out by the project team using these documents.
