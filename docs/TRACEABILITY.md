# Traceability - LMS SRS

Status: `todo` -> `partial` -> `done` (acceptance tests pass). `deferred` = optional item left out, with reason.

Summary: deferred 1, done 99, partial 4, todo 124 (of 228)

Phases 1-2 delivered: sign-in & users, organisation, audit, borrowers, documents, loan products, schedule engine.
Phase 3 delivered: loan applications, credit assessment, approvals with limits, conditions and exceptions, bilingual agreements, collateral and guarantors.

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
| FR-DISB-001 | Must | Disbursement request | - | - | - | todo | Later phase |
| FR-DISB-002 | Must | Pre-disbursement checks | - | - | - | todo | Later phase |
| FR-DISB-003 | Must | Disbursement authorisation | - | - | - | todo | Later phase |
| FR-DISB-004 | Must | Cash and bank transfer methods | - | - | - | todo | Later phase |
| FR-DISB-005 | Must | Atomic confirmation | - | - | - | todo | Later phase |
| FR-DISB-006 | Must | Fees deducted from proceeds | - | - | - | todo | Later phase |
| FR-DISB-007 | Must | Duplicate and over-limit prevention | - | - | - | todo | Later phase |
| FR-DISB-008 | Could | Partial disbursement | - | - | - | todo | Later phase |
| FR-DISB-009 | Must | Failure handling | - | - | - | todo | Later phase |
| FR-DISB-010 | Must | Controlled reversal | - | - | - | todo | Later phase |
| FR-DISB-011 | Must | Schedule anchoring | - | - | - | todo | Later phase |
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
| FR-PAY-001 | Must | Record repayment | - | - | - | todo | Later phase |
| FR-PAY-002 | Must | Outstanding display | - | - | - | todo | Later phase |
| FR-PAY-003 | Must | Configurable waterfall | - | - | - | todo | Later phase |
| FR-PAY-004 | Must | Component allocations | - | - | - | todo | Later phase |
| FR-PAY-005 | Must | Partial and advance payments | - | - | - | todo | Later phase |
| FR-PAY-006 | Must | Unapplied and excess payments | - | - | - | todo | Later phase |
| FR-PAY-007 | Must | Receipts | - | - | - | todo | Later phase |
| FR-PAY-008 | Must | Duplicate prevention | - | - | - | todo | Later phase |
| FR-PAY-009 | Must | Backdated payments | - | - | - | todo | Later phase |
| FR-PAY-010 | Must | Payment reversal | - | - | - | todo | Later phase |
| FR-PAY-011 | Should | Refunds | - | - | - | todo | Later phase |
| FR-PAY-012 | Must | Concurrency control | - | - | - | todo | Later phase |
| FR-PAY-013 | Must | Daily collection reconciliation | - | - | - | todo | Later phase |
| FR-LOAN-001 | Must | Loan account creation | - | - | - | todo | Later phase |
| FR-LOAN-002 | Must | Loan account number | - | - | - | todo | Later phase |
| FR-LOAN-003 | Must | Transaction ledger | - | - | - | todo | Later phase |
| FR-LOAN-004 | Must | Separate balance components | - | - | - | todo | Later phase |
| FR-LOAN-005 | Must | Interest states | - | - | - | todo | Later phase |
| FR-LOAN-006 | Must | As-of-date balances | - | - | - | todo | Later phase |
| FR-LOAN-007 | Must | Daily snapshots | - | - | - | todo | Later phase |
| FR-LOAN-008 | Must | Loan status management | - | - | - | todo | Later phase |
| FR-LOAN-009 | Must | Closed loan protection | - | - | - | todo | Later phase |
| FR-LOAN-010 | Must | Reconciliation | - | - | - | todo | Later phase |
| FR-LOAN-011 | Must | Loan statement | - | - | - | todo | Later phase |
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
| FR-ACC-001 | Must | Chart of accounts | - | - | - | todo | Later phase |
| FR-ACC-002 | Must | Account mappings | - | - | - | todo | Later phase |
| FR-ACC-003 | Must | Automatic postings | - | - | - | todo | Later phase |
| FR-ACC-004 | Must | Atomic posting | - | - | - | todo | Later phase |
| FR-ACC-005 | Must | Balanced and immutable journals | - | - | - | todo | Later phase |
| FR-ACC-006 | Must | Contract vs recognition separation | - | - | - | todo | Later phase |
| FR-ACC-007 | Must | Interest accrual | - | - | - | todo | Later phase |
| FR-ACC-008 | Should | Impairment and allowance | - | - | - | todo | Later phase |
| FR-ACC-009 | Must | Manual journals | - | - | - | todo | Later phase |
| FR-ACC-010 | Must | Cash and bank | - | - | - | todo | Later phase |
| FR-ACC-011 | Must | Reports | - | - | - | todo | Later phase |
| FR-ACC-012 | Must | Period close | - | - | - | todo | Later phase |
| FR-ACC-013 | Must | Subledger reconciliation | - | - | - | todo | Later phase |
| FR-ACC-014 | Should | External export | - | - | - | todo | Later phase |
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
