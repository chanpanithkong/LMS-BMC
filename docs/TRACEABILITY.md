# Traceability - LMS SRS

Status: `todo` -> `partial` -> `done` (acceptance tests pass). `deferred` = optional item left out, with reason.

Summary: deferred 3, done 138, partial 11, todo 76 (of 228)

Phases 1-2 delivered: sign-in & users, organisation, audit, borrowers, documents, loan products, schedule engine.
Phase 3 delivered: loan applications, credit assessment, approvals with limits, conditions and exceptions, bilingual agreements, collateral and guarantors.
Phase 4 delivered: disbursement with fee deduction and schedule anchoring, repayments (waterfall, receipts, unapplied credit, reversals, backdating), loan ledger and balances, chart of accounts and automatic journals, cashier sessions, end of day, reconciliation.

| Req ID | Prio | Title | API | UI | Tests | Status | Notes |
|---|---|---|---|---|---|---|---|
| FR-AUTH-001 | Must | Sign in and sign out | /auth/login, /auth/logout, /auth/refresh | /login | test_platform | done |  |
| FR-AUTH-002 | Must | Password storage and reset | /auth/password-reset/*, /auth/change-password | /reset-password, /account | test_platform | done | bcrypt hashes; reset token flow from template |
| FR-AUTH-003 | Must | Account activation and deactivation | PATCH /users/{id} is_active | /users | test_platform | done |  |
| FR-AUTH-004 | Must | Roles and permissions | /roles, PATCH /roles/{id}/permissions | /users (Roles tab) | test_platform | done | 12 SRS roles + bootstrap SUPER_ADMIN (installation only) |
| FR-AUTH-005 | Must | Branch-level restrictions | branch_scope() on borrowers/documents | all lists | test_borrowers_documents | done | Out-of-branch records return 404 (AT-AUTH-01); TC-AUTH-002 says 403 - 404 chosen to avoid revealing existence |
| FR-AUTH-006 | Must | Approval limits and delegation | approval_limit_usd/khr on users | /users (Owner edits limits) | test_platform, test_origination | partial | Limits enforced at loan approval (AT-CRA-01); delegation deferred |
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
| FR-DSH-001 | Should | Management dashboard | - | - | - | todo | Later phase |
| FR-DSH-002 | Should | Loan officer dashboard | - | - | - | todo | Later phase |
| FR-DSH-003 | Should | Collection dashboard | - | - | - | todo | Later phase |
| FR-DSH-004 | Should | Cashier dashboard | - | - | - | todo | Later phase |
| FR-DSH-005 | Must | Defined metrics | - | - | - | todo | Later phase |
| FR-DSH-006 | Must | No misleading measures | - | - | - | todo | Later phase |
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
| FR-BOR-011 | Must | History views | /borrowers/{id}/history | /borrowers/{id} | test_borrowers_documents | partial | Change history done; loan/repayment history in phase 3 |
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
| FR-DISB-008 | Could | Partial disbursement | - | - | - | deferred | Could: tranches not enabled (PARTIAL_DISBURSEMENT_NOT_SUPPORTED) |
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
| FR-CALC-009 | Must | Schedule versioning | - | - | - | todo | Phase 3 (loan schedules) |
| FR-CALC-010 | Must | No silent regeneration | - | - | - | todo | Phase 3 |
| FR-CALC-011 | Must | Separation from posting | engine is pure; no posting | - | test_engine | done |  |
| FR-CALC-012 | Must | Schedule preview API | POST /calculations/schedule-preview | /calculator | test_engine | done |  |
| FR-CALC-013 | Could | Variable rate changes | - | - | - | deferred | Could; variable-rate fields stored on product only |
| FR-CALC-014 | Must | Validation suite | - | - | test_engine (E1-E14, AT-CALC-01..03) | done |  |
| FR-PAY-001 | Must | Record repayment | POST /loans/{id}/repayments (Idempotency-Key) | /repayments, /loans/{id} | test_servicing | done |  |
| FR-PAY-002 | Must | Outstanding display | GET /loans/{id}/servicing, /repayments/preview | Record repayment dialog | test_servicing | done | Total due on value date and allocation preview |
| FR-PAY-003 | Must | Configurable waterfall | loan_balances.waterfall (default PENALTY>FEE>INTEREST>PRINCIPAL) | - | test_servicing | done | AT-PAY-01; per-loan order stored on the balance record |
| FR-PAY-004 | Must | Component allocations | repayment_allocations | allocation view | test_servicing | done |  |
| FR-PAY-005 | Must | Partial and advance payments | allocate(), apply_unapplied() | - | test_servicing | partial | Advance payments held as unapplied until due (EOD applies them); principal-prepayment option not built |
| FR-PAY-006 | Must | Unapplied and excess payments | unapplied component, UAP internal repayments | balances, receipt | test_servicing | done | AT-PAY-02 |
| FR-PAY-007 | Must | Receipts | GET /repayments/{id}/receipt | print button | test_servicing | done | Bilingual PDF; reprints marked COPY and logged |
| FR-PAY-008 | Must | Duplicate prevention | Idempotency-Key, DUPLICATE_REFERENCE | - | test_servicing | done |  |
| FR-PAY-009 | Must | Backdated payments | /loans/{id}/backdate-approvals | /loans/{id} servicing tab | test_servicing | done | Window from settings (default 3 days); manager approval valid until end of next day |
| FR-PAY-010 | Must | Payment reversal | /repayments/{id}/reversal-requests, /reversal-requests/{id}/approve | /repayments (Reversal requests tab) | test_servicing | done | AT-PAY-04; later payments re-allocated in value-date order |
| FR-PAY-011 | Should | Refunds | - | - | - | todo | Phase 5 (refund of unapplied credit) |
| FR-PAY-012 | Must | Concurrency control | per-loan lock + SELECT FOR UPDATE | - | test_servicing | done | AT-PAY-03 |
| FR-PAY-013 | Must | Daily collection reconciliation | /cashier-sessions (open, close, review) | /cashier | test_servicing | done | Variance needs supervisor review and posts to cash over/short |
| FR-LOAN-001 | Must | Loan account creation | activate() on confirm | /loans/{id} | test_servicing | done | Account created at approval (phase 3), activated on disbursement |
| FR-LOAN-002 | Must | Loan account number | L- numbering | /loans | test_servicing | done |  |
| FR-LOAN-003 | Must | Transaction ledger | loan_transactions (append-only), GET /loans/{id}/transactions | /loans/{id} Ledger tab | test_servicing | done | Corrections are reversing rows |
| FR-LOAN-004 | Must | Separate balance components | loan_balances components | /loans/{id} servicing tab | test_servicing | done |  |
| FR-LOAN-005 | Must | Interest states | INTEREST_ACCRUED vs INTEREST_DUE | /loans/{id} servicing tab | test_servicing | done | EOD accrues; billing moves accrued to due |
| FR-LOAN-006 | Must | As-of-date balances | GET /loans/{id}/balances?as_of | As-of date on servicing tab | test_servicing | done | AT-LOAN-01/02: rebuilt from ledger, not the cache |
| FR-LOAN-007 | Must | Daily snapshots | loan_balance_snapshots (EOD) | - | test_servicing | done |  |
| FR-LOAN-008 | Must | Loan status management | LOAN_TRANSITIONS + status history | /loans/{id} History | test_servicing | partial | ACCEPTED>PENDING_DISBURSEMENT>ACTIVE (and back on reversal); arrears and closure statuses in phase 5 |
| FR-LOAN-009 | Must | Closed loan protection | LOAN_CLOSED guard on repayments | - | - | partial | Guard in place; closure and reopening workflow in phase 5 |
| FR-LOAN-010 | Must | Reconciliation | svc.reconcile(), GET /accounting/reconciliation | /accounting Reconciliation | test_servicing | done | AT-LOAN-03: subledger vs GL control accounts and cache vs ledger |
| FR-LOAN-011 | Must | Loan statement | GET /loans/{id}/transactions | /loans/{id} Ledger tab | - | partial | On-screen ledger only; printable statement in phase 5 |
| FR-COLL-001 | Must | Missed installment detection | - | - | - | todo | Later phase |
| FR-COLL-002 | Must | Days-past-due calculation | - | - | - | todo | Later phase |
| FR-COLL-003 | Must | Configurable buckets | - | - | - | todo | Later phase |
| FR-COLL-004 | Must | Collection assignment | - | - | - | todo | Later phase |
| FR-COLL-005 | Must | Contact history and notes | - | - | - | todo | Later phase |
| FR-COLL-006 | Must | Promises to pay | - | - | - | todo | Later phase |
| FR-COLL-007 | Should | Follow-ups and escalation | - | - | - | todo | Later phase |
| FR-COLL-008 | Should | Reminders and overdue notices | - | - | - | todo | Later phase |
| FR-COLL-009 | Must | Lawful collection safeguards | - | - | - | todo | Later phase |
| FR-COLL-010 | Must | PAR calculation | - | - | - | todo | Later phase |
| FR-COLL-011 | Must | Collection reports | - | - | - | todo | Later phase |
| FR-RST-001 | Must | Modification request | - | - | - | todo | Later phase |
| FR-RST-002 | Must | Revised terms and schedule | - | - | - | todo | Later phase |
| FR-RST-003 | Must | Before-and-after comparison | - | - | - | todo | Later phase |
| FR-RST-004 | Must | Approval workflow | - | - | - | todo | Later phase |
| FR-RST-005 | Must | Borrower agreement | - | - | - | todo | Later phase |
| FR-RST-006 | Must | Execution and history | - | - | - | todo | Later phase |
| FR-RST-007 | Must | Overdue amounts treatment | - | - | - | todo | Later phase |
| FR-RST-008 | Must | Restructured flags and counters | - | - | - | todo | Later phase |
| FR-RST-009 | Could | Refinancing | - | - | - | todo | Later phase |
| FR-RST-010 | Must | DPD after modification | - | - | - | todo | Later phase |
| FR-CLS-001 | Must | Settlement quotation | - | - | - | todo | Later phase |
| FR-CLS-002 | Must | Interest treatment options | - | - | - | todo | Later phase |
| FR-CLS-003 | Must | Early repayment fees | - | - | - | todo | Later phase |
| FR-CLS-004 | Must | Partial early repayment | - | - | - | todo | Later phase |
| FR-CLS-005 | Must | Full settlement and closure | - | - | - | todo | Later phase |
| FR-CLS-006 | Must | Collateral and guarantee release | - | - | - | todo | Later phase |
| FR-CLS-007 | Must | Closure with outstanding obligations prevented | - | - | - | todo | Later phase |
| FR-CLS-008 | Must | Post-closure restriction and reopening | - | - | - | todo | Later phase |
| FR-CLS-009 | Must | History retention | - | - | - | todo | Later phase |
| FR-PEN-001 | Must | Late-payment fees | - | - | - | todo | Later phase |
| FR-PEN-002 | Must | Penalty interest | - | - | - | todo | Later phase |
| FR-PEN-003 | Must | Percentage charges and caps | - | - | - | todo | Later phase |
| FR-PEN-004 | Must | Grace periods | - | - | - | todo | Later phase |
| FR-PEN-005 | Must | Versioned rules, no retroactivity | - | - | - | todo | Later phase |
| FR-PEN-006 | Must | Posting and review | - | - | - | todo | Later phase |
| FR-PEN-007 | Must | Waivers | - | - | - | todo | Later phase |
| FR-PEN-008 | Must | Reversals and recalculation | - | - | - | todo | Later phase |
| FR-PEN-009 | Must | Fee recognition settings | - | - | - | todo | Later phase |
| FR-ACC-001 | Must | Chart of accounts | /accounting/accounts | /accounting Chart of accounts | test_servicing | done | Seeded chart 1000-9000 |
| FR-ACC-002 | Must | Account mappings | /accounting/mappings | /accounting Chart of accounts | test_servicing | done | Default plus product/branch overrides |
| FR-ACC-003 | Must | Automatic postings | post_journal() from disbursement, repayment, accrual, billing, reversal, variance | /accounting Journals | test_servicing | done |  |
| FR-ACC-004 | Must | Atomic posting | same DB transaction as the event | - | test_servicing | done | AT-ACC-01: missing mapping rolls back the payment (ACCOUNT_MAPPING_MISSING) |
| FR-ACC-005 | Must | Balanced and immutable journals | UNBALANCED_JOURNAL; reversal only | - | test_servicing | done | AT-ACC-02 |
| FR-ACC-006 | Must | Contract vs recognition separation | loan ledger vs journals | - | test_servicing | partial | Separate ledgers; DPD-based accrual suspension policy not configured yet |
| FR-ACC-007 | Must | Interest accrual | EOD accrue() | /accounting End of day | test_servicing | done | Pro-rata daily accrual per unbilled installment |
| FR-ACC-008 | Should | Impairment and allowance | - | - | - | deferred | Should: impairment/allowance policy not specified in enough detail; later phase |
| FR-ACC-009 | Must | Manual journals | POST /accounting/journals + approve/reject/reverse | /accounting Journals | test_servicing | done | Maker-checker; idempotent |
| FR-ACC-010 | Must | Cash and bank | cashier sessions, CASH/BANK/WALLET mappings | /cashier | test_servicing | partial | Bank statement import and matching not built |
| FR-ACC-011 | Must | Reports | /accounting/trial-balance, /accounts/{code}/ledger | /accounting | test_servicing | partial | Trial balance and account ledger; income statement and balance sheet in phase 5 |
| FR-ACC-012 | Must | Period close | /accounting/periods/{code}/close, /reopen | /accounting Periods | test_servicing | done | Close checks: period ended, EOD complete, no pending manual journals, reconciled |
| FR-ACC-013 | Must | Subledger reconciliation | GET /accounting/reconciliation (also run by EOD) | /accounting Reconciliation | test_servicing | done | AT-ACC-03 |
| FR-ACC-014 | Should | External export | GET /accounting/journals/export (CSV) | /accounting Journals Export CSV | - | done | Balanced journal lines per date range |
| FR-RPT-001 | Must | Portfolio reports | - | - | - | todo | Later phase |
| FR-RPT-002 | Must | Collection reports | - | - | - | todo | Later phase |
| FR-RPT-003 | Must | Financial reports | - | - | - | todo | Later phase |
| FR-RPT-004 | Must | Credit and risk reports | - | - | - | todo | Later phase |
| FR-RPT-005 | Must | Report definitions | - | - | - | todo | Later phase |
| FR-RPT-006 | Must | Exports | - | - | - | todo | Later phase |
| FR-RPT-007 | Must | Regulatory reporting disclaimer | - | - | - | todo | Later phase |
| FR-RPT-008 | Must | Export control | - | - | - | todo | Later phase |
| FR-NTF-001 | Should | Borrower reminders | - | - | - | todo | Later phase |
| FR-NTF-002 | Must | Internal alerts | - | - | - | todo | Later phase |
| FR-NTF-003 | Must | Channels | - | - | - | todo | Later phase |
| FR-NTF-004 | Must | Bilingual templates | - | - | - | todo | Later phase |
| FR-NTF-005 | Must | Consent and preferences | - | - | - | todo | Later phase |
| FR-NTF-006 | Must | Delivery status and retries | - | - | - | todo | Later phase |
| FR-NTF-007 | Must | Communication history | - | - | - | todo | Later phase |
| FR-FIL-001 | Must | Document categories | - | - | - | todo | Later phase |
| FR-FIL-002 | Must | Metadata and versions | - | - | - | todo | Later phase |
| FR-FIL-003 | Must | Permissions and signed URLs | - | - | - | todo | Later phase |
| FR-FIL-004 | Must | Validation and scanning | - | - | - | todo | Later phase |
| FR-FIL-005 | Must | Access logs | - | - | - | todo | Later phase |
| FR-FIL-006 | Should | Retention | - | - | - | todo | Later phase |
| FR-AUD-001 | Must | Audited actions | record_audit_log on every write | /audit-logs | all tests | done |  |
| FR-AUD-002 | Must | Audit fields | user, role, IP, endpoint, before/after, reason | /audit-logs | test_platform | done |  |
| FR-AUD-003 | Must | Tamper protection | hash chain + DB triggers; /audit-logs/verify | /audit-logs | test_platform | done | Append-only enforced in SQLite and Postgres |
| FR-AUD-004 | Must | Sensitive data exclusion | masked snapshots | - | test_borrowers_documents | done |  |
| FR-AUD-005 | Must | Audit search and export | /audit-logs filters + /export (xlsx) | /audit-logs | test_platform | done | Exports are audited |
| FR-AUD-006 | Should | Control exception report | /login-history/alerts | /audit-logs | test_platform | partial | Login alerts only; control exception report in phase 7 (reports) |
| FR-PWN-001 | Could | Item inspection | - | - | - | todo | Later phase |
| FR-PWN-002 | Could | Pawn ticket | - | - | - | todo | Later phase |
| FR-PWN-003 | Could | Custody and storage | - | - | - | todo | Later phase |
| FR-PWN-004 | Could | Redemption | - | - | - | todo | Later phase |
| FR-PWN-005 | Could | Extension | - | - | - | todo | Later phase |
| FR-PWN-006 | Could | Unredeemed items | - | - | - | todo | Later phase |
| FR-PWN-007 | Could | Pawn reconciliation | - | - | - | todo | Later phase |
