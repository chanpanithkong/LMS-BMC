# Security assessment — LMS phase 6 (AC-17)

Scope: FastAPI backend, Next.js frontend, PostgreSQL schema, deployment files in this repository.
Method: review against OWASP ASVS 4.0 level 2 and the SRS NFR-SEC requirements, plus automated tests
(`backend/tests/test_hardening.py`). This is the development team's self-assessment; an independent penetration test of
the staging environment is still required before go-live (finding S-10).

## Controls in place

| Area | Control | Evidence |
|---|---|---|
| Authentication | Argon2 password hashes; lockout after repeated failures; 15-minute access tokens, 7-day refresh tokens with rotation and session list | `app/core/security.py`, `api/v1/auth.py` |
| MFA (NFR-SEC-001) | TOTP; mandatory for SUPER_ADMIN, SYSADMIN, OWNER, ACCT, BRMGR, CREDAPPR, AUDITOR when `ENVIRONMENT=production` (or `MFA_ENFORCED=true`). Until enrolled the API answers `403 MFA_SETUP_REQUIRED` to everything except the account/MFA endpoints; the web app sends the user to My Account. Required roles cannot switch MFA off | `app/core/hardening.py`; `test_mfa_required_for_privileged_roles` |
| Authorisation (NFR-SEC-002) | Every business endpoint checks `require_permission`; branch scope returns 404 for other branches; maker-checker and segregation of duties on financial approvals | `test_every_endpoint_checks_permission` walks all 250+ routes |
| Rate limits (NFR-SEC-007) | Login 10/min per IP; password reset 5 per 15 min per IP; exports 20/h per user; payments 120/min per user; `429` with `Retry-After` | `test_login_rate_limit_returns_429_with_retry_after` |
| Headers (NFR-SEC-006) | API: nosniff, frame DENY, no-referrer, CSP `default-src 'none'`, `Cache-Control: no-store`, HSTS over HTTPS. Web: CSP (self only), frame-ancestors none, nosniff, referrer policy, permissions policy; `X-Powered-By` removed | `test_security_headers_present`; `frontend/next.config.ts` |
| Data at rest | Identification numbers encrypted (Fernet) with a keyed search hash; only last 4 digits shown | `app/core/crypto.py` |
| Financial integrity (AC-08) | Database triggers refuse UPDATE/DELETE of loan transactions, posted journals and lines, repayments and allocations, whatever the client or DB role | `app/core/integrity.py`; `test_ac08_posted_records_refuse_update_and_delete` |
| Audit (FR-AUD) | Hash-chained audit log; verification endpoint and readiness check | `GET /audit-logs/verify` |
| Files (FR-FIL) | 10 MB limit, type allow-list, EICAR scan hook, 5-minute signed download links, access log | `api/v1/documents.py` |
| Configuration (NFR-SEC-010) | API refuses to start in production with the default JWT secret, SQLite, non-TLS CORS origins, missing `FIELD_ENCRYPTION_KEY` or MFA switched off; API docs off in production | `Settings.production_problems()` |
| Idempotency | Financial commands require an `Idempotency-Key` | phase 4 tests |

## Findings

| ID | Severity | Finding | Status |
|---|---|---|---|
| S-01 | High | Password-reset endpoint returned the reset token in the response (account takeover by anyone who knows a username) | **Fixed**: in production the token is only e-mailed; the response is generic |
| S-02 | High | MFA available but not enforced for privileged roles (NFR-SEC-001) | **Fixed**: enforced in production, see above |
| S-03 | Medium | Posted ledger rows could be changed with direct SQL by the application DB role (AC-08) | **Fixed**: append-only triggers, installed at start-up and by Alembic 0003 |
| S-04 | Medium | No rate limit on exports and payment posting | **Fixed** |
| S-05 | Medium | Missing security headers on API and web | **Fixed** |
| S-06 | Medium | Rate-limit windows are kept in each API process; with N workers the effective limit is N × the setting | **Open (accepted with mitigation)**: also set limits on the nginx reverse proxy (`limit_req`), or move counters to Redis before scaling out |
| S-07 | Medium | Access and refresh tokens are kept in `localStorage`, readable by any script that runs in the page | **Open (accepted with mitigation)**: strict CSP (no third-party scripts) limits XSS; plan HttpOnly refresh cookie in a later release |
| S-08 | Low | CSP allows `'unsafe-inline'` scripts and styles (needed by Next.js without nonces) | Open — move to nonce-based CSP later |
| S-09 | Low | Seeded demo accounts with published passwords exist in every new database | **Mitigated**: readiness check DEMO_PASSWORDS fails in production until every one is changed or disabled |
| S-10 | — | Independent penetration test of staging not yet done | **Open — required before go-live** |
| S-11 | Low | SUPER_ADMIN installation account has every permission | Mitigated: readiness check BOOTSTRAP warns until it is disabled after go-live |

AC-17 is met when S-10 is closed with no open high or critical findings, and the readiness page shows CONFIG, MFA and
DEMO_PASSWORDS as Pass in production.

## Operational security (to configure on the servers)

- TLS 1.2+ only on nginx, HSTS, HTTP → HTTPS redirect; `client_max_body_size 20m`.
- PostgreSQL: application role owns no superuser rights; separate migration role for Alembic; `pg_hba` restricted to the
  app hosts; encrypted, off-site WAL archive (see `BACKUP_RESTORE_RUNBOOK.md`).
- Secrets (`JWT_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, SMTP password) in the server's secret store, never in git.
- Rotate `JWT_SECRET_KEY` to sign everyone out after a suspected leak; `FIELD_ENCRYPTION_KEY` rotation needs a re-encryption job (not built).

Assessed by: ____________________  Date: __________   Accepted by (System Administrator): ____________________
