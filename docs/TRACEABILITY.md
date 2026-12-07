# Traceability - LMS SRS

Status: `todo` -> `partial` -> `done` (acceptance tests pass). `deferred` = optional item left out, with reason.

Summary: deferred 3, done 209, partial 16 (of 228)

Phases 1-2 delivered: sign-in & users, organisation, audit, borrowers, documents, loan products, schedule engine.
Phase 3 delivered: loan applications, credit assessment, approvals with limits, conditions and exceptions, bilingual agreements, collateral and guarantors.
Phase 4 delivered: disbursement with fee deduction and schedule anchoring, repayments (waterfall, receipts, unapplied credit, reversals, backdating), loan ledger and balances, chart of accounts and automatic journals, cashier sessions, end of day, reconciliation.

Phase 7 delivered: pawn lending (FR-PWN-001..007), write-off and recovery (WF-15, RPT-30), payment gateway, borrower self-service portal, and the phase 6 backlog (scheduled end of day, document retention disposal, HttpOnly refresh cookie, shared rate-limit counters, collateral/guarantor migration).

Phase 5 delivered: DPD, buckets and PAR, collections (assignment, contacts, promises, safeguards), penalties and waivers, settlement, prepayment, closure and refunds, rescheduling with schedule versions, reports RPT-01..30 and RPT-42, loan statements, dashboards, SMS/email notifications with consent.

| Req ID | Prio | Title | API | UI | Tests | Status | Notes |
|---|---|---|---|---|---|---|---|
| FR-AUTH-001 | Must | Sign in and sign out | /auth/login, /auth/logout, /auth/refresh | /login | test_platform | done |  |
| FR-AUTH-002 | Must | Password storage and reset | /auth/password-reset/*, /auth/change-password | /reset-password, /account | test_platform, test_hardening | done | Argon2 hashes; in production the reset token is only e-mailed (security finding S-01 fixed) |
| FR-AUTH-003 | Must | Account activation and deactivation | PATCH /users/{id} is_active | /users | test_platform | done |  |
| FR-AUTH-004 | Must | Roles and permissions | /roles, PATCH /roles/{id}/permissions | /users (Roles tab) | test_platform | done | 12 SRS roles + bootstrap SUPER_ADMIN (installation only) |
| FR-AUTH-005 | Must | Branch-level restrictions | branch_scope() on borrowers/documents | all lists | test_borrowers_documents | done | Out-of-branch records return 404 (AT-AUTH-01); TC-AUTH-002 says 403 - 404 chosen to avoid revealing existence |
| FR-AUTH-006 | Must | Approval limits and delegation | users.approval_limit_usd/khr + action_limits, approval_delegations, services/authority.py | /approval-limits | test_phase8 | done | Phase 8: limits per action (loan approval, exception, waiver, write-off, reversal, restructure), enforced at each decision; time-bound delegation (max 90 days) created/revoked by the Owner; nobody edits their own limits |
| FR-AUTH-007 | Must | Separation of administration and finance | pending_role + approve-role/reject-role | /users banner | test_platform | done | Financial roles granted by non-Owner wait for Owner; nobody changes own role |
| FR-AUTH-008 | Must | Maker-checker enforcement | assert_not_self_approval | /products/{id} | test_products | done | Product versions and role grants; later phases reuse the helper |
| FR-AUTH-009 | Must | Session management | JWT 15 min + refresh rotation | auth-provider | test_platform | done |  |
| FR-AUTH-010 | Must | Login history and failed-login monitoring | /login-history, /login-history/alerts; lockout 5/15 min | /audit-logs (Sign-in history) | test_platform | done | Locked accounts return 423 ACCOUNT_LOCKED; admin unlock |
| FR-AUTH-011 | Should | Optional MFA | /auth/mfa/* | /account | template | done | TOTP from template |
| FR-AUTH-012 | Must | Server-side authorisation | require_permission on every route | - | all tests | done |  |
| FR-ORG-001 | Must | Company profile | /settings | /settings | template | done |  |
| FR-ORG-002 | Must | Branches | /branches | /organisation | test_platform | done |  |
| FR-ORG-003 | Must | Currencies and precision | /currencies | /organisation | test_platform | done | USD 2 dp, KHR 0 dp |
| FR-ORG-004 | Must | Exchange rates | /exchange-rates (insert-only, effective date) | /organisation | test_platform | done | Rates are never edited |
| FR-ORG-005 | Must | Business-day calendars | /holiday-calendars, confirm-year | /organisation | test_engine, test_products | done | Unconfirmed year -> HOLIDAY_CALENDAR_MISSING warning |
| FR-ORG-006 | Must | Document numbering | next_document_number | /settings | template | done | Customer code C-00001 |
| FR-ORG-007 | Must | Cambodian addresses | borrower address JSON | /borrowers | test_borrowers_documents | done | Province / district / commune / village / street / house |
| FR-ORG-008 | Must | Localisation | message_km on errors | tr() + km.json | - | done | DD/MM/YYYY, Asia/Phnom_Penh |
| FR-ORG-009 | Should | Feature modules | /feature-modules | /organisation | test_platform | done | Owner (settings approve) only |
| FR-DSH-001 | Should | Management dashboard | GET /dashboard/summary (portfolio) | / | test_servicing_p5 AT-DSH-01 | done | Same formulas as RPT-01/16/17; currency switch; definitions shown |
| FR-DSH-002 | Should | Loan officer dashboard | services/dashboards.officer, GET /dashboard/summary role_panel | / | test_phase8 | done | Phase 8: my borrowers, applications in progress, needing documents, awaiting decision, follow-ups due, loans requiring review; each with a definition |
| FR-DSH-003 | Should | Collection dashboard | GET /dashboard/summary (my_cases), /collections/summary | /, /collections | test_servicing_p5 | done | COLLOFF sees 'My overdue accounts' |
| FR-DSH-004 | Should | Cashier dashboard | services/dashboards.cashier, role_panel | / | test_phase8 | done | Phase 8: disbursed and collected today (never labelled income), cash receipts/payments, open sessions, pending cash reconciliation |
| FR-DSH-005 | Must | Defined metrics | portfolio.definitions | / Definitions | test_servicing_p5 AT-DSH-01 | done | PAR30 on dashboard equals RPT-17 |
| FR-DSH-006 | Must | No misleading measures | as_of + currency per KPI; no cross-currency sums | / | test_servicing_p5 | done | USD and KHR never added together |
| FR-BOR-001 | Must | Individual borrower registration | POST /borrowers | /borrowers | test_borrowers_documents | done |  |
| FR-BOR-002 | Must | Business borrower registration | POST /borrowers (BUSINESS) | /borrowers | test_borrowers_documents | done | Representative required |
| FR-BOR-003 | Must | Customer code generation | next_document_number | - | test_borrowers_documents | done |  |
| FR-BOR-004 | Must | Identification information | Fernet-encrypted ID + HMAC hash | /borrowers/{id} | test_borrowers_documents | done |  |
| FR-BOR-005 | Must | Employment, income and liabilities | /borrowers/{id}/incomes, /liabilities | /borrowers/{id} | test_borrowers_documents | done |  |
| FR-BOR-006 | Should | Emergency contacts and representatives | /borrowers/{id}/contacts | /borrowers/{id} | test_borrowers_documents | done |  |
| FR-BOR-007 | Must | Borrower documents and photographs | /documents upload, signed links | /borrowers/{id}, /documents | test_borrowers_documents | done | Malware scan is a stub hook (EICAR signature) |
| FR-BOR-008 | Must | Duplicate detection | /borrowers/check-duplicates, duplicate-review | /borrowers | test_borrowers_documents | done | Never merged; Branch Manager confirms |
| FR-BOR-009 | Must | Borrower search | GET /borrowers?q=&id_number= | /borrowers | test_borrowers_documents | done | Exact ID search needs borrowers update |
| FR-BOR-010 | Must | Borrower status | /borrowers/{id}/status | /borrowers/{id} | test_borrowers_documents | done | Blacklisting needs borrowers approve + reason |
| FR-BOR-011 | Must | History views | /borrowers/{id}/history | /borrowers/{id} History | test_borrowers_documents, test_phase8 | done | Change timeline plus loans, repayments and credit assessments (phase 8 filled the lists, which had stayed empty) |
| FR-BOR-012 | Should | Notes, complaints and disputes | /borrowers/{id}/notes | /borrowers/{id} | test_borrowers_documents | done |  |
| FR-BOR-013 | Must | Sensitive data controls | masking + /identification (VIEW_SENSITIVE audited) | /borrowers/{id} | test_borrowers_documents | done |  |
| FR-PRD-001 | Must | Product definition | /loan-products | /products | test_products | done |  |
| FR-PRD-002 | Must | Limits and currencies | version.limits | /products/{id} | test_products | done |  |
| FR-PRD-003 | Must | Interest settings | version interest fields | /products/{id} | test_products | done |  |
| FR-PRD-004 | Must | Repayment settings | frequencies/amortisations/grace | /products/{id} | test_products | done | UNSUPPORTED_METHOD_COMBINATION validated |
| FR-PRD-005 | Must | Fees and late charges | fees/penalty JSON | /products/{id} | test_products | done | Charging happens in phase 3+ |
| FR-PRD-006 | Must | Collateral, guarantor and eligibility | collateral/guarantor/eligibility JSON | /products/{id} | test_products | done | Enforced at application (phase 3) |
| FR-PRD-007 | Must | Approval authority and documents | approval_matrix, required_documents | /products/{id} | test_products | done |  |
| FR-PRD-008 | Must | Early repayment, rescheduling and delinquency rules | early_repayment/rescheduling/delinquency JSON | /products/{id} | test_products | done |  |
| FR-PRD-009 | Must | Versioning and approval | submit/approve/reject/withdraw/revise | /products/{id} | test_products | done | Approver differs from maker and submitter |
| FR-PRD-010 | Must | No change to existing loans | VERSION_IMMUTABLE once approved | - | test_products, test_origination | done | Applications bind the version in force at submit |
| FR-PRD-011 | Should | Test schedule preview | /loan-products/{id}/versions/{vid}/preview | /products/{id} | test_products | done |  |
| FR-APP-001 | Must | Create application | POST /loan-applications | /applications (New application) | test_origination | done | Product version in force on the submit date is bound to the application |
| FR-APP-002 | Must | Income, expense and debt capture | application income/expense/installment fields | /applications/{id} | test_origination | done |  |
| FR-APP-003 | Must | Collateral and guarantor information | /loan-applications/{id}/collateral, /guarantors | /applications/{id} (Security tab) | test_origination | done |  |
| FR-APP-004 | Must | Supporting documents and missing-document tracking | request-documents, documents-provided, waive-document | /applications/{id} (Documents tab) | test_origination AT-APP-02 | done | Checklist from product required_documents; waiver needs reason |
| FR-APP-005 | Should | Preliminary affordability | POST /loan-applications/{id}/preview | /applications/{id} (Affordability) | test_origination | done | Preliminary only; analyst confirms DSR |
| FR-APP-006 | Must | Application reference | next_document_number APP-YYYY-NNNNN | - | test_origination | done |  |
| FR-APP-007 | Must | Submission snapshot | submit -> version snapshot | /applications/{id} (History tab) | test_origination AT-APP-01 | done | Edits after return create a new version (AT-APP-03) |
| FR-APP-008 | Must | Status workflow | action endpoints + assert_transition | /applications | test_origination | done |  |
| FR-APP-009 | Should | Comments | POST /loan-applications/{id}/comments | /applications/{id} | test_origination | done | CREDIT-only comments hidden from non-credit staff |
| FR-APP-010 | Must | Withdrawal, rejection and resubmission | withdraw, resubmit, decision REJECT | /applications/{id} | test_origination | done |  |
| FR-APP-011 | Should | Expiry | POST /loan-applications/run-expiry | - | test_origination | done | Days from settings extra.application_expiry (30/30); call from a daily scheduler (phase 4 EOD) |
| FR-APP-012 | Must | Application history | application history + audit | /applications/{id} (History tab) | test_origination | done |  |
| FR-CRA-001 | Must | Income and expense assessment | PUT /loan-applications/{id}/assessment | /applications/{id} (Assessment tab) | test_origination | done |  |
| FR-CRA-002 | Must | Existing debt and debt-service calculation | origination.affordability (DSR) | /applications/{id} | test_origination AT-CRA-03 | done | DSR = (existing + proposed installment) / income |
| FR-CRA-003 | Should | Credit history | credit_history on application detail | /applications/{id} | test_origination | partial | Internal history only; credit bureau not connected (phase 7) |
| FR-CRA-004 | Must | Configurable assessment rules and checklist | assessment checklist + rule checks -> policy exceptions | /applications/{id} | test_origination | done |  |
| FR-CRA-005 | Should | Risk classification | risk_grade A-E | /applications/{id} | test_origination | done |  |
| FR-CRA-006 | Must | Analyst recommendation | assessment/submit | /applications/{id} | test_origination | done |  |
| FR-CRA-007 | Must | Approval decisions within limits | POST /loan-applications/{id}/decision | /approvals, /applications/{id} | test_origination AT-CRA-01 | done | User approval_limit_usd/khr enforced |
| FR-CRA-008 | Must | Multi-level approval | product approval_matrix levels | /approvals | test_origination | done | Over-limit amounts move to the next level |
| FR-CRA-009 | Must | Conditions | conditions + /conditions/{id}/fulfil | /applications/{id} | test_origination | done | PRE_DISBURSEMENT conditions block disbursement (phase 4) |
| FR-CRA-010 | Must | Exception approval | /policy-exceptions, justify, decide | /approvals (Exceptions tab) | test_origination | done | Open exceptions block approval |
| FR-CRA-011 | Must | Maker-checker | assert_not_self_approval | - | test_origination AT-CRA-02 | done | Analyst cannot approve own assessment |
| FR-CRA-012 | Must | Decision record | decision record | /applications/{id} (Decision tab) | test_origination | done |  |
| FR-AGR-001 | Must | Document types | POST /loans/{id}/documents | /loans/{id} | test_origination | done | 6 generated types |
| FR-AGR-002 | Must | Bilingual templates | /document-templates maker-checker | /templates | test_origination | done | EN / KM / bilingual; fpdf2 + HarfBuzz Khmer shaping |
| FR-AGR-003 | Must | Required content | services/agreements.py | - | test_origination AT-AGR-01 | done | Key terms, schedule and signature blocks added automatically |
| FR-AGR-004 | Must | Executed version preservation | execute stores executed copy + sha256 | /loans/{id} | test_origination AT-AGR-02 | done |  |
| FR-AGR-005 | Must | Signing and acknowledgement | POST /loans/{id}/documents/{doc}/execute | /loans/{id} (Record signing) | test_origination | done | Wet ink upload or electronic acknowledgement |
| FR-AGR-006 | Must | Accept terms action | POST /loans/{id}/accept-terms | /loans/{id} | test_origination | done | Needs an executed agreement; agreement then locked |
| FR-AGR-007 | Should | Document regeneration | regenerate -> earlier version SUPERSEDED | /loans/{id} | test_origination | done | DOCUMENT_OUTDATED if terms changed |
| FR-CLT-001 | Must | Collateral registration | POST /collateral | /collateral | test_origination | done | Identifier unique per type |
| FR-CLT-002 | Must | Ownership verification | POST /collateral/{id}/verify | /collateral/{id} | test_origination | done |  |
| FR-CLT-003 | Must | Valuation and revaluation | POST /collateral/{id}/valuations | /collateral/{id} | test_origination | done | Future valuation dates rejected |
| FR-CLT-004 | Must | Loan linkage and coverage | /loan-applications/{id}/collateral; coverage | /applications/{id}, /collateral/{id} | test_origination AT-CLT-02 | done | COLLATERAL_ALREADY_PLEDGED unless cross-collateral approved |
| FR-CLT-005 | Must | Custody and movements | POST /collateral/{id}/movements | /collateral/{id} | test_origination | done |  |
| FR-CLT-006 | Must | Release control | release-request, release-authorise, release | /collateral/{id} | test_origination AT-CLT-01 | done | Requester differs from authoriser; blocked while obligations outstanding |
| FR-CLT-007 | Should | Substitution and reuse | substitute, cross-collateral | /collateral/{id} | test_origination | done |  |
| FR-CLT-008 | Must | Collateral history | asset history + audit | /collateral/{id} | test_origination | done |  |
| FR-CLT-009 | Must | Guarantors | /guarantors, /loan-applications/{id}/guarantors | /collateral (Guarantors tab) | test_origination | done | ID number encrypted and masked |
| FR-CLT-010 | Should | Guarantee release | POST /guarantee-links/{id}/release | /collateral (Guarantors tab) | test_origination | done |  |
| FR-DISB-001 | Must | Disbursement request | POST /loans/{id}/disbursements (Idempotency-Key) | /loans/{id} Disbursement tab | test_servicing | done | Full principal only; value date between approval and today |
| FR-DISB-002 | Must | Pre-disbursement checks | GET /loans/{id}/disbursement-checks | /loans/{id} Disbursement tab | test_servicing | done | Terms, executed agreement, conditions, collateral, guarantors, commitment |
| FR-DISB-003 | Must | Disbursement authorisation | /disbursements/{id}/authorise | /disbursements | test_servicing | done | Requester cannot authorise (SoD) |
| FR-DISB-004 | Must | Cash and bank transfer methods | /execute, /confirm | /disbursements | test_servicing | done | Cash needs an open cashier session with enough cash; bank transfer goes TRANSFER_PENDING then confirm |
| FR-DISB-005 | Must | Atomic confirmation | /disbursements/{id}/confirm | /disbursements | test_servicing | done | Ledger, balances, journal and loan activation in one transaction |
| FR-DISB-006 | Must | Fees deducted from proceeds | fee_lines() | request form shows fees and net | test_servicing | done | AT-DISB-04: DEDUCTED fees reduce net proceeds and post to fee income |
| FR-DISB-007 | Must | Duplicate and over-limit prevention | EXCEEDS_COMMITMENT, idempotent confirm | - | test_servicing | done | AT-DISB-01, AT-DISB-02 |
| FR-DISB-008 | Could | Partial disbursement | product version `disbursement.tranches_allowed/max_tranches`; POST /loans/{id}/disbursements (partial amount), lifecycle.apply_tranche | product form, disbursement panel | test_phase9 tranches | done | Phase 9: tranches only before the first repayment (SCHEDULE_LOCKED); each later tranche re-amortises the outstanding principal on the same due dates (system modification TRANCHE); later tranches use the original agreement; reversal refused once more than one tranche is confirmed |
| FR-DISB-009 | Must | Failure handling | /disbursements/{id}/fail | /disbursements | test_servicing | done | AT-DISB-03: no balance or journal created |
| FR-DISB-010 | Must | Controlled reversal | /reversal-request, /reverse | /disbursements | test_servicing | done | Second user approves; blocked once repayments exist; loan returns to PENDING_DISBURSEMENT |
| FR-DISB-011 | Must | Schedule anchoring | activate() re-anchors schedule | /loans/{id} schedule | test_servicing | done | First due date recomputed from the actual value date |
| FR-CALC-001 | Must | Supported methods | engine.generate_schedule | /calculator | test_engine E1-E14 | done |  |
| FR-CALC-002 | Must | Amortisation types | engine | /calculator | test_engine | done |  |
| FR-CALC-003 | Must | Frequencies | engine | /calculator | test_engine | done |  |
| FR-CALC-004 | Must | Day-count conventions | engine | /calculator | test_engine | done | 30/360, ACT/365, ACT/366, ACT/ACT |
| FR-CALC-005 | Must | Date generation | engine + BusinessCalendar | /calculator | test_engine | done | Month-end first due date anchors to month-end (E7/E8) |
| FR-CALC-006 | Must | Grace periods | engine | /calculator | test_engine | done |  |
| FR-CALC-007 | Must | Decimal arithmetic and rounding | Fraction/Decimal, ROUND_HALF_UP | /calculator | test_engine | done | KHR rounding increment |
| FR-CALC-008 | Must | Irregular first period | engine | /calculator | test_engine | done |  |
| FR-CALC-009 | Must | Schedule versioning | schedule_version on loan_installments; new_version() | /loans/{id} Schedule versions | test_servicing_p5 AT-RST-02, prepayment | done | Every change writes a new version; old rows kept |
| FR-CALC-010 | Must | No silent regeneration | schedules change only via prepayment / settlement / approved modification | - | test_servicing_p5 | done | SCHEDULE_CHANGED on reversal before the current version; product changes never touch loans |
| FR-CALC-011 | Must | Separation from posting | engine is pure; no posting | - | test_engine | done |  |
| FR-CALC-012 | Must | Schedule preview API | POST /calculations/schedule-preview | /calculator | test_engine | done |  |
| FR-CALC-013 | Could | Variable rate changes | rate_indexes, rate_index_values; /rate-indexes, /rate-index-values/{id}/preview, approve, reject; repricing.apply_due at end of day | /rate-indexes | test_phase9 repricing | done | Phase 9: new rate = index + margin within product min/max; prospective only (RATE_CHANGE_NOT_PROSPECTIVE); maker-checker; same due dates, accrued interest at the old rate carried; loans with an open modification are skipped and reported |
| FR-CALC-014 | Must | Validation suite | - | - | test_engine (E1-E14, AT-CALC-01..03) | done |  |
| FR-PAY-001 | Must | Record repayment | POST /loans/{id}/repayments (Idempotency-Key) | /repayments, /loans/{id} | test_servicing | done |  |
| FR-PAY-002 | Must | Outstanding display | GET /loans/{id}/servicing, /repayments/preview | Record repayment dialog | test_servicing | done | Total due on value date and allocation preview |
| FR-PAY-003 | Must | Configurable waterfall | loan_balances.waterfall (default PENALTY>FEE>INTEREST>PRINCIPAL) | - | test_servicing | done | AT-PAY-01; per-loan order stored on the balance record |
| FR-PAY-004 | Must | Component allocations | repayment_allocations | allocation view | test_servicing | done |  |
| FR-PAY-005 | Must | Partial and advance payments | allocate(), apply_unapplied(), lifecycle.advance_to_principal | product form: Payment in advance | test_servicing, test_phase8 | done | Product rule waterfall.advance: HOLD_UNAPPLIED (default, applied as amounts fall due) or PREPAY_PRINCIPAL (excess prepays principal; REDUCE_TERM or REDUCE_INSTALLMENT) |
| FR-PAY-006 | Must | Unapplied and excess payments | unapplied component, UAP internal repayments | balances, receipt | test_servicing | done | AT-PAY-02 |
| FR-PAY-007 | Must | Receipts | GET /repayments/{id}/receipt | print button | test_servicing | done | Bilingual PDF; reprints marked COPY and logged |
| FR-PAY-008 | Must | Duplicate prevention | Idempotency-Key, DUPLICATE_REFERENCE | - | test_servicing | done |  |
| FR-PAY-009 | Must | Backdated payments | /loans/{id}/backdate-approvals | /loans/{id} servicing tab | test_servicing | done | Window from settings (default 3 days); manager approval valid until end of next day |
| FR-PAY-010 | Must | Payment reversal | /repayments/{id}/reversal-requests, /reversal-requests/{id}/approve | /repayments (Reversal requests tab) | test_servicing | done | AT-PAY-04; later payments re-allocated in value-date order |
| FR-PAY-011 | Should | Refunds | POST /loans/{id}/refunds, /refunds/{id}/approve/reject/pay | /loans/{id} Settlement tab, /collections Refunds | test_servicing_p5 refund | done | Refund of unapplied credit only; maker-checker; cash from open session |
| FR-PAY-012 | Must | Concurrency control | per-loan lock + SELECT FOR UPDATE | - | test_servicing | done | AT-PAY-03 |
| FR-PAY-013 | Must | Daily collection reconciliation | /cashier-sessions (open, close, review) | /cashier | test_servicing | done | Variance needs supervisor review and posts to cash over/short |
| FR-LOAN-001 | Must | Loan account creation | activate() on confirm | /loans/{id} | test_servicing | done | Account created at approval (phase 3), activated on disbursement |
| FR-LOAN-002 | Must | Loan account number | L- numbering | /loans | test_servicing | done |  |
| FR-LOAN-003 | Must | Transaction ledger | loan_transactions (append-only), GET /loans/{id}/transactions | /loans/{id} Ledger tab | test_servicing | done | Corrections are reversing rows |
| FR-LOAN-004 | Must | Separate balance components | loan_balances components | /loans/{id} servicing tab | test_servicing | done |  |
| FR-LOAN-005 | Must | Interest states | INTEREST_ACCRUED vs INTEREST_DUE | /loans/{id} servicing tab | test_servicing | done | EOD accrues; billing moves accrued to due |
| FR-LOAN-006 | Must | As-of-date balances | GET /loans/{id}/balances?as_of | As-of date on servicing tab | test_servicing | done | AT-LOAN-01/02: rebuilt from ledger, not the cache |
| FR-LOAN-007 | Must | Daily snapshots | loan_balance_snapshots (EOD) | - | test_servicing | done |  |
| FR-LOAN-008 | Must | Loan status management | LOAN_TRANSITIONS + status history | /loans/{id} History | test_servicing, test_servicing_p5 | done | Full lifecycle incl. arrears (DPD), CLOSED_PAID, CLOSED_EARLY_SETTLEMENT, WRITTEN_OFF and reopening by approved correction (phase 5/7) |
| FR-LOAN-009 | Must | Closed loan protection | LOAN_CLOSED guard, closed-loan reopening only via approved reversal | /loans/{id} | test_servicing_p5 | done | Closure and reopening workflow delivered in phase 5 |
| FR-LOAN-010 | Must | Reconciliation | svc.reconcile(), GET /accounting/reconciliation | /accounting Reconciliation | test_servicing | done | AT-LOAN-03: subledger vs GL control accounts and cache vs ledger |
| FR-LOAN-011 | Must | Loan statement | GET /loans/{id}/statement?format=json/pdf; RPT-10 | /loans/{id} Statement tab | test_servicing_p5 | done | Period statement from the loan ledger; PDF print audited |
| FR-COLL-001 | Must | Missed installment detection | EOD bill_due + refresh_case | /collections | test_servicing_p5 AT-COLL-01 | done | Case opens when DPD > 0 |
| FR-COLL-002 | Must | Days-past-due calculation | svc.dpd(tolerance) | /loans/{id} Collections tab | test_servicing_p5 AT-COLL-01/02 | done | Oldest installment with unpaid P+I above settings tolerance; reversal reopens DPD |
| FR-COLL-003 | Must | Configurable buckets | settings.extra.collections.buckets | /collections Overview | test_servicing_p5 | done | Default CURRENT, 1-30, 31-60, 61-90, >90 |
| FR-COLL-004 | Must | Collection assignment | auto-assign least-loaded COLLOFF; POST /collections/cases/{id}/assign | /collections Overdue accounts | test_servicing_p5 | done | COLLOFF sees only assigned cases |
| FR-COLL-005 | Must | Contact history and notes | POST /loans/{id}/collection-contacts | /loans/{id} Collections tab | test_servicing_p5 safeguards | done |  |
| FR-COLL-006 | Must | Promises to pay | POST /loans/{id}/promises; EOD evaluate_promises | /loans/{id} Collections tab | test_servicing_p5 safeguards | done | KEPT / PARTLY_KEPT / BROKEN at promised date |
| FR-COLL-007 | Should | Follow-ups and escalation | next_follow_up, escalation_days [30,60,90] | /collections | test_servicing_p5 | done | Follow-ups due raise notifications at EOD |
| FR-COLL-008 | Should | Reminders and overdue notices | comms.reminders (DUE_REMINDER, OVERDUE_NOTICE) | /communications | test_servicing_p5 AT-NTF-01 | done |  |
| FR-COLL-009 | Must | Lawful collection safeguards | CONTACT_OUTSIDE_HOURS, CONTACT_LIMIT_REACHED, THIRD_PARTY_CONSENT_REQUIRED | /loans/{id} Collections tab | test_servicing_p5 safeguards | done | Hours 7-20 Asia/Phnom_Penh, max 3/day; override needs collections:A and is flagged |
| FR-COLL-010 | Must | PAR calculation | coll.par(); /collections/summary; RPT-17 | /collections, /reports | test_servicing_p5 AT-COLL-03 | done | Written-off excluded |
| FR-COLL-011 | Must | Collection reports | RPT-12..20 | /reports | test_servicing_p5 | done |  |
| FR-RST-001 | Must | Modification request | POST /loans/{id}/modifications | /loans/{id} Rescheduling tab | test_servicing_p5 AT-RST-01 | done |  |
| FR-RST-002 | Must | Revised terms and schedule | lc.modification_rows; product rescheduling rules | /loans/{id} Rescheduling tab | test_servicing_p5 AT-RST-01 | done | Rule breaches become policy exceptions needing exceptions:A |
| FR-RST-003 | Must | Before-and-after comparison | comparison before/after | modification dialog | test_servicing_p5 AT-RST-01 | done |  |
| FR-RST-004 | Must | Approval workflow | /modifications/{id}/approve/reject/cancel | /collections Rescheduling | test_servicing_p5 | done | Approval limit and self-approval checks |
| FR-RST-005 | Must | Borrower agreement | /modifications/{id}/accept, /agreement (PDF) | modification dialog | test_servicing_p5 | done |  |
| FR-RST-006 | Must | Execution and history | execute_modification (new schedule version, terms_version+1) | /loans/{id} Schedule versions | test_servicing_p5 AT-RST-02 | done | Executed at accept or by EOD on the effective date; old rows kept |
| FR-RST-007 | Must | Overdue amounts treatment | overdue_treatment KEEP_DUE / SPREAD / CAPITALISE | request dialog | test_servicing_p5 AT-RST-01, test_phase9 capitalisation | done | Phase 9: CAPITALISE only for RESTRUCTURE and only when the Owner switches on feature `capitalisation` after V-01/V-09 (else CAPITALISATION_NOT_VERIFIED); journal CAPITALISATION Dr loan principal / Cr interest receivable; suspended interest capitalised is released on closure |
| FR-RST-008 | Must | Restructured flags and counters | Loan modification count; RPT-08 | /reports RPT-08 | test_servicing_p5 | done |  |
| FR-RST-009 | Could | Refinancing | loan_applications.refinances_loan_id; disbursements.refinance_loan_id/payoff_amount; services/refinancing.py | application form, disbursement panel | test_phase9 refinancing | done | Phase 9: a new application names the active loan (same borrower, currency, one open application); feature `refinancing` must be on; full principal, value date today; payoff via 2190 Refinancing clearing nets to zero; old loan CLOSED_EARLY_SETTLEMENT; refinancing disbursements cannot be reversed |
| FR-RST-010 | Must | DPD after modification | dpd_before kept; DPD recomputed on the new schedule | - | test_servicing_p5 AT-RST-02 | done | Rescheduling does not erase DPD history |
| FR-CLS-001 | Must | Settlement quotation | GET /loans/{id}/settlement-quote, POST settlement-quotes, PDF | /loans/{id} Settlement tab | test_servicing_p5 AT-CLS-01 | done | Quote valid on its date only (QUOTE_OUTDATED) |
| FR-CLS-002 | Must | Interest treatment options | treatment ACCRUED_TO_DATE / FULL_PERIOD | /loans/{id} Settlement tab | test_servicing_p5 AT-CLS-01 | done |  |
| FR-CLS-003 | Must | Early repayment fees | early_settlement fee_pct from product | quote lines | test_servicing_p5 AT-CLS-01 | done |  |
| FR-CLS-004 | Must | Partial early repayment | POST /loans/{id}/prepayments(/preview) | Partial prepayment dialog | test_servicing_p5 prepayment | done | REDUCE_TERM / REDUCE_INSTALLMENT; new schedule version |
| FR-CLS-005 | Must | Full settlement and closure | POST /settlement-quotes/{id}/settle; auto_close | /loans/{id} Settlement tab | test_servicing_p5 AT-CLS-01/02 | done | Status CLOSED_EARLY_SETTLEMENT or CLOSED_PAID |
| FR-CLS-006 | Must | Collateral and guarantee release | lc.release_security | /collateral | test_servicing_p5 AT-CLS-02 | done | Collateral to RELEASE_AUTHORISED; guarantees released |
| FR-CLS-007 | Must | Closure with outstanding obligations prevented | OUTSTANDING_OBLIGATIONS | Close loan button | test_servicing_p5 AT-CLS-02 | done |  |
| FR-CLS-008 | Must | Post-closure restriction and reopening | reopen_if_owing on reversal | - | test_servicing_p5 AT-CLS-01 | done | Closed loans accept no repayments; a reversal reopens to ACTIVE (audited) |
| FR-CLS-009 | Must | History retention | history kept; closure letter PDF | /loans/{id} | test_servicing_p5 | done |  |
| FR-PEN-001 | Must | Late-payment fees | charges.recalc_penalties (late_fee) | /loans/{id} Fees tab | test_servicing_p5 AT-PEN-01 | done | From loan terms snapshot |
| FR-PEN-002 | Must | Penalty interest | daily penalty on overdue base | /loans/{id} Fees tab | test_servicing_p5 AT-PEN-01 | done | Σ daily base × rate, rounded once |
| FR-PEN-003 | Must | Percentage charges and caps | cap_pct_installment | - | test_servicing_p5 | done |  |
| FR-PEN-004 | Must | Grace periods | grace_days | - | test_servicing_p5 AT-PEN-01 | done |  |
| FR-PEN-005 | Must | Versioned rules, no retroactivity | rule from loan.terms_snapshot | - | test_servicing_p5 | done | Product changes do not touch existing loans |
| FR-PEN-006 | Must | Posting and review | PenaltyCharge + journals; POST /charges/recalculate | /loans/{id} Fees tab | test_servicing_p5 | done |  |
| FR-PEN-007 | Must | Waivers | POST /loans/{id}/waivers, /waivers/{id}/approve/reject | /loans/{id} Fees tab, /collections Waivers | test_servicing_p5 AT-PEN-02 | done | Role limits in settings (BRMGR $100, OWNER unlimited); WAIVER_EXCEEDS_UNPAID |
| FR-PEN-008 | Must | Reversals and recalculation | recalc on backdated payment and reversal | - | test_servicing_p5 AT-PEN-03 | done |  |
| FR-PEN-009 | Must | Fee recognition settings | settings.extra.recognition, services/recognition.py | /provisioning Recognition settings | test_phase8 | done | Per fee code: when charged, when collected (via suspense) or deferred over the term (upfront fees, straight line by EOD). Accountant confirms (V-10) |
| FR-ACC-001 | Must | Chart of accounts | /accounting/accounts | /accounting Chart of accounts | test_servicing | done | Seeded chart 1000-9000 |
| FR-ACC-002 | Must | Account mappings | /accounting/mappings | /accounting Chart of accounts | test_servicing | done | Default plus product/branch overrides |
| FR-ACC-003 | Must | Automatic postings | post_journal() from disbursement, repayment, accrual, billing, reversal, variance | /accounting Journals | test_servicing | done |  |
| FR-ACC-004 | Must | Atomic posting | same DB transaction as the event | - | test_servicing | done | AT-ACC-01: missing mapping rolls back the payment (ACCOUNT_MAPPING_MISSING) |
| FR-ACC-005 | Must | Balanced and immutable journals | UNBALANCED_JOURNAL; reversal only | - | test_servicing | done | AT-ACC-02 |
| FR-ACC-006 | Must | Contract vs recognition separation | loan ledger vs journals; accrual suspension | /provisioning Recognition settings | test_servicing, test_phase8 | done | Phase 8: interest/fees/penalties go to suspense once DPD reaches the configured threshold (optional reversal of recognised accruals); released to income on collection; contract balances unchanged |
| FR-ACC-007 | Must | Interest accrual | EOD accrue() | /accounting End of day | test_servicing | done | Pro-rata daily accrual per unbilled installment |
| FR-ACC-008 | Should | Impairment and allowance | provision_policies (maker-checker, prospective), provision_runs (Dr 5000 / Cr 1190 delta), write-off against allowance | /provisioning, RPT-38 | test_phase7, test_phase8 | done | Phase 8: classes by DPD with configurable rates, restructured minimum class; the seeded rates are illustrative until V-09 is answered |
| FR-ACC-009 | Must | Manual journals | POST /accounting/journals + approve/reject/reverse | /accounting Journals | test_servicing | done | Maker-checker; idempotent |
| FR-ACC-010 | Must | Cash and bank | cashier sessions; bank_statements, auto/manual matching, adjustment journals | /cashier, /bank-reconciliation | test_servicing, test_phase8 | done | Phase 8: CSV import, auto-match (amount, ±3 days, reference), manual match, bank-only items via approved manual journal, completion only at zero difference |
| FR-ACC-011 | Must | Reports | /accounting/trial-balance; RPT-21..25 | /accounting, /reports | test_servicing, test_servicing_p5 | done | Income statement RPT-24 and balance sheet RPT-25 added |
| FR-ACC-012 | Must | Period close | /accounting/periods/{code}/close, /reopen | /accounting Periods | test_servicing | done | Close checks: period ended, EOD complete, no pending manual journals, reconciled |
| FR-ACC-013 | Must | Subledger reconciliation | GET /accounting/reconciliation (also run by EOD) | /accounting Reconciliation | test_servicing | done | AT-ACC-03 |
| FR-ACC-014 | Should | External export | GET /accounting/journals/export (CSV) | /accounting Journals Export CSV | - | done | Balanced journal lines per date range |
| FR-RPT-001 | Must | Portfolio reports | RPT-01..11 | /reports | test_servicing_p5 | done |  |
| FR-RPT-002 | Must | Collection reports | RPT-12..20 | /reports | test_servicing_p5 | done |  |
| FR-RPT-003 | Must | Financial reports | RPT-21..30 | /reports | test_servicing_p5 AT-RPT-01, test_phase7 | done | RPT-30 lists executed write-offs and recoveries (phase 7) |
| FR-RPT-004 | Must | Credit and risk reports | RPT-15, 17, 20, 38 | /reports | test_servicing_p5, test_phase8 | partial | RPT-38 classification and provision added in phase 8; credit-bureau reports remain out of scope |
| FR-RPT-005 | Must | Report definitions | ReportDef: description, params, as-of, generated_at | /reports | test_servicing_p5 | done |  |
| FR-RPT-006 | Must | Exports | GET /reports/{code}/export csv/xlsx/pdf | /reports | test_servicing_p5 export rules | done | Exports audited as EXPORT_REPORT |
| FR-RPT-007 | Must | Regulatory reporting disclaimer | LABEL on every result and export | /reports | test_servicing_p5 | done |  |
| FR-RPT-008 | Must | Export control | EXPORT_NOT_PERMITTED for personal data without borrowers:E | /reports | test_servicing_p5 export rules | done |  |
| FR-NTF-001 | Should | Borrower reminders | comms.reminders at EOD | /communications | test_servicing_p5 AT-NTF-01 | done |  |
| FR-NTF-002 | Must | Internal alerts | notify() for waivers, assignment, follow-ups, failures | /notifications | test_servicing_p5 | done |  |
| FR-NTF-003 | Must | Channels | EMAIL / SMS; providers in settings | /communications | test_servicing_p5 AT-NTF-01 | partial | SMTP and test providers; no SMS gateway configured (messages BLOCKED until one is) |
| FR-NTF-004 | Must | Bilingual templates | MessageTemplate EN/KM | /communications Templates | test_servicing_p5 | done |  |
| FR-NTF-005 | Must | Consent and preferences | GET/PUT /borrowers/{id}/consent | /borrowers/{id} Consent tab | test_servicing_p5 | done | Mandatory notices sent without marketing consent |
| FR-NTF-006 | Must | Delivery status and retries | retry 1/5/15 min, FAILED + alert; /communications/{id}/retry | /communications | test_servicing_p5 AT-NTF-01 | done |  |
| FR-NTF-007 | Must | Communication history | GET /communications | /communications, borrower Consent tab | test_servicing_p5 | done |  |
| FR-FIL-001 | Must | Document categories | DocumentCategory; POST /documents | /documents | test_borrowers_documents::test_fil_upload_validation_versions_and_signed_link | done | Built in phase 1 |
| FR-FIL-002 | Must | Metadata and versions | document versions + metadata | /documents | test_borrowers_documents::test_fil_upload_validation_versions_and_signed_link | done |  |
| FR-FIL-003 | Must | Permissions and signed URLs | GET /documents/{id}/link (5-minute signed token), /documents/files/{token} | /documents | test_borrowers_documents::test_fil_upload_validation_versions_and_signed_link | done |  |
| FR-FIL-004 | Must | Validation and scanning | MAX_BYTES 10 MB, type allow-list, EICAR scan | /documents | test_borrowers_documents::test_fil_upload_validation_versions_and_signed_link | done |  |
| FR-FIL-005 | Must | Access logs | document access log | /documents | test_borrowers_documents::test_fil_upload_validation_versions_and_signed_link | done |  |
| FR-FIL-006 | Should | Retention | retention_until, legal hold, retention disposal | /documents Retention | test_borrowers_documents, test_phase7 | done | Phase 7: daily notice of documents due, disposal destroys the file and keeps the record; legal hold blocks it |
| FR-AUD-001 | Must | Audited actions | record_audit_log on every write | /audit-logs | all tests | done |  |
| FR-AUD-002 | Must | Audit fields | user, role, IP, endpoint, before/after, reason | /audit-logs | test_platform | done |  |
| FR-AUD-003 | Must | Tamper protection | hash chain + DB triggers; /audit-logs/verify | /audit-logs | test_platform | done | Append-only enforced in SQLite and Postgres |
| FR-AUD-004 | Must | Sensitive data exclusion | masked snapshots | - | test_borrowers_documents | done |  |
| FR-AUD-005 | Must | Audit search and export | /audit-logs filters + /export (xlsx) | /audit-logs | test_platform | done | Exports are audited |
| FR-AUD-006 | Should | Control exception report | /login-history/alerts; RPT-42 | /audit-logs, /reports RPT-42 | test_platform, test_servicing_p5 | done |  |
| FR-PWN-001 | Could | Item inspection | POST/GET /pawn/inspections; /valuation (BRMGR, not the inspector); /reject | /pawn Inspections | test_phase7::test_pawn_module_off_by_default_ticket_and_at_pwn_01_redemption | done | Phase 7. Items become collateral_assets (JEWELLERY, ELECTRONICS, MOTORCYCLE, VEHICLE, EQUIPMENT, OTHER); photos are document ids; COLLATERAL_IN_USE for an item already pledged |
| FR-PWN-002 | Could | Pawn ticket | POST /pawn/tickets; GET /pawn/tickets/{id}/ticket.pdf?lang=en|km | /pawn Inspections -> Issue ticket | test_phase7::test_pawn_module_off_by_default_ticket_and_at_pwn_01_redemption | done | Phase 7. Ticket owns one loan (product PWN, C5 simple-interest bullet, ACT/365); LTV_EXCEEDED above collateral.ltv_pct (70 %); unique seal; dual control; cash paid from the cashier session |
| FR-PWN-003 | Could | Custody and storage | POST /pawn/tickets/{id}/move (two people); GET /movements; POST/GET /pawn/incidents | /pawn ticket detail, Incidents | test_phase7::test_pawn_extension_unredeemed_process_vault_count | done | Phase 7. Every movement records both custodians (DUAL_CONTROL_REQUIRED); missing/damaged items raise an incident |
| FR-PWN-004 | Could | Redemption | GET /redemption-quote; POST /pawn/tickets/{id}/redeem | /pawn ticket -> Redeem | test_phase7::test_pawn_module_off_by_default_ticket_and_at_pwn_01_redemption (AT-PWN-01) | done | Phase 7. Identity checked against the pledger or an authorised person (IDENTITY_MISMATCH); full payment settles the loan; partial release only if kept items still cover the debt at the LTV; acknowledgement recorded |
| FR-PWN-005 | Could | Extension | GET /extension-quote; POST /pawn/tickets/{id}/extend | /pawn ticket -> Renew | test_phase7::test_pawn_extension_unredeemed_process_vault_count | done | Phase 7. Renewal runs from the current maturity: interest to the end of the current period + fees + penalties + extension fee (rescheduling.extension_fee_pct) paid now; new schedule version; EXTENSION_LIMIT (max_times); QUOTE_OUTDATED |
| FR-PWN-006 | Could | Unredeemed items | POST /notice, /dispose; /pawn/disposals/{id}/approve|reject|sale | /pawn ticket, Disposals | test_phase7::test_pawn_extension_unredeemed_process_vault_count | done | Phase 7. BR-PWN-001: grace -> notice -> holding period -> approval (another user) -> sale; LEGAL_PROCESS_NOT_VERIFIED until settings.extra.pawn.legal_process_verified (V-item, adviser); surplus kept as unapplied credit payable to the pledger, deficit stays owed |
| FR-PWN-007 | Could | Pawn reconciliation | POST/GET /pawn/vault-counts | /pawn Vault counts | test_phase7::test_pawn_extension_unredeemed_process_vault_count | done | Phase 7. Seals counted vs open tickets: missing and unexpected seals; differences notify the Owner |

## Phase 6 — hardening and go-live (NFR and acceptance criteria)

Phase 6 delivered: MFA enforcement for privileged roles, rate limits, security headers, production configuration guard, append-only database triggers on posted money records, permission-coverage test, backup and restore verification, go-live readiness checks, legacy data migration with reconciliation and finance sign-off, synthetic portfolio simulation (AC-07), k6 Workload W1 script and local benchmark, trigram search indexes, go-live documents (docs/go-live).

| Req ID | Implementation | UI | Tests / evidence | Status | Notes |
|---|---|---|---|---|---|
| NFR-SEC-001 MFA | hardening.check_mfa_gate; MFA_REQUIRED_ROLES | /account Two-step sign-in, redirect banner | test_hardening::test_mfa_required_for_privileged_roles | done | Enforced when ENVIRONMENT=production or MFA_ENFORCED=true |
| NFR-SEC-002 server-side authorisation | require_permission on every business route | - | test_hardening::test_every_endpoint_checks_permission | done | Static walk of all routes |
| NFR-SEC-006/007 headers, rate limits | SecurityHeadersMiddleware; next.config headers; hit() limits | - | test_hardening (headers, 429) | done | Per-process limiter: mirror limits on nginx (S-06) |
| NFR-SEC-010 secure configuration | Settings.production_problems(); refuse start-up | /go-live CONFIG | test_hardening::test_production_problems_detected | done | |
| AC-05 no floats | Numeric columns only | - | test_hardening::test_no_float_columns_for_money | done | |
| AC-07 reconciliation on synthetic portfolio | services/simulation.py; scripts/simulate_portfolio.py | /go-live RECONCILIATION | test_migration::test_ac07_* (25 loans x 75 days) | partial | 40,000 x 90 run on staging pending |
| AC-08 immutable posted records | core/integrity.py triggers (SQLite + PostgreSQL); Alembic 0003 | /go-live TRIGGERS | test_hardening::test_ac08_* | done | |
| NFR-PERF-001..008 / AC-16 | loadtest/w1.js, loadtest/bench.py, pg_trgm indexes | - | LOAD_TEST_REPORT.md (local run) | partial | IRR performance defect fixed (22 s -> 0.38 s); W1 staging run pending |
| NFR-REL-002/003 / AC-18 backup and restore | services/backup.py; scripts/backup.py, restore_verify.py | /go-live Backups | test_migration::test_ac18_backup_and_restore_verify | done | WAL/PITR for RPO 15 min is server configuration (runbook) |
| §20.7 / AC-19 data migration | services/migration.py; /migration/batches (upload, post, reconciliation, sign-off) | /go-live Data migration | test_migration::test_migration_dry_run_post_reconcile_and_sign_off | done | Phase 7: Collateral and Guarantors sheets imported (pledged asset with valuation, active guarantee); DPD history not imported |
| §21.7 UAT, training, pilot, checklist | docs/go-live | - | - | partial | Documents ready; activities run by the project team |

## Phase 7 — pawn lending, write-off, payment gateway, borrower portal, backlog

| Item | Implementation | UI | Tests | Status | Notes |
|---|---|---|---|---|---|
| WF-15 write-off (FR-ACC-003, RPT-30) | services/writeoff.py; /loans/{id}/write-off, /loans/{id}/write-offs, /write-offs/{id}/approve (Owner, not the proposer, Idempotency-Key) | Loan -> Write-off and recovery; /write-offs | test_phase7::test_write_off_* | done | Criteria: DPD >= product delinquency.write_off_days (default 360); proposals below it are allowed but flagged. Allowance method by default (settings.extra.write_off.method). Memo 9000/9010 keeps the written-off amount. Recoveries are receipts of kind RECOVERY (Dr cash / Cr 4300), reversible through FR-PAY-010 |
| Scheduled end of day (§20.4) | services/scheduler.py run from housekeeping | /accounting End of day | test_phase7::test_scheduled_end_of_day | done | EOD_SCHEDULE_ENABLED, EOD_SCHEDULE_TIME (local TZ), EOD_RUN_AS, retry after EOD_RETRY_MINUTES |
| Document retention disposal | services/retention.py; GET /retention/documents, POST /retention/dispose | /documents -> Retention | test_phase7::test_retention_disposal | done | Files destroyed, record + hashes + audit kept; blocked on legal hold or an open loan (BORROWER_HAS_OPEN_LOAN); 410 DOCUMENT_DISPOSED afterwards |
| HttpOnly refresh cookie | auth.py _set_refresh_cookie (path /api/v1/auth, SameSite strict) | lib/api.ts | test_phase7::test_refresh_cookie_only_and_shared_rate_limit | done | Body refresh token only when REFRESH_TOKEN_IN_BODY=true (default off in production) |
| Shared rate-limit counters | hardening.hit_async with RATE_LIMIT_BACKEND=database (rate_limit_counters) | - | test_phase7::test_refresh_cookie_only_and_shared_rate_limit | done | Fixed-window counters shared by all API processes; purged by housekeeping |
| Migration: collateral and guarantors | services/migration.py Collateral / Guarantors sheets | /go-live Data migration | test_migration | done | Orphan rows are errors |
| Payment gateway (no SRS detail) | api/v1/gateway.py, services/gateway.py; POST /gateway/webhooks/{code} (HMAC-SHA256 over "timestamp.body", 5-minute window) | /gateway | test_phase7::test_gateway_auto_match_unmatched_queue_signature_and_replay | done | Reference = account number or customer code (one active loan); auto-post as a repayment (method = provider channel, external reference = transaction id, user GATEWAY_RUN_AS); otherwise UNMATCHED queue -> match (Idempotency-Key) or refunded; event and transaction ids accepted once; provider reversal flags the receipt for FR-PAY-010; settlement statements reconciled (missing either side, amount differences). Fees are recorded, not journalled. TEST provider + simulator outside production |
| Borrower self-service portal (no SRS detail) | api/v1/portal.py; /portal/auth/request-otp, /verify, /logout; /portal/me, /portal/loans/{id}, /statement, /portal/repayments/{id}/receipt | /portal (borrower), /borrower-portal (staff) | test_phase7::test_portal_enrol_otp_sign_in_read_only_views_and_revoke | done | Staff enrol borrowers (phone on record). 6-digit SMS code, 5 minutes, 5 tries; 10 wrong codes lock for 30 minutes; same answer for unknown phones; token type "portal" (30 min) never accepted by staff endpoints; read-only; every view audited; receipts always COPY; codes never stored in clear (dev_code returned only outside production) |
