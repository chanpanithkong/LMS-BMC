# Build plan — Loan Management System (LMS)

Phases follow SRS Section 21. Each phase is delivered tested and runnable; `docs/TRACEABILITY.md` tracks every FR.

| Phase | Scope (SRS 21.x) | Status |
|---|---|---|
| 1 | Foundations: sign-in with MFA, roles and permissions with branch scope and SoD, company / branch / currency / exchange-rate / calendar settings, document numbering, hash-chained audit log, borrowers with duplicate detection and encrypted identifiers, private document storage | **Delivered** |
| 2 | Product versions with maker-checker approval; schedule engine (reducing equal installment / equal principal, flat, interest-only, bullet; weekly to quarterly; 30/360, ACT/365, ACT/366, ACT/ACT; grace; irregular first period; KHR rounding; effective rate); golden tests E1–E14 | **Delivered** |
| 3 | Origination: applications with product snapshot, documents, DSR assessment, multi-level approval with user limits, conditions/exceptions, bilingual agreements, collateral and guarantors | Next |
| 4 | Disbursement, repayments (waterfall, receipts, reversals), loan ledger, chart of accounts and journals, cashier sessions, end-of-day accrual | Planned |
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

## Next module order (phase 3)
1. Loan applications (`FR-APP`) with product-version snapshot, required-document checklist and status machine.
2. Credit assessment (`FR-CRA`): DSR, internal history, recommendation.
3. Approval with limits from `users.approval_limit_*` and the product `approval_matrix`; conditions and exceptions.
4. Collateral (`FR-CLT`) and guarantors; agreements (`FR-AGR`) as EN/KM PDF.
