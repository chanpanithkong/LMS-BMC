# Build plan — Loan Management System (LMS)

Phases follow SRS Section 21. Each phase is delivered tested and runnable; `docs/TRACEABILITY.md` tracks every FR.

| Phase | Scope (SRS 21.x) | Status |
|---|---|---|
| 1 | Foundations: sign-in with MFA, roles and permissions with branch scope and SoD, company / branch / currency / exchange-rate / calendar settings, document numbering, hash-chained audit log, borrowers with duplicate detection and encrypted identifiers, private document storage | **Delivered** |
| 2 | Product versions with maker-checker approval; schedule engine (reducing equal installment / equal principal, flat, interest-only, bullet; weekly to quarterly; 30/360, ACT/365, ACT/366, ACT/ACT; grace; irregular first period; KHR rounding; effective rate); golden tests E1–E14 | **Delivered** |
| 3 | Origination: applications with product snapshot, documents, DSR assessment, multi-level approval with user limits, conditions/exceptions, bilingual agreements, collateral and guarantors | **Delivered** |
| 4 | Disbursement, repayments (waterfall, receipts, reversals), loan ledger, chart of accounts and journals, cashier sessions, end-of-day accrual, reconciliation | **Delivered** |
| 5 | DPD / PAR, collections, penalties and waivers, settlement and closure, rescheduling, reports RPT-01..30 / 42, dashboards, notifications; refunds, statements, financial statements | Next |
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

## Phase 4 decisions (also in TRACEABILITY notes)
- Full disbursement only; tranches (FR-DISB-008, Could) return PARTIAL_DISBURSEMENT_NOT_SUPPORTED.
- If the value date differs from the planned date, the schedule is re-anchored to the actual date.
- Default waterfall PENALTY → FEE → INTEREST → PRINCIPAL, oldest installment first; money paid before anything is due
  is held as unapplied credit and applied by end of day when installments fall due.
- A reversal keeps the original rows and adds reversing rows; later payments are unapplied and re-applied in value-date order.
- Backdating beyond the settings window (default 3 days) needs a manager's approval for that loan and date.
- A closed period rejects manual journals; system postings dated in it move to the next open period.
- The cash float is physical and not journaled; only cash in and out and the reviewed variance post to the GL.
- Impairment (FR-ACC-008) is deferred; refunds, statements and financial statements move to phase 5.

## Next module order (phase 5)
1. DPD buckets, PAR and arrears loan statuses; penalties and waivers.
2. Collections queue and promises to pay.
3. Settlement, closure (with closed-loan protection) and refunds of unapplied credit.
4. Rescheduling with a new schedule version.
5. Reports RPT-01..30 / 42, loan statements, income statement and balance sheet; dashboards and notifications.
