# Build plan — Loan Management System (LMS)

Phases follow SRS Section 21. Each phase is delivered tested and runnable; `docs/TRACEABILITY.md` tracks every FR.

| Phase | Scope (SRS 21.x) | Status |
|---|---|---|
| 1 | Foundations: sign-in with MFA, roles and permissions with branch scope and SoD, company / branch / currency / exchange-rate / calendar settings, document numbering, hash-chained audit log, borrowers with duplicate detection and encrypted identifiers, private document storage | **Delivered** |
| 2 | Product versions with maker-checker approval; schedule engine (reducing equal installment / equal principal, flat, interest-only, bullet; weekly to quarterly; 30/360, ACT/365, ACT/366, ACT/ACT; grace; irregular first period; KHR rounding; effective rate); golden tests E1–E14 | **Delivered** |
| 3 | Origination: applications with product snapshot, documents, DSR assessment, multi-level approval with user limits, conditions/exceptions, bilingual agreements, collateral and guarantors | **Delivered** |
| 4 | Disbursement, repayments (waterfall, receipts, reversals), loan ledger, chart of accounts and journals, cashier sessions, end-of-day accrual, reconciliation | **Delivered** |
| 5 | DPD / PAR, collections, penalties and waivers, settlement and closure, rescheduling, reports RPT-01..30 / 42, dashboards, notifications; refunds, statements, financial statements | **Delivered** |
| 6 | Hardening: load / security / restore tests, migration, UAT, pilot | **Delivered** (system side; staging runs and sign-offs pending) |
| 7 | Pawn lending (FR-PWN-001..007), write-off and recovery, payment gateway, borrower self-service portal, phase 6 backlog | **Delivered** |
| 8 | Provisioning (FR-ACC-008, RPT-38), accrual suspension (FR-ACC-006), fee recognition (FR-PEN-009), bank reconciliation (FR-ACC-010), advance-payment rule (FR-PAY-005), action limits and delegation (FR-AUTH-006), officer and cashier dashboards (FR-DSH-002/004), borrower history (FR-BOR-011) | **Delivered** |
| 9 | Variable-rate repricing (FR-CALC-013), capitalisation in restructuring (FR-RST-007), tranche disbursement (FR-DISB-008), refinancing execution (FR-RST-009) | **Delivered** |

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

## Phase 5 decisions (also in TRACEABILITY notes)
- DPD counts from the oldest installment with unpaid principal and interest above the tolerance in settings.
- Penalty = Σ over each late day of the overdue base × daily rate, rounded once; payments and reversals recalculate it
  from the value date. Rules come from the loan's terms snapshot, so product changes never apply retroactively.
- Every schedule change (prepayment, settlement, reschedule) writes a new schedule version; old rows are kept.
  Reversing a payment made before the current version returns SCHEDULE_CHANGED.
- A settlement quote is valid on its quote date only; a closed loan reopens if a reversal leaves money owing.
- Capitalisation on reschedule is refused until a verified rule exists; refinancing (Could) is deferred.
- Reports carry a management-report label; personal-data reports need borrowers:E to export; exports are audited.
- Messages need consent except mandatory notices; failures retry after 1, 5 and 15 minutes, then alert the branch manager.
- RPT-30 write-off is a placeholder until write-off is built; bank statement matching stays manual.

## Phase 6 decisions (also in TRACEABILITY notes)
- MFA is enforced by environment (production) for the roles in `MFA_REQUIRED_ROLES`; un-enrolled users get
  `403 MFA_SETUP_REQUIRED` except on account/MFA endpoints and the web app sends them to My Account.
- Immutability (AC-08) is enforced by database triggers, not only by the API; reversals are the only correction path.
- Migration loads opening balances as `MIGRATION` ledger rows with one journal per loan against MIGRATION_SUSPENSE (2900);
  overdue amounts become one billed arrears installment dated at the oldest unpaid due date (drives DPD); penalties
  run only from the day after cut-over; legacy terms the product cannot represent go to manual review, not approximated.
  Sign-off needs zero differences, a balanced ledger, a zero suspense and a different user from the poster.
- Readiness checks are computed live; configuration items fail only in production (warnings in development).
- The effective-rate (IRR) disclosure now uses 50-digit decimals (exact fractions were too slow for long schedules).

## After phase 6 (go-live activities and backlog)
1. Run on staging: k6 Workload W1, `simulate_portfolio.py --loans 40000 --days 90`, restore test on PostgreSQL,
   independent penetration test (S-10). Record results in `docs/go-live`.
2. UAT sessions with finance sign-off, training in Khmer and English, pilot branch migration and one month-end parallel run.
3. Backlog (done in phase 7 except the live SMS gateway): scheduled end of day, document retention disposal,
   HttpOnly refresh cookie, shared rate-limit counters, write-off (RPT-30), collateral/guarantor import.

## Phase 7 decisions (also in TRACEABILITY notes)
- Pawn: each item is a collateral asset; each ticket owns one loan on the seeded product PWN (simple-interest bullet,
  36 % a year, 1-6 months, LTV 70 %), so payments, penalties, the ledger and the GL reuse the servicing core.
  The module is off until the Owner switches it on (Organisation -> Feature modules); disposal stays blocked until
  `settings.extra.pawn.legal_process_verified` is set after legal advice (V-item). Renewal runs from the current maturity.
- Write-off: Owner approval (not the proposer), allowance method by default, memo accounts 9000/9010 keep the amount for
  recoveries; collection continues after write-off.
- Payment gateway and portal have no SRS detail; the designs are recorded in TRACEABILITY (phase 7 table).
- Existing installations: `sync_roles_and_permissions` adds new modules but does not change flags on existing ones
  (for example OWNER documents delete for retention disposal): grant them in Users & Roles. Alembic `0004_phase7`.

## After phase 7
1. Go-live activities from phase 6 (staging runs, UAT, pilot) still apply.
2. Live SMS gateway for portal codes and reminders; a real payment provider's onboarding (secret exchange, IP allow-list).
3. Refinancing execution, credit bureau (delivered in phase 8: provisioning and bank statement matching).

## Phase 8 decisions (also in TRACEABILITY notes)
- Provisioning policy is versioned and maker-checker (accountant prepares, another user approves); a version applies only from a
  future or current effective date, past runs are never recalculated. Classes are by DPD with a rate each; restructured loans
  (an executed modification) sit at least in the configured class. Base: principal, or principal plus interest receivable.
  Each run posts only the change against the allowance held (Dr 5000 Impairment expense / Cr 1190 Allowance, or the reverse),
  per currency and branch; runs are in date order and can be reversed (latest first). Seeded rates are illustrative (V-09).
- Accrual suspension: from the configured DPD, new interest, fee and penalty income goes to contra-asset suspense accounts
  (1115, 1125, 1126); optionally the already recognised accruals move there too. Collections release suspense to income inside
  the payment journal, so a reversal mirrors it. Write-off clears unrecognised suspense before the allowance.
- Fee recognition per fee code: when charged (default), when collected (through suspense), or deferred (upfront product fees
  only; 2110 Deferred fee income, amortised straight line to the last due date by end of day; remainder on closure).
- Bank reconciliation: CSV statement per bank account and period (balanced, no overlap); auto-match on exact amount within
  3 days, reference as tie-break; manual match may combine ledger lines; bank-only items become a manual journal that another
  user approves; a statement closes only when every line is cleared and the difference is zero.
- Approval limits: loan approval keeps the USD/KHR limits; other actions take a per-user USD-equivalent limit or the role
  default. A delegation (max 90 days) lets the acting approver use the higher of the two limits; SoD rules still apply.
- Advance payments: product rule HOLD_UNAPPLIED (default) or PREPAY_PRINCIPAL (excess after dues prepays principal with the
  product's REDUCE_TERM or REDUCE_INSTALLMENT option, same as a prepayment).
- Officer dashboard counts records the officer created (borrowers, applications) and loans from those applications.

## After phase 8
1. Accountant confirms provisioning classes/rates (V-09) and recognition settings (V-10) before the first live run.
2. Credit bureau remains out of scope (refinancing, tranches, repricing and capitalisation were delivered in phase 9).

## Phase 9 decisions (also in TRACEABILITY notes)
- Rate resets and later tranches are recorded as executed system modifications (RATE_RESET, TRANCHE) with a new schedule
  version on the contractual due dates. They are not restructurings and do not count for provisioning.
- Repricing: index value proposed by the accountant, approved by another user; applied at once when effective today, else by
  end of day. Effective date is the later of the value date and the loan's accrued-to date.
- Tranches: product setting (max 2-12); allowed only before the first repayment and never dated before the last tranche.
- Refinancing: feature toggle, same borrower and currency, full principal, value date today; the old loan's payoff is
  credited to 2190 by the new loan and debited by an internal REFINANCE settlement on the old loan.
- Capitalisation: feature toggle (off by default until V-01/V-09), RESTRUCTURE only; fees and penalties stay due on the
  first new installment.

## After phase 9
1. Owner switches on capitalisation and refinancing only after the legal and accounting reviews (V-01, V-09).
2. Credit bureau integration remains out of scope.
