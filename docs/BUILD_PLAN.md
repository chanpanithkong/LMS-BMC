# Build plan — Loan Management System (LMS)

Phases follow SRS Section 21. Each phase is delivered tested and runnable; `docs/TRACEABILITY.md` tracks every FR.

| Phase | Scope (SRS 21.x) | Status |
|---|---|---|
| 1 | Foundations: sign-in with MFA, roles and permissions with branch scope and SoD, company / branch / currency / exchange-rate / calendar settings, document numbering, hash-chained audit log, borrowers with duplicate detection and encrypted identifiers, private document storage | **Delivered** |
| 2 | Product versions with maker-checker approval; schedule engine (reducing equal installment / equal principal, flat, interest-only, bullet; weekly to quarterly; 30/360, ACT/365, ACT/366, ACT/ACT; grace; irregular first period; KHR rounding; effective rate); golden tests E1–E14 | **Delivered** |
| 3 | Origination: applications with product snapshot, documents, DSR assessment, multi-level approval with user limits, conditions/exceptions, bilingual agreements, collateral and guarantors | **Delivered** |
| 4 | Disbursement, repayments (waterfall, receipts, reversals), loan ledger, chart of accounts and journals, cashier sessions, end-of-day accrual | Next |
| 5 | DPD / PAR, collections, penalties and waivers, settlement and closure, rescheduling, reports RPT-01..30 / 42, dashboards, notifications | Planned |
| 6 | Hardening: load / security / restore tests, migration, UAT, pilot | Planned |
| 7 | Deferred items (pawn, credit bureau, payment integrations, self-service) | Optional |

## Phase 1–2 decisions (also in TRACEABILITY notes)
- `SUPER_ADMIN` is an installation account only; day-to-day administration uses the SRS `SYSADMIN` role.
- API errors use the template envelope `{success, error{code, message, message_km, details}}` rather than RFC 9457.
- Out-of-branch records return 404 (AT-AUTH-01) so their existence is not revealed.
- A first due date on a month end keeps payments on month ends (SRS examples E7/E8).
- Malware scanning is a hook (EICAR signature check); plug in ClamAV for production.
- Approval-limit delegation (FR-AUTH-006) and document retention disposal are deferred to phase 3.

## Phase 3 decisions (also in TRACEABILITY notes)
- An application binds the product version in force on the submit date; a later version approved for a future date does not block it.
- DSR = (existing installments + proposed installment) / monthly income; the preliminary figure is shown for information and the analyst confirms it.
- Amounts above the approver's limit move to the next level of the product approval matrix; open policy exceptions block the final approval.
- The analyst who submitted the assessment cannot approve the same application (maker-checker).
- Only the latest generated document can be executed; the executed copy and its SHA-256 are kept and the agreement is locked after acceptance.
- Collateral release needs a requester and a different authoriser; it is blocked while obligations are outstanding unless raised as an exception.
- Credit bureau lookups are not connected (FR-CRA-003 partial); approval-limit delegation (FR-AUTH-006) remains deferred.

## Next module order (phase 4)
1. Disbursement against accepted loans, with pre-disbursement conditions checked.
2. Repayments: allocation waterfall, receipts, reversals.
3. Loan ledger, chart of accounts and journals.
4. Cashier sessions and end-of-day accrual (also runs application expiry).
