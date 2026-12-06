# Backup and restore runbook (NFR-REL-002/003, AC-18)

Targets: **RPO ≤ 15 minutes**, **RTO ≤ 4 hours**, quarterly restore test with ledger reconciliation.

## 1. Continuous protection (RPO 15 min) — PostgreSQL

The nightly logical backup below is not enough for a 15-minute RPO on its own. On the database server:

```
wal_level = replica
archive_mode = on
archive_command = 'pgbackrest --stanza=lms archive-push %p'   # or wal-g / barman
archive_timeout = 300
```

Use pgBackRest (or WAL-G) with an encrypted repository off site; daily full or differential backup; keep 35 days.
Point-in-time recovery to any moment within the retention window is then possible.

## 2. Nightly application backup (verifiable)

```
cd backend
python scripts/backup.py            # writes BACKUP_DIR/<UTC timestamp>/
```

Each folder holds the database copy (`pg_dump` custom format, or an SQLite online copy in development), `uploads.zip`
(borrower documents) and `manifest.json` with row counts, loan-ledger totals by component, journal debit/credit totals,
repayment totals, the audit-chain head and SHA-256 checksums. Copy the folder to the off-site store.

Schedule: cron `30 23 * * * cd /app/backend && python scripts/backup.py` (after end of day).

## 3. Restore test (AC-18) — at least quarterly and on the cut-over day

```
createdb lms_restore_check                                   # empty scratch database
python scripts/restore_verify.py backups/<folder> --target-url postgresql+asyncpg://user:pass@host/lms_restore_check
```

The script checks the checksum, restores, then compares row counts and totals with the manifest, reconciles the loan
ledger to the general ledger and the balance caches, verifies the audit hash chain and that the append-only triggers
exist. It writes `restore_report.md` next to the backup and records the result in the manifest, which the
**Go-live → Backups** tab and the readiness check BACKUP show. Exit code 0 = pass.

The script's time covers database restore and verification. For the RTO also time: new server or container start,
`uploads.zip` extraction, DNS / load-balancer switch and a smoke test (sign in, open a loan, print a receipt).
Record the total on the report; it must be under 4 hours.

## 4. Full recovery procedure

1. Declare the incident; stop the API (`docker compose stop backend`) so no new postings arrive.
2. Restore PostgreSQL: point-in-time with pgBackRest to the last good moment, or `pg_restore` of the last nightly backup.
3. Extract `uploads.zip` into `UPLOAD_DIR`.
4. `alembic upgrade head` (no-op if the backup is current) and start the API; the start-up re-installs the triggers.
5. Accounting → Reconciliation and Audit log → Verify chain must both pass; run end of day if a business date was missed.
6. Re-enter any transactions after the recovery point from paper receipts / bank statements (cashiers keep receipts).

## Restore test log

| Date | Backup | Result | Restore + verify (s) | Full RTO (h) | Done by | Checked by |
|---|---|---|---|---|---|---|
| | | | | | | |
