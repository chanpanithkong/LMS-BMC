# Cross-cutting requirements — Loan_Management_System_SRS

## Roles

| Code | Role | Responsibilities | Key restrictions |
|---|---|---|---|
| SYSADMIN | System Administrator | Users, roles, configuration, integrations | No financial permissions by default; no self-grants |
| OWNER | Business Owner | Oversight; highest approvals; exception approvals; financial permission approval | — |
| BRMGR | Branch Manager | Branch operations; reviews; approvals within limits; reversals approval; waivers | Own branch |
| LOANOFF | Loan Officer | Borrowers, applications, documents, disbursement requests, follow-ups | Cannot approve own applications or authorise disbursements |
| CRANALYST | Credit Analyst | Credit assessment and recommendation | Cannot approve applications they assessed |
| CREDAPPR | Credit Approver | Approve, reject, escalate within limits; restructuring approval within limits | Not on own or assessed applications |
| CASHIER | Cashier | Cash disbursements, repayments, receipts, cashier session | Cannot reverse or edit finalised transactions |
| ACCT | Accountant | Journals, reconciliation, accruals, period close, reversal requests | Cannot approve own manual journals or reversals |
| COLLOFF | Collection Officer | Assigned overdue accounts, contacts, promises | Assigned accounts only; restricted contact data |
| CLTOFF | Collateral Officer | Collateral registration, valuation records, custody, release | Release only per rules |
| AUDITOR | Auditor | Read-only access including audit logs | No changes |
| READONLY | Read-only User | View permitted non-sensitive data | No changes |

## Database constraints & indexes

| ID | Constraint |
|---|---|
| CN-1 | Stack: Next.js (App Router), React, TypeScript, Tailwind CSS, shadcn/ui, React Hook Form, Zod, TanStack Table, Recharts; Python, FastAPI, Pydantic, SQLAlchemy, Alembic; PostgreSQL; Git/GitHub; Docker/Docker Compose |
| CN-2 | Modular monolith; REST API with OpenAPI |
| CN-3 | All financial calculations, authorisation and business rules in the backend |
| CN-4 | Database transactions for financial operations |
| CN-5 | No floating-point arithmetic for money or rates |
| CN-6 | No hard-coded statutory interest limits, tax rates, penalty limits or regulatory requirements |
| CN-7 | No application source code before review |

## Business rules not tied to one module

| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-SEC-001 | Branch-scoped access | Users access only data of branches assigned to them; out-of-scope records are treated as non-existent. | Need-to-know access. | Scope filters in repository layer; user_branch_access. | Out-of-scope requests return 404. |
| BR-SEC-002 | Administration separate from finance | Administrators do not receive financial permissions by default; financial permissions require Owner approval; no self-grants. | Prevent manipulation of transactions by administrators. | Grant approval workflow; self-grant check; access review. | An administrator cannot record, approve or reverse financial transactions without approved grants. |
| BR-SEC-003 | Maker-checker and approval limits | Sensitive actions require a different user with sufficient limit: application approval, exception approval, disbursement authorisation, repayment reversal, backdated payment beyond window, waiver, restructuring, write-off, collateral exceptional release, manual journal, product version approval. | Prevent unauthorised approval, disbursement and reversal. | Approval service checks requester ≠ approver, limits, delegation; database CHECK where possible. | Self-approval returns 403 SOD_VIOLATION; above-limit decisions escalate. |
| BR-SEC-004 | Sensitive data protection | Identification numbers and documents, income evidence, contact details for collections and internal notes are restricted; identification numbers are encrypted and masked. | Privacy and security (V-05). | Field encryption; masking; access logs; export filtering. | Unauthorised users never receive full ID numbers. |
| BR-BOR-001 | Unique borrower and mandatory data | Each borrower has a unique customer code and the mandatory fields for its type. | Reliable identification. | UNIQUE constraint; type validation. | Missing mandatory field blocks save. |
| BR-BOR-002 | Duplicates reviewed, not merged | Suspected duplicates detected by configurable rules require authorised review; records are never merged automatically. | Avoid mixing credit histories. | Matching service; confirmation with reason. | No automatic merge occurs. |
| BR-BOR-003 | Borrower deactivation | Borrowers with open loans, applications or unapplied balances cannot be deactivated. | Prevent orphaned obligations. | Precondition checks. | Deactivation is rejected while obligations exist. |
| BR-PRD-001 | Products configurable | Lending policies are configured per product version; no lending policy or statutory value is hard-coded. | Support different business models. | Product versions; validation. | All product parameters are editable through versions. |
| BR-PRD-002 | Product versions approved and immutable | Product versions require approval by a second user; active versions cannot be edited. | Controlled policy changes. | Status workflow; triggers. | Editing an active version is rejected. |
| BR-PRD-003 | Existing loans unaffected by product changes | Contractual terms are copied to the loan terms version at approval; later product changes do not alter existing loans. | Contract integrity. | loan_terms_versions snapshot. | Loan terms remain unchanged after product update. |
| BR-APP-001 | Submitted terms preserved | Each submission creates an immutable application version. | Traceability of decisions. | application_versions. | Previous versions remain readable. |
| BR-APP-002 | Required documents before assessment | Applications move to credit assessment only when required documents are provided or waived with approval. | Complete files for decisions. | Document checklist. | Transition rejected with MISSING_REQUIRED_DOCUMENTS. |
| BR-APP-003 | Valid application transitions | Application status changes follow the transition table and authorised roles. | Controlled workflow. | State machine; action endpoints. | Invalid transitions return 409. |
| BR-CRA-001 | Configurable assessment rules | Affordability and eligibility rules and thresholds are configured per product; system results are recommendations, not decisions. | Flexible credit policy. | Rule engine; versioned rules. | Rule results are stored with rule version. |
| BR-CRA-002 | Recommendation separate from decision | Analyst recommendations and approval decisions are separate records with their own actors, timestamps and versions. | Accountability. | credit_assessments vs approval_decisions. | Both records exist for every approved loan. |
| BR-CRA-003 | Policy exceptions approved | Any deviation from product policy (amount, term, DSR, collateral, eligibility) requires exception approval at the configured level. | Control risk. | Exception detection; approval. | An exception without approval blocks final approval. |
| BR-DOC-001 | Document numbering | Customer codes, application references, loan account numbers, receipts, pawn tickets and journals are unique, sequential per scope and never reused. | Traceability. | document_sequences with locks; unique constraints. | Concurrent issues never duplicate numbers. |
| BR-DOC-002 | Executed documents preserved | Executed agreements and modification agreements are stored with template version, data snapshot and hash and cannot be replaced. | Evidence of contract. | Immutable storage; hash. | Replacement attempts rejected. |
| BR-CLT-001 | Collateral uniqueness and custody | Collateral identifiers are unique per type; collateral pledged to an open loan cannot be pledged to another unless cross-collateralisation is approved; custody movements are recorded. | Prevent double pledging and loss. | Unique constraints; link checks; movement log. | Double pledge rejected. |
| BR-CLT-002 | Valuation standards | Valuations record method, valuer, date and evidence; revaluation is required when older than the configured age or on delinquency. | Reliable coverage. | Valuation table; flags. | Expired valuations are flagged. |
| BR-CLT-003 | Release after settlement | Collateral is released only when the loan obligations are settled, or with an authorised exception recorded. | Protect lender. | Release precondition; exception approval. | Release with outstanding balance rejected without exception. |
| BR-PWN-001 | Unredeemed pawn items by verified process | Unredeemed items are handled only through the configured, legally verified process with approvals and full accounting of proceeds. | Protect borrowers and business (V-04). | Process configuration; approvals. | Disposal without completed process steps is rejected. |
| BR-DISB-001 | Disbursement conditions | Disbursement requires an executed agreement, fulfilled pre-disbursement conditions, pledged collateral and guarantors where required, and authorisation by another user. | Prevent premature disbursement. | Checks in disbursement service. | Unmet conditions block authorisation. |
| BR-DISB-002 | No duplicate or excess disbursement | Σ confirmed disbursements ≤ contractual principal; disbursement actions are idempotent. | Prevent overpayment. | Row lock on loan; CHECK; idempotency keys. | Over-limit and duplicate requests rejected. |
| BR-DISB-003 | Failed disbursement consistency | A failed or unconfirmed disbursement creates no loan balance or income. | Consistent state. | Pending/confirmed states; posting only on confirm. | Failure leaves outstanding principal unchanged. |
| BR-CALC-001 | Supported method combinations only | Only validated combinations of interest method and amortisation are enabled per product (Section 10.2). | Avoid incorrect schedules. | Validation in product configuration. | Invalid combinations rejected. |
| BR-CALC-002 | Day-count convention fixed per loan | The day-count convention is part of the loan terms and used consistently for schedule, accrual, settlement and penalties. | Consistency. | Terms field; engine. | All calculations for a loan use its convention. |
| BR-CALC-003 | Decimal precision and rounding | Calculations use Decimal with at least 28 significant digits; monetary results are rounded half-up to currency precision (or configured increment) per line; the final installment absorbs rounding so the schedule reconciles to contractual principal. | Accuracy. | Engine rounding module; tests. | Σ scheduled principal = contractual principal in all tests. |
| BR-CALC-004 | Date rules | Due dates follow month-end anchoring (day not existing → last day of month), leap years, and the product business-day adjustment using configured holiday calendars. | Deterministic dates. | Date generator; calendars. | Due day 31 in February 2028 falls on 29 Feb 2028 (before business-day adjustment). |
| BR-CALC-005 | Irregular first period | Interest for irregular first periods follows the convention: actual days for actual-day products; for 30/360 products, the configured rule (default: actual days counted 30/360). | Fair and consistent interest. | Engine rule. | Verified first-period examples pass. |
| BR-CALC-006 | Schedule versioning | The original schedule and every approved revision are immutable versions; schedules are never regenerated silently after repayments. | Contract history. | Schedule versions; lock after first repayment. | Regeneration attempts return SCHEDULE_LOCKED. |
| BR-CALC-007 | Engine separate from posting | The calculation engine is stateless and does not post transactions; the ledger service posts based on engine outputs. | Testability and reproducibility. | Module boundaries. | Engine runs without database access in unit tests. |
| BR-PAY-001 | Repayment atomicity and serialisation | A repayment, its allocations, loan transactions, receipt and journal are committed in one transaction; payments for the same loan are serialised. | Consistent balances. | Row lock on loan; single transaction. | Concurrent payments never over-allocate. |
| BR-PAY-002 | Configurable waterfall per loan | Payments are allocated using the waterfall version attached to the loan; the institution configures the order subject to contract and law. | Correct allocation. | Waterfall versions; allocation engine. | Allocations follow the configured order in tests. |
| BR-PAY-003 | Allocations sum to amount | Σ allocations + unapplied = payment amount; unapplied amounts are never shown as principal repayment. | Accurate records. | CHECK in service; unapplied ledger. | Every payment balances. |
| BR-PAY-004 | No duplicate payments | Payment creation is idempotent; external references are unique per channel. | Prevent double recording. | Unique constraints. | Retries return original payment. |
| BR-PAY-005 | Backdating controlled | Payments with value date before today are allowed within the configured window; earlier requires approval; recalculations use the value date. | Correct accruals and penalties. | Approval rule; recalculation. | Backdating beyond window requires approval. |
| BR-PAY-006 | Reversal keeps original | Payment reversals require reason and approval by another user, keep the original record, reverse allocations and journal and recalculate dependent charges and DPD. | Audit trail. | Reversal records; recalculation. | Original payment remains visible as Reversed. |
| BR-LOAN-001 | Loan status controlled | Loan status changes only through defined events and actions; delinquency and restructuring are attributes. | Clear lifecycle. | State machine. | Invalid status changes rejected. |
| BR-LOAN-002 | Ledger is source of truth | Loan balances are derived from append-only loan transactions; stored balances are caches verified nightly. | Reconstructable balances. | loan_transactions; nightly verification. | Recomputed balances equal stored balances. |
| BR-LOAN-003 | Interest states distinct | Accrued, due (billed), collected and suspended interest are tracked separately; future scheduled interest is not a receivable. | Correct reporting. | Transaction types. | Outstanding balances exclude future scheduled interest. |
| BR-COLL-001 | DPD definition | DPD = reporting date − due date of the oldest installment with unpaid amount above tolerance; partial payments do not reset DPD unless the oldest installment is fully paid; reversals restore DPD from the original due date; restructured loans use the revised schedule while history is retained. | Consistent delinquency. | DPD job; history table. | Verified DPD examples pass. |
| BR-COLL-002 | PAR definition | PAR(n) = outstanding principal of active loans with DPD > n at reporting date ÷ outstanding principal of all active loans at reporting date; written-off loans excluded; thresholds configurable. | Comparable portfolio quality metric. | Snapshot-based calculation. | PAR equals manual calculation in tests. |
| BR-COLL-003 | Lawful collection conduct | Collection contacts respect configured hours and frequency, do not disclose debts to unauthorised persons and record consent for references; harassment is prohibited. | Borrower protection (V-08). | Contact rules; permissions. | Contacts outside allowed hours are blocked. |
| BR-RST-001 | Modification types distinct | Rescheduling, restructuring, extension, rate amendment, waiver, refinancing and write-off are distinct, separately approved processes. | Correct treatment. | Request types. | Each type has its own workflow and records. |
| BR-RST-002 | Original contract preserved | Modifications create new terms and schedule versions with effective date, approval evidence and accounting consequences; originals remain. | History. | Versions. | Original versions remain after execution. |
| BR-CLS-001 | Settlement per contract | Settlement amounts follow the loan contract interest and fee terms; future interest is neither always charged nor always waived. | Fair, contractual settlement. | Settlement options per terms. | Quotes match contract option tests. |
| BR-CLS-002 | Closure requires zero obligations | Loans close only when all components are zero; closed loans accept no ordinary transactions without authorised reopening. | Integrity. | Closure checks. | Closure with outstanding amounts rejected. |
| BR-PEN-001 | Charges from versioned rules | Fees and penalties are calculated only from rule versions attached to the loan; no legal limits are invented; values verified (V-02). | Contractual and lawful charges. | Rule versions on loan. | Loans without rule have no penalty. |
| BR-PEN-002 | Caps applied | Configured caps per installment and per loan are applied. | Limit charges. | Engine caps. | Charges never exceed caps. |
| BR-PEN-003 | No retrospective application | New penalty rules are not applied retrospectively to existing loans without an authorised amendment. | Contract integrity. | Version binding. | Existing loans keep their rule versions. |
| BR-ACC-001 | Atomic balanced posting | Every financial event posts a balanced journal in the same database transaction; failure rolls back the event. | Ledger consistency. | Posting service; deferred balance trigger. | Posting failure leaves no partial records. |
| BR-ACC-002 | Recognition per confirmed framework | Interest, fee and penalty recognition, accrual suspension, impairment and restructuring treatment follow configured policies confirmed by a professional (V-10). | No assumed accounting. | Policy settings per transaction type. | Policy settings are recorded with effective dates. |
| BR-ACC-003 | Loan ledger reconciles to GL | Loan subledger balances (principal, interest receivable, fees, penalties, unapplied) equal their GL control accounts daily. | Detect errors. | Reconciliation job. | Daily differences are zero in tests. |
| BR-ACC-004 | Posted entries immutable | Posted journals are never edited or deleted; corrections by reversal or adjustment. | Audit trail. | Triggers; privileges. | Updates rejected. |
| BR-ACC-005 | Closed periods locked | No postings to closed periods; reopening requires Owner approval. | Stable reports. | Period checks. | Posting to closed period rejected. |
| BR-NTF-001 | Consent and lawful messaging | Borrower messages are sent only through confirmed channels, with consent where required, at allowed times, without disclosing debt to third parties. | Privacy and conduct. | Consent records; channel rules. | Messages without consent are blocked. |
| BR-FIL-001 | Secure documents | Documents are private, encrypted, validated, scanned and accessed only through permission checks and signed URLs. | Protect sensitive files. | Storage design. | No public URLs exist. |
| BR-RPT-001 | Defined and labelled measures | Reports and dashboards use defined formulas and label disbursements, collections, balances and income distinctly; reports are management reports unless regulatory formats are confirmed. | Avoid misinterpretation. | Shared metric definitions. | Report headers show definitions and dates. |
| BR-RPT-002 | Controlled exports | Exports of personal data require permission and are logged. | Prevent leakage. | Export service. | Every export is logged. |
| BR-AUD-001 | Critical actions audited | All actions listed in Section 6.22 produce audit records with required fields. | Accountability. | Audit service. | Each listed action is audited. |
| BR-AUD-002 | Audit integrity | Audit logs are append-only and hash-chained with daily verification. | Tamper evidence. | Privileges; hash chain. | Tampering is detected. |

## Workflows

### WF-01 Borrower registration and duplicate review
| Element | Specification |
|---|---|
| Trigger | New customer |
| Steps | 1. Choose individual or business. 2. Enter mandatory data. 3. Duplicate rules run. 4. If matches: open existing or request Branch Manager confirmation with reason. 5. Upload ID and documents. 6. Save as Prospect. |
| Controls | Duplicate review; sensitive data permissions; audit |
| Completion | Borrower available for applications |

### WF-02 Product configuration and approval
| Element | Specification |
|---|---|
| Trigger | New product or policy change |
| Steps | 1. Draft version with all parameters. 2. Validate combinations. 3. Preview sample schedules. 4. Second user approves. 5. Activate from effective date. |
| Controls | Immutable active versions; existing loans unaffected (BR-PRD-003) |
| Completion | Version Active |

### WF-03 Loan application
| Element | Specification |
|---|---|
| Trigger | Borrower requests a loan |
| Steps | 1. Draft with product, amount, term, frequency, purpose. 2. Income, expenses, debts, collateral, guarantors, documents. 3. Eligibility and preliminary affordability. 4. Submit (reference, snapshot). 5. Review; request documents if missing. 6. Move to credit assessment. |
| Exceptions | Withdrawal; expiry; rejection and resubmission |
| Completion | Pending Credit Assessment |

### WF-04 Credit assessment and approval
| Element | Specification |
|---|---|
| Trigger | Application in Pending Credit Assessment |
| Steps | 1. Analyst verifies income/expenses and debts. 2. Engine computes installment and DSR. 3. Rules and checklist evaluated. 4. Risk grade and recommendation recorded. 5. Approver decides within limit or escalates. 6. Exceptions approved by exception authority. 7. Approved → loan in Pending Acceptance with terms version and proposed schedule. |
| Controls | Maker-checker; decision record with versions (BR-CRA-002) |
| Completion | Approved, Rejected or escalated |

### WF-05 Agreement generation and acceptance
| Element | Specification |
|---|---|
| Steps | 1. Generate agreement, schedule and guarantor documents from approved data. 2. Borrower and guarantors sign. 3. Upload signed copy; hash stored. 4. Loan Accepted. |
| Exceptions | Terms declined → loan Cancelled; approval validity expiry |
| Completion | Executed agreement preserved |

### WF-06 Collateral registration, custody and release
| Element | Specification |
|---|---|
| Steps | 1. Register asset and documents. 2. Verify ownership. 3. Value. 4. Link to loan; coverage ratio. 5. Custody intake (movables). 6. On closure, release authorised; item returned with acknowledgement. |
| Controls | Unique identifiers; no double pledge; release after settlement or approved exception |
| Completion | Collateral Released |

### WF-07 Disbursement
| Element | Specification |
|---|---|
| Steps | 1. Request (amount, method, fees). 2. Checks (agreement, conditions, collateral, commitment). 3. Authorisation (≠ requester). 4. Execution: cash (session) or transfer (reference). 5. Confirmation: transaction, fees, journal, schedule activation in one DB transaction. |
| Exceptions | Transfer failure → Failed, no balances; duplicate key → original returned; over-commitment rejected |
| Completion | Loan Active |

### WF-08 Repayment collection
| Element | Specification |
|---|---|
| Steps | 1. Find loan; view due amounts and payoff. 2. Enter amount, method, reference. 3. Lock loan; recalculate if backdated. 4. Waterfall allocation; unapplied for excess. 5. Persist repayment, allocations, ledger, receipt, journal atomically. 6. Print receipt. |
| Exceptions | Duplicate reference; backdating beyond window needs approval; electronic payment pending |
| Completion | Receipt issued; balances updated |

### WF-09 Repayment reversal
| Element | Specification |
|---|---|
| Steps | 1. Request with reason and evidence. 2. Approval by another user. 3. Reverse allocations and journal; later payments re-allocated in value-date order. 4. Recalculate DPD, penalties, installment statuses. 5. Receipt marked Reversed. |
| Completion | Original and reversal both visible |

### WF-10 End-of-day delinquency, penalties and collections
| Element | Specification |
|---|---|
| Steps | 1. Close business date. 2. Interest accrual. 3. Move scheduled interest/principal to due on due dates. 4. Compute DPD and buckets. 5. Assess late fees and penalty interest. 6. Update collection queues and promise outcomes. 7. Snapshots. 8. Reconciliation. 9. Notifications queued. |
| Controls | Idempotent per loan and date; restartable |
| Completion | Business date advanced |

### WF-11 Rescheduling and restructuring
| Element | Specification |
|---|---|
| Steps | 1. Request type and reason. 2. Engine proposes revised terms and schedule; before/after comparison. 3. Assessment. 4. Approval (≠ requester). 5. Borrower signs. 6. Execute on effective date: new terms and schedule versions, accounting entries, flags. |
| Completion | Revised schedule active; originals preserved |

### WF-12 Early settlement and closure
| Element | Specification |
|---|---|
| Steps | 1. Quote for date (contract option). 2. Payment allocated. 3. Zero-balance check across components. 4. Close loan; closure confirmation. 5. Collateral and guarantee release. |
| Exceptions | Outstanding obligations block closure; overpayment → unapplied refund |
| Completion | Closed – Early Settlement or Closed – Paid |

### WF-13 End-of-day accounting and period close
| Element | Specification |
|---|---|
| Steps | 1. Journals posted with loan events. 2. Accrual and suspension entries in end-of-day. 3. Cash-to-bank settlements. 4. Month end: reconciliations, impairment entries (approved), manual journals approved. 5. Close period. |
| Completion | Period Closed |

### WF-14 Pawn loan lifecycle
| Element | Specification |
|---|---|
| Steps | 1. Item inspection and photos. 2. Valuation; loan within LTV. 3. Pawn ticket; seal; vault storage. 4. Disbursement. 5. Extension payments or redemption. 6. Redemption: full payment, identity check, release. 7. Unredeemed: verified legal process (notice, holding, approval, sale, proceeds applied, surplus handling). |
| Controls | Dual control for vault; periodic vault reconciliation |
| Completion | Redeemed or disposed with accounting |

### WF-15 Write-off and recovery
| Element | Specification |
|---|---|
| Steps | 1. Loan meets write-off criteria (policy, e.g., DPD > threshold, D-11). 2. Proposal with collection history. 3. Owner approval. 4. Write-off transactions and journals. 5. Collection continues; recoveries recorded. |
| Completion | Loan Written Off; recoveries tracked |

### WF-16 Daily cash reconciliation
| Element | Specification |
|---|---|
| Steps | 1. Cashier counts cash by currency. 2. Expected = float + receipts − disbursements − bank deposits. 3. Variance recorded. 4. Branch Manager reviews and closes session. |
| Completion | Session reconciled |

## Delivery phases

| Phase | Name | Main content | Indicative duration | Exit criteria |
|---|---|---|---|---|
| 1 | Foundations and core platform | Resolve D-01 to D-20 and start V items; architecture, CI/CD, environments, design system; AUTH, ORG, AUD basics, borrowers (BOR), file storage (FIL) | 8–10 weeks | Decisions signed; users, roles, branches and borrower register in staging |
| 2 | Products and engine | PRD, CALC (all MVP methods), schedule preview, golden tests | 6–8 weeks | TC-CALC tests pass in CI |
| 3 | Origination | APP, CRA, AGR, CLT basic | 6–7 weeks | Application to approved loan with executed agreement |
| 4 | Disbursement, repayment and ledger | DISB, PAY, LOAN, ACC automatic postings, receipts, cashier sessions, end-of-day | 8–10 weeks | TC-PAY, TC-DISB, TC-ACC tests pass; reconciliation zero |
| 5 | Servicing and control | COLL, PEN, CLS, rescheduling, RPT core, DSH, NTF in-app/email | 6–8 weeks | Delinquency, settlement and reports accepted |
| 6 | Hardening and go-live | Performance, security testing, migration, UAT, training, pilot branch | 6–8 weeks | Section 24 criteria met; go-live approval |
| 7 | Extensions | Restructuring with capitalisation, tranche disbursement, pawn module, SMS/Telegram, payment integrations, credit bureau, impairment model, full financial statements, analytics | Iterative | Per extension |

## Glossary

| Term | Definition | Example | Meaning in this document |
|---|---|---|---|
| Approved loan amount | Maximum principal approved by the decision | 1,200.00 |  |
| Contractual principal | Principal stated in the executed agreement (≤ approved) | 1,200.00 |  |
| Actual amount disbursed | Σ confirmed disbursement principal | 1,200.00 |  |
| Fees deducted from proceeds | Fees settled by deduction at disbursement | 24.00 (illustrative 2 % processing fee) |  |
| Net amount received by borrower | Disbursed principal − deducted fees | 1,176.00 |  |
| Remaining undisbursed commitment | Contractual principal − actual disbursed | 0.00 |  |
| Accrued interest |  |  | Interest earned day by day but not yet due |
| Allocation (waterfall) |  |  | The order in which a payment is applied to penalties, fees, interest and principal |
| Amortisation |  |  | Repayment of principal over the term |
| Annuity / equal installment |  |  | Constant installment amount over the term (reducing balance) |
| Bucket |  |  | DPD range used for aging (e.g., 1–30 days) |
| Bullet |  |  | Principal repaid in a single payment at maturity |
| Capitalisation |  |  | Adding due interest to principal (only by approved modification and if lawful, V-01) |
| Day-count convention |  |  | Rule for counting days and year length in interest calculations (30/360, actual/365, actual/366, actual/actual) |
| DPD |  |  | Days past due (Section 11.6) |
| DSR |  |  | Debt-service ratio: monthly debt payments ÷ monthly net income |
| Effective rate / IRR |  |  | Rate equating cash flows of the loan, used for disclosure |
| End-of-day |  |  | Daily batch performing accruals, DPD, penalties and snapshots |
| Flat rate |  |  | Interest calculated on the original principal for the whole term |
| Grace period |  |  | Period without principal (or without any) repayment, or tolerance days before penalties |
| Idempotency key |  |  | Client-supplied key ensuring a request is processed once |
| Maker-checker |  |  | Control requiring a second authorised user to approve an action |
| PAR(n) |  |  | Portfolio at risk: outstanding principal of loans with DPD > n ÷ total outstanding principal |
| Refinancing |  |  | Closing a loan with proceeds of a new loan |
| Rescheduling |  |  | Changing the schedule (dates, term) without changing other terms materially |
| Restructuring |  |  | Modifying terms (rate, term, capitalisation) of a loan in difficulty |
| Reversal |  |  | Mirror transaction cancelling an earlier one while keeping both records |
| Schedule version |  |  | A numbered, immutable repayment schedule for a loan |
| SoD |  |  | Separation of duties |
| Unapplied payment |  |  | Money received but not yet allocated to loan components |
| Value date / posting date |  |  | Date the transaction takes economic effect / date it is recorded |
| Write-off |  |  | Removal of an uncollectible loan from the active balance sheet per policy |

## Other tables (conventions, decisions, appendices)

### Document Control
| Item | Detail | Version | Date | Author | Description | Role | Name | Decision | Signature | Category | Label | Meaning |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Document title | Loan Management System - Software Requirements Specification and Technical Design |  |  |  |  |  |  |  |  |  |  |  |
| Document identifier | LMS-SRS-001 |  |  |  |  |  |  |  |  |  |  |  |
| Document version | 1.0 |  |  |  |  |  |  |  |  |  |  |  |
| Document status | Draft for Review — not approved |  |  |  |  |  |  |  |  |  |  |  |
| Prepared for | Loan Management System Development Project |  |  |  |  |  |  |  |  |  |  |  |
| Prepared by | Business Analysis and System Design Team |  |  |  |  |  |  |  |  |  |  |  |
| Date | 27 October 2026 |  |  |  |  |  |  |  |  |  |  |  |
| Classification | Confidential — Project Use |  |  |  |  |  |  |  |  |  |  |  |
|  |  | 1.0 | 27 October 2026 | Business Analysis and System Design Team | First complete draft for business-owner, credit, finance, technical and testing review |  |  |  |  |  |  |  |
|  |  |  |  |  |  | Business Owner (Sponsor) |  |  |  |  |  |  |
|  |  |  |  |  |  | Head of Credit |  |  |  |  |  |  |
|  |  |  |  |  |  | Finance / Accountant |  |  |  |  |  |  |
|  |  |  |  |  |  | Compliance or legal adviser |  |  |  |  |  |  |
|  |  |  |  |  |  | Development Lead |  |  |  |  |  |  |
|  |  |  |  |  |  |  |  |  |  | Confirmed requirement | C | Stated in the project brief; detailed behaviour subject to review |
|  |  |  |  |  |  |  |  |  |  | Proposed requirement | P | Added by the analysis team for completeness or control |
|  |  |  |  |  |  |  |  |  |  | Assumption | A-nn | Provisional fact with a practical default (Section 4.1) |
|  |  |  |  |  |  |  |  |  |  | Decision requiring business-owner confirmation | D-nn | Recommended default, alternatives and consequences (Section 25.1) |
|  |  |  |  |  |  |  |  |  |  | Legal, regulatory or accounting item to verify | V-nn | Must be verified against current Cambodian requirements by qualified professionals (Section 25.2) |
|  |  |  |  |  |  |  |  |  |  | Illustrative | Illustrative | Example amounts and rates, not legal or recommended values |

### 2. Business Objectives
| ID | Objective | Indicative measure (to be agreed) |
|---|---|---|
| BO-01 | Manage borrower information centrally | One record per borrower; duplicates reviewed; sensitive data protected |
| BO-02 | Receive and evaluate applications | Every loan traceable to an assessed and approved application |
| BO-03 | Configure loan products and lending policies | All terms configured through approved product versions |
| BO-04 | Calculate repayment schedules accurately | 100 % of verified calculation cases pass; schedules reconcile to principal |
| BO-05 | Record disbursements and repayments | All transactions receipted, allocated and posted atomically |
| BO-06 | Track principal, interest, fees and penalties | Component balances available for any date |
| BO-07 | Identify overdue loans and delinquent borrowers | DPD and buckets updated daily |
| BO-08 | Manage collateral and documents | Collateral status, value and custody known; releases controlled |
| BO-09 | Generate agreements, receipts and statements | Bilingual documents from approved templates; executed versions preserved |
| BO-10 | Maintain reliable accounting records | Loan ledger reconciles to GL daily with zero differences |
| BO-11 | Monitor portfolio quality and collections | PAR, aging and collection performance available by branch and officer |
| BO-12 | Produce management and authorised regulatory reports | Defined report catalogue; regulatory formats after confirmation |
| BO-13 | Maintain a complete audit trail | Every financial transaction and decision audited |
| BO-14 | Control access and approval authority | Maker-checker and limits enforced on all sensitive actions |

### 3.3 Lending Business Models and Configuration
| Model | Typical configuration | Modules emphasised | Notes |
|---|---|---|---|
| Small private lender | Few products; monthly reducing-balance or flat; cash repayments; simplified approvals | Core, PAY, COLL | Reduced-SoD mode (D-13) may be needed |
| Microfinance institution | Many branches; weekly/monthly; strict maker-checker; PAR; classification and provisioning | All core, ACC, RPT | Regulatory classification, provisioning and reporting to verify (V-09, V-11) |
| Credit company | Secured loans; collateral valuation and custody | CLT, ACC | Collateral enforcement rules (V-04) |
| Cooperative | Member loans; possible interest rebates | Core | Member eligibility rules |
| Pawnshop | Short-term pawn loans; item custody; redemption; unredeemed items | PWN, CLT | Pawn-specific legal process (V-04) |
| Employee or customer loans | Simple products; possibly interest-free; salary-based repayment | Core | Payroll deduction out of scope (manual) |

### 4.1 Assumptions
| ID | Assumption and practical default |
|---|---|
| A-01 | Initial deployment: one company, up to 20 branches and 40,000 active loans (Workload W1) |
| A-02 | Most loans are single-currency (USD or KHR); a loan is disbursed and repaid in its own currency; cross-currency payments are converted at the recorded rate |
| A-03 | Default interest method is reducing balance with equal installments, monthly, 30/360 periodic rate (D-02) |
| A-04 | Rounding is half-up to the currency minor unit, final installment absorbs differences (D-03) |
| A-05 | Repayments are in arrears; first due date one period after disbursement unless set otherwise |
| A-06 | Default waterfall: penalties → fees → interest → principal, oldest installment first (D-04) |
| A-07 | Built-in ledger is the book of record for small lenders; larger institutions may export to existing accounting software (D-12) |
| A-08 | Staff are online; no offline collection in MVP |
| A-09 | End-of-day processing runs once per business day after branch closing |
| A-10 | Migration covers active loans (as of a cut-over date with opening balances and remaining schedule) and borrowers |

### 5.2 Permission Matrix (proposed default)
| Permission | SYSADMIN | OWNER | BRMGR | LOANOFF | CRANALYST | CREDAPPR | CASHIER | ACCT | COLLOFF | CLTOFF | AUDITOR | READONLY |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Manage users and roles | ● | ○ approve | — | — | — | — | — | — | — | — | ○ view | — |
| Configure products | — | ● approve | ○ propose | — | ○ propose | ○ approve | — | ○ accounting | — | — | ○ view | — |
| Borrowers (incl. ID data) | — | ● | ● | ● | ○ view | ○ view | ○ basic | ○ basic | ○ assigned | ○ basic | ○ view | ○ basic |
| Create/submit applications | — | ○ | ○ | ● | — | — | — | — | — | — | — | — |
| Credit assessment | — | ○ | ○ | — | ● | ○ view | — | — | — | — | ○ view | — |
| Approve applications | — | ● | ○ limit | — | — | ○ limit | — | — | — | — | — | — |
| Exception approval | — | ● | ○ limit | — | — | ○ limit | — | — | — | — | — | — |
| Generate and execute agreements | — | ○ | ● | ● | — | — | — | — | — | — | ○ view | — |
| Collateral register and release | — | ● | ○ approve | ○ link | — | — | — | — | — | ● | ○ view | — |
| Request disbursement | — | ○ | ○ | ● | — | — | — | — | — | — | — | — |
| Authorise disbursement | — | ● | ○ limit | — | — | ○ limit | — | — | — | — | — | — |
| Confirm (pay) disbursement | — | — | — | — | — | — | ● | ● bank | — | — | — | — |
| Record repayments | — | — | ○ | — | — | — | ● | ● | ○ field (if enabled) | — | — | — |
| Reverse repayments | — | ● approve | ○ approve | — | — | — | — | ○ request | — | — | — | — |
| Waive fees/penalties | — | ● | ○ limit | ○ request | — | — | — | ○ request | ○ request | — | — | — |
| Collection activities | — | ○ | ● | ○ own borrowers | — | — | — | — | ● assigned | — | ○ view | — |
| Restructuring | — | ● | ○ limit | ○ request | ○ assess | ○ limit | — | ○ review | ○ request | — | ○ view | — |
| Early settlement and closure | — | ○ | ● | ○ quote | — | — | ● | ● | — | ○ release | ○ view | — |
| Write-off | — | ● approve | ○ propose | — | — | — | — | ○ prepare | — | — | ○ view | — |
| Journals and period close | — | ● approve | — | — | — | — | — | ● | — | — | ○ view | — |
| Reports and exports | ○ technical | ● | ○ branch | ○ own | ○ credit | ○ credit | ○ cash | ● | ○ collections | ○ collateral | ● | ○ |
| Audit logs | ○ technical | ● | ○ branch | — | — | — | — | — | — | — | ● | — |

### 5.3 Separation of Duties and Prevention of Unauthorised Actions
| Action | Maker | Checker | Additional controls |
|---|---|---|---|
| Loan approval | Loan Officer (create), Credit Analyst (assess) | Credit Approver/Branch Manager within limit (≠ maker, ≠ analyst) | Escalation above limits; exception approval; decision record with versions |
| Disbursement | Loan Officer (request) | Branch Manager/Approver (authorise, ≠ requester); Cashier/Accountant (execute) | Conditions check; Σ disbursed ≤ contractual principal; idempotency; atomic posting |
| Repayment reversal | Accountant (request with reason) | Branch Manager/Owner (≠ requester) | Original kept; reversal record; recalculation; audit; control report |
| Backdated payment beyond window | Cashier/Accountant | Branch Manager | Value-date recalculation; audit |
| Fee/penalty waiver | Officer/Accountant | Branch Manager within limit | Waiver record; reason |
| Restructuring and write-off | Loan Officer/Accountant | Approver within limit; Owner for write-off | New versions; accounting entries; review (V-09) |
| Manual journal | Accountant | Owner or second accountant | Balanced; period open |
| Product version | Product owner | Second approver | Effective-dated; immutable once active |
| Financial permission grant | System Administrator | Owner | No self-grant; access review |

### 6.0 Structure, Conventions and Summary
| Section | Module | Name | Must | Should | Could | Confirmed (C) | Proposed (P) | Total |
|---|---|---|---|---|---|---|---|---|
| 6.1 | AUTH | Authentication, Users and Access Control | 11 | 1 | 0 | 11 | 1 | 12 |
| 6.2 | ORG | Company, Branch and System Configuration | 8 | 1 | 0 | 8 | 1 | 9 |
| 6.3 | DSH | Dashboards | 2 | 4 | 0 | 6 | 0 | 6 |
| 6.4 | BOR | Borrower Management | 11 | 2 | 0 | 13 | 0 | 13 |
| 6.5 | PRD | Loan Product Configuration | 10 | 1 | 0 | 10 | 1 | 11 |
| 6.6 | APP | Loan Application | 9 | 3 | 0 | 12 | 0 | 12 |
| 6.7 | CRA | Credit Assessment and Approval | 10 | 2 | 0 | 12 | 0 | 12 |
| 6.8 | AGR | Loan Agreements and Document Generation | 6 | 1 | 0 | 7 | 0 | 7 |
| 6.9 | CLT | Collateral and Guarantor Management | 8 | 2 | 0 | 10 | 0 | 10 |
| 6.10 | DISB | Loan Disbursement | 10 | 0 | 1 | 11 | 0 | 11 |
| 6.11 | CALC | Repayment Schedule and Interest Engine | 13 | 0 | 1 | 13 | 1 | 14 |
| 6.12 | PAY | Repayment Collection | 12 | 1 | 0 | 12 | 1 | 13 |
| 6.13 | LOAN | Loan Account and Outstanding Balances | 11 | 0 | 0 | 11 | 0 | 11 |
| 6.14 | COLL | Delinquency and Collection Management | 9 | 2 | 0 | 10 | 1 | 11 |
| 6.15 | RST | Loan Rescheduling and Restructuring | 9 | 0 | 1 | 10 | 0 | 10 |
| 6.16 | CLS | Early Repayment and Loan Closure | 9 | 0 | 0 | 9 | 0 | 9 |
| 6.17 | PEN | Late Fees, Penalties and Waivers | 9 | 0 | 0 | 9 | 0 | 9 |
| 6.18 | ACC | Accounting and General Ledger | 12 | 2 | 0 | 13 | 1 | 14 |
| 6.19 | RPT | Reports and Analytics | 8 | 0 | 0 | 8 | 0 | 8 |
| 6.20 | NTF | Notifications and Reminders | 6 | 1 | 0 | 7 | 0 | 7 |
| 6.21 | FIL | Documents and Files | 5 | 1 | 0 | 6 | 0 | 6 |
| 6.22 | AUD | Audit and Internal Control | 5 | 1 | 0 | 5 | 1 | 6 |
| 6.23 | PWN | Pawn-Backed Loan Extension | 0 | 0 | 7 | 6 | 1 | 7 |
|  |  | Total | 193 | 25 | 10 | 219 | 9 | 228 |

### 6.1 Module AUTH: Authentication, Users and Access Control
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | AUTH — Authentication, Users and Access Control |  |  |  |  |  |  |  |
| Business purpose | Ensure only identified, authorised staff use the system within their branches, permissions and approval limits, with financial authority separated from administration and maker-checker controls on sensitive actions. |  |  |  |  |  |  |  |
| Actors and user roles | All users; SYSADMIN (accounts, roles); OWNER (approve financial permissions and approval limits) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-14 |  |  |  |  |  |  |  |
| Preconditions | Bootstrap administrator and owner accounts; permission catalogue seeded. |  |  |  |  |  |  |  |
| Main workflow | (1) Administrator creates a user, assigns roles and branch access. (2) Financial permissions and approval limits approved by the Owner. (3) User activates account and sets password (MFA if required). (4) Each request is checked for permission, branch scope, approval limit, record state and maker-checker rules. (5) Sign-out or session expiry. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Password reset; A2 Lockout after failed attempts; A3 Temporary delegation of approval authority with start and end dates; Self-grant attempt rejected and alerted; Deactivation revokes sessions immediately |  |  |  |  |  |  |  |
| Validation rules | Unique username and email; Password policy (≥ 12 characters, breached-password check); Grants cannot exceed the granter’s own permissions |  |  |  |  |  |  |  |
| Business rules | BR-SEC-001, BR-SEC-002, BR-SEC-003, BR-SEC-004, BR-AUD-001 |  |  |  |  |  |  |  |
| Expected results | No user can perform an action outside their permission, branch, limit or maker-checker constraints. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | users, roles, permissions, user_roles, role_permissions, user_branch_access, approval_limits, delegations, user_sessions, login_history |  |  |  |  |  |  |  |
| API groups | /api/v1/auth, /api/v1/users, /api/v1/roles |  |  |  |  |  |  |  |
| Screens | PG-01, PG-02, PG-21 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.1: AT-AUTH-01, AT-AUTH-02, AT-AUTH-03 |  |  |  |  |  |  |  |
|  |  | FR-AUTH-001 | Sign in and sign out | The system shall authenticate users with username or email and password, issue a 15-minute access token and rotating refresh token (HttpOnly cookie), and revoke both on sign-out. | All | Must / C | BR-SEC-001 | AT-AUTH-101 |
|  |  | FR-AUTH-002 | Password storage and reset | The system shall store Argon2id password hashes, enforce the password policy, and provide single-use reset links valid 30 minutes with neutral responses. | All | Must / C | — | AT-AUTH-102 |
|  |  | FR-AUTH-003 | Account activation and deactivation | The system shall activate accounts by invitation and deactivate immediately with session revocation, retaining history. | SYSADMIN | Must / C | BR-AUD-001 | AT-AUTH-103 |
|  |  | FR-AUTH-004 | Roles and permissions | The system shall provide the 12 default roles and custom roles composed from the permission catalogue. | SYSADMIN | Must / C | BR-SEC-002 | AT-AUTH-104 |
|  |  | FR-AUTH-005 | Branch-level restrictions | The system shall restrict data and actions to assigned branches; head-office roles may receive all-branch scope explicitly. | System | Must / C | BR-SEC-001 | AT-AUTH-01 |
|  |  | FR-AUTH-006 | Approval limits and delegation | The system shall store approval limits per user or role by action (loan approval amount, exception approval, waiver amount, write-off, reversal, restructuring) and product, and support time-bound delegation. | OWNER | Must / C | BR-SEC-003 | AT-AUTH-105 |
|  |  | FR-AUTH-007 | Separation of administration and finance | The system shall require Owner approval before financial permissions take effect and shall not grant administrators financial permissions by default. | OWNER | Must / C | BR-SEC-002 | AT-AUTH-03 |
|  |  | FR-AUTH-008 | Maker-checker enforcement | The system shall prevent the same user from performing incompatible actions on the same record (create and approve application, assess and approve, request and authorise disbursement, request and approve reversal, prepare and post manual journal). | System | Must / C | BR-SEC-003 | AT-AUTH-02 |
|  |  | FR-AUTH-009 | Session management | The system shall enforce idle (30 min) and absolute (12 h) timeouts and allow session listing and revocation. | All | Must / C | — | AT-AUTH-106 |
|  |  | FR-AUTH-010 | Login history and failed-login monitoring | The system shall record sign-in attempts with result, IP and device, lock accounts after 5 failures in 15 minutes, and alert on repeated failures across accounts. | SYSADMIN | Must / C | BR-AUD-001 | AT-AUTH-107 |
|  |  | FR-AUTH-011 | Optional MFA | The system shall support TOTP MFA, mandatory by role (recommended for approvers, cashiers, accountants, administrators and owner). | All | Should / P | — | AT-AUTH-108 |
|  |  | FR-AUTH-012 | Server-side authorisation | The system shall evaluate all permissions in the backend on every request. | System | Must / C | BR-SEC-001 | AT-AUTH-01 |

### 6.2 Module ORG: Company, Branch and System Configuration
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | ORG — Company, Branch and System Configuration |  |  |  |  |  |  |  |
| Business purpose | Configure companies, branches, currencies, exchange rates, holiday calendars, document numbering, templates and system parameters used by all modules. |  |  |  |  |  |  |  |
| Actors and user roles | OWNER (approve); SYSADMIN (technical); ACCT (currencies, rates, accounting settings) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-03, BO-14 |  |  |  |  |  |  |  |
| Preconditions | Company created at installation. |  |  |  |  |  |  |  |
| Main workflow | (1) Configure company profile and licence type (EN/KM). (2) Create branches with codes and cash points. (3) Configure currencies and exchange-rate entry. (4) Configure business-day calendars and holidays. (5) Configure numbering sequences and document templates. (6) Configure feature modules (pawn, collateral, guarantors, accounting). |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Additional company with isolation (optional); Changing numbering after issue starts a new sequence version |  |  |  |  |  |  |  |
| Validation rules | Codes unique; Rates > 0 with effective dates; Holiday dates unique per calendar |  |  |  |  |  |  |  |
| Business rules | BR-CALC-004, BR-DOC-001 |  |  |  |  |  |  |  |
| Expected results | All calculations and documents use configured, effective-dated settings. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | companies, branches, currencies, exchange_rates, holiday_calendars, holidays, document_sequences, document_templates, system_settings, feature_flags |  |  |  |  |  |  |  |
| API groups | /api/v1/companies, /api/v1/branches, /api/v1/exchange-rates, /api/v1/holiday-calendars, /api/v1/settings |  |  |  |  |  |  |  |
| Screens | PG-22 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.2: AT-ORG-01 |  |  |  |  |  |  |  |
|  |  | FR-ORG-001 | Company profile | The system shall maintain company legal and trading names (EN/KM), registration and licence references as entered, addresses, logo, base and functional currency. | OWNER | Must / C | — | AT-ORG-101 |
|  |  | FR-ORG-002 | Branches | The system shall maintain branches with code, names, address, manager, cash points and holiday calendar. | OWNER | Must / C | — | AT-ORG-102 |
|  |  | FR-ORG-003 | Currencies and precision | The system shall support USD (2 decimals) and KHR (0 decimals, optional rounding increment such as 100 riel) and record precision per currency. | ACCT | Must / C | BR-CALC-003 | AT-ORG-103 |
|  |  | FR-ORG-004 | Exchange rates | The system shall store exchange rates with source, effective date and user; transactions store the rate used. | ACCT | Must / C | — | AT-ORG-104 |
|  |  | FR-ORG-005 | Business-day calendars | The system shall maintain weekend definitions and holidays per calendar; holidays are entered each year from official announcements, not hard-coded. | SYSADMIN | Must / C | BR-CALC-004 | AT-ORG-01 |
|  |  | FR-ORG-006 | Document numbering | The system shall configure sequences for customer codes, application references, loan account numbers, receipts, disbursement and journal numbers by company, branch and year. | SYSADMIN | Must / C | BR-DOC-001 | AT-ORG-105 |
|  |  | FR-ORG-007 | Cambodian addresses | The system shall store addresses as house, street, village, commune/sangkat, district/khan, province/city in EN and KM. | SYSADMIN | Must / C | — | AT-ORG-106 |
|  |  | FR-ORG-008 | Localisation | The system shall configure default language, DD/MM/YYYY dates, number formats and Asia/Phnom_Penh time zone. | SYSADMIN | Must / C | — | AT-ORG-107 |
|  |  | FR-ORG-009 | Feature modules | The system shall enable or disable optional modules (collateral, guarantors, pawn, built-in accounting, credit bureau) per company. | OWNER | Should / P | — | AT-ORG-108 |

### 6.3 Module DSH: Dashboards
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | DSH — Dashboards |  |  |  |  |  |  |  |
| Business purpose | Provide management, loan officer, collection and cashier dashboards with defined formulas, sources, date ranges and permissions. |  |  |  |  |  |  |  |
| Actors and user roles | OWNER, BRMGR, LOANOFF, COLLOFF, CASHIER, ACCT |  |  |  |  |  |  |  |
| Priority | Should Have |  |  |  |  |  |  |  |
| Business objectives | BO-11 |  |  |  |  |  |  |  |
| Preconditions | Data available; user scope known. |  |  |  |  |  |  |  |
| Main workflow | (1) User opens dashboard. (2) Backend selects widgets by role and scope. (3) Metrics calculated per Section 18.1 definitions. (4) Drill-down to lists. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Filter by branch, product, officer, date; Widget timeout shows “temporarily unavailable” |  |  |  |  |  |  |  |
| Validation rules | Financial widgets only with permission |  |  |  |  |  |  |  |
| Business rules | BR-RPT-001 |  |  |  |  |  |  |  |
| Expected results | Dashboard values equal report values for the same filters and date. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | (read) loans, loan_transactions, repayment_installments, loan_applications, collection_activities, loan_balance_snapshots |  |  |  |  |  |  |  |
| API groups | /api/v1/dashboards/{type} |  |  |  |  |  |  |  |
| Screens | PG-03, PG-13 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.3: AT-DSH-01 |  |  |  |  |  |  |  |
|  |  | FR-DSH-001 | Management dashboard | The system shall show active loans, outstanding principal, cumulative disbursed, cumulative repayments, current-period disbursements and collections, overdue balance, PAR, delinquent loans, pending applications, loans awaiting approval, upcoming repayments, collection performance, branch and product performance and portfolio trends. | OWNER | Should / C | BR-RPT-001 | AT-DSH-01 |
|  |  | FR-DSH-002 | Loan officer dashboard | The system shall show assigned borrowers, pending applications, applications needing documents, awaiting decisions, follow-ups and loans requiring review. | LOANOFF | Should / C | BR-SEC-001 | AT-DSH-101 |
|  |  | FR-DSH-003 | Collection dashboard | The system shall show today’s expected collections, overdue installments, borrowers requiring contact, promises due, outcomes and assigned delinquent accounts. | COLLOFF | Should / C | BR-SEC-001 | AT-DSH-102 |
|  |  | FR-DSH-004 | Cashier dashboard | The system shall show today’s disbursements, collections, cash receipts, cash payments and pending cash reconciliation. | CASHIER | Should / C | — | AT-DSH-103 |
|  |  | FR-DSH-005 | Defined metrics | The system shall compute each metric from the formula and source in Section 18.1 and show the definition and as-of time. | System | Must / C | BR-RPT-001 | AT-DSH-01 |
|  |  | FR-DSH-006 | No misleading measures | The system shall label disbursements, collections, outstanding balances and income separately and never present disbursement as revenue or outstanding principal as profit. | System | Must / C | BR-RPT-001 | AT-DSH-104 |

### 6.4 Module BOR: Borrower Management
| Element | Description | Field | Individual | Business | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Module ID and name | BOR — Borrower Management |  |  |  |  |  |  |  |  |  |  |
| Business purpose | Maintain one protected record per individual or business borrower with identification, contacts, employment, income, liabilities, representatives, documents and full credit and repayment history. |  |  |  |  |  |  |  |  |  |  |
| Actors and user roles | LOANOFF (register, maintain); BRMGR (approve sensitive changes, duplicates); CRANALYST (view assessment data) |  |  |  |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |  |  |  |
| Business objectives | BO-01 |  |  |  |  |  |  |  |  |  |  |
| Preconditions | Customer code sequence configured. |  |  |  |  |  |  |  |  |  |  |
| Main workflow | (1) Loan Officer registers borrower as individual or business. (2) System generates customer code and runs duplicate rules. (3) Officer records identification, contacts, addresses, employment, income, liabilities, emergency contacts or representatives, documents. (4) Borrower status Prospect until a loan is approved, then Active. |  |  |  |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Suspected duplicate reviewed; no automatic merge; A2 Change of identification or name via approved change request; Duplicate confirmation required by Branch Manager; Deactivation blocked while loans are open |  |  |  |  |  |  |  |  |  |  |
| Validation rules | Mandatory fields by borrower type (table below); ID number format per document type; Phone format (Cambodian numbers +855); Age check against product eligibility (if date of birth collected) |  |  |  |  |  |  |  |  |  |  |
| Business rules | BR-BOR-001, BR-BOR-002, BR-BOR-003, BR-SEC-004 |  |  |  |  |  |  |  |  |  |  |
| Expected results | Borrower data is complete for lending decisions, unique and protected. |  |  |  |  |  |  |  |  |  |  |
| Workflows | WF-01 |  |  |  |  |  |  |  |  |  |  |
| Database entities | borrowers, borrower_identifications, borrower_addresses, borrower_contacts, borrower_employment, borrower_income_records, borrower_liabilities, borrower_relationships, borrower_notes, complaints |  |  |  |  |  |  |  |  |  |  |
| API groups | /api/v1/borrowers |  |  |  |  |  |  |  |  |  |  |
| Screens | PG-04, PG-05 |  |  |  |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.4: AT-BOR-01, AT-BOR-02 |  |  |  |  |  |  |  |  |  |  |
|  |  | Name (EN), name (KM) | Required (KM required if available) | Legal name required; trading name optional |  |  |  |  |  |  |  |
|  |  | Identification type and number | Required (national ID, passport or other accepted document) | Registration number required; representative ID required |  |  |  |  |  |  |  |
|  |  | Date of birth | Required when products have age eligibility | — |  |  |  |  |  |  |  |
|  |  | Gender | Optional; enabled only if lawfully required (V-05) | — |  |  |  |  |  |  |  |
|  |  | Phone | At least one required | At least one required |  |  |  |  |  |  |  |
|  |  | Address | Residential address required | Registered business address required |  |  |  |  |  |  |  |
|  |  | Occupation / business activity | Required for income-based products | Required |  |  |  |  |  |  |  |
|  |  | Income and liabilities | Required before credit assessment | Financial information required before credit assessment |  |  |  |  |  |  |  |
|  |  | Emergency contact | Recommended | — |  |  |  |  |  |  |  |
|  |  | Authorised representative | — | At least one required |  |  |  |  |  |  |  |
|  |  |  |  |  | FR-BOR-001 | Individual borrower registration | The system shall register individuals with names (EN/KM), identification, date of birth where applicable, gender only where lawfully required, contacts, addresses, occupation, employer and preferred language. | LOANOFF | Must / C | BR-BOR-001 | AT-BOR-101 |
|  |  |  |  |  | FR-BOR-002 | Business borrower registration | The system shall register businesses with legal and trading names, registration and tax identifiers where applicable, business address, activity, financial information and authorised representatives. | LOANOFF | Must / C | BR-BOR-001 | AT-BOR-102 |
|  |  |  |  |  | FR-BOR-003 | Customer code generation | The system shall generate unique customer codes from a configured pattern. | System | Must / C | BR-BOR-001 | AT-BOR-103 |
|  |  |  |  |  | FR-BOR-004 | Identification information | The system shall store identification type, number (encrypted with search hash), issue and expiry dates and document images with restricted access. | LOANOFF | Must / C | BR-SEC-004 | AT-BOR-02 |
|  |  |  |  |  | FR-BOR-005 | Employment, income and liabilities | The system shall record employment or business details, income records with frequency and evidence, and existing liabilities (lender, outstanding, installment). | LOANOFF | Must / C | — | AT-BOR-104 |
|  |  |  |  |  | FR-BOR-006 | Emergency contacts and representatives | The system shall record emergency contacts and authorised representatives with relationship. | LOANOFF | Should / C | — | AT-BOR-105 |
|  |  |  |  |  | FR-BOR-007 | Borrower documents and photographs | The system shall store documents and, where appropriate and lawful, photographs with classification. | LOANOFF | Must / C | BR-FIL-001 | AT-BOR-106 |
|  |  |  |  |  | FR-BOR-008 | Duplicate detection | The system shall apply configurable duplicate rules (ID number, phone, name + date of birth, registration number) on create and update and require Branch Manager confirmation; it shall never merge automatically. | BRMGR | Must / C | BR-BOR-002 | AT-BOR-01 |
|  |  |  |  |  | FR-BOR-009 | Borrower search | The system shall search by customer code, name, phone, identification reference (exact) and loan account number within scope. | All | Must / C | BR-SEC-001 | AT-BOR-107 |
|  |  |  |  |  | FR-BOR-010 | Borrower status | The system shall maintain status (Prospect, Active, Inactive, Blacklisted with reason and approval, Deceased). | BRMGR | Must / C | — | AT-BOR-108 |
|  |  |  |  |  | FR-BOR-011 | History views | The system shall show loan history, repayment history, outstanding balances and credit assessment history per borrower. | All | Must / C | — | AT-BOR-109 |
|  |  |  |  |  | FR-BOR-012 | Notes, complaints and disputes | The system shall record internal notes and complaints or disputes with status and resolution, restricted by permission. | BRMGR | Should / C | BR-SEC-004 | AT-BOR-110 |
|  |  |  |  |  | FR-BOR-013 | Sensitive data controls | The system shall show full identification numbers only to permitted users and log every view. | System | Must / C | BR-SEC-004 | AT-BOR-02 |

### 6.5 Module PRD: Loan Product Configuration
| Element | Description | Category | Terms | Change mechanism | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Module ID and name | PRD — Loan Product Configuration |  |  |  |  |  |  |  |  |  |  |
| Business purpose | Let authorised users configure versioned loan products and lending policies without changing existing loans. |  |  |  |  |  |  |  |  |  |  |
| Actors and user roles | OWNER, CREDAPPR (approve product versions); ACCT (accounting mapping); SYSADMIN (technical) |  |  |  |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |  |  |  |
| Business objectives | BO-03 |  |  |  |  |  |  |  |  |  |  |
| Preconditions | Calculation methods and fee rules available; legal values verified where required (V-01, V-02). |  |  |  |  |  |  |  |  |  |  |
| Main workflow | (1) Product drafted with code, limits, currencies, interest method, rate type, frequencies, grace, fees, penalties, collateral, guarantor, eligibility, approval authority, documents, early repayment, rescheduling and delinquency rules. (2) Test schedules generated from the draft. (3) Second authorised user approves the version. (4) Version activated from effective date. (5) New applications use the version effective on application date (or approval date per setting). |  |  |  |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Product retired: no new applications; A2 New version for future applications only; Editing an active version: rejected; new version required |  |  |  |  |  |  |  |  |  |  |
| Validation rules | Min ≤ max for principal and term; Enabled method/frequency combinations valid (Section 10.2); Rates within configured internal policy bounds; statutory limits verified (V-01) |  |  |  |  |  |  |  |  |  |  |
| Business rules | BR-PRD-001, BR-PRD-002, BR-PRD-003, BR-CALC-001 |  |  |  |  |  |  |  |  |  |  |
| Expected results | Each loan references the product version used and its terms do not change when the product changes. |  |  |  |  |  |  |  |  |  |  |
| Workflows | WF-02 |  |  |  |  |  |  |  |  |  |  |
| Database entities | loan_products, loan_product_versions, product_fees, product_penalty_rules, product_document_requirements, product_approval_matrix |  |  |  |  |  |  |  |  |  |  |
| API groups | /api/v1/loan-products, /api/v1/loan-products/{id}/versions |  |  |  |  |  |  |  |  |  |  |
| Screens | PG-20 |  |  |  |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.5: AT-PRD-01, AT-PRD-02 |  |  |  |  |  |  |  |  |  |  |
|  |  | Fixed at approval (copied to loan_terms_versions) | Principal, currency, term, interest method, nominal rate and day-count, repayment frequency, amortisation method, first due date, grace period, fees, penalty rule version, early repayment terms, collateral and guarantor requirements | Only by formal amendment, rescheduling or restructuring (new terms version, approval, borrower agreement) |  |  |  |  |  |  |  |
|  |  | Amendable by contract | Variable-rate reset (if the contract defines index and margin), due day change, payment method | Amendment workflow |  |  |  |  |  |  |  |
|  |  | Portfolio-level configuration (not contractual) | Delinquency buckets, PAR thresholds, collection assignment rules, reminder schedules, provisioning parameters (if used), report settings | Configuration versioning with approval; applied prospectively |  |  |  |  |  |  |  |
|  |  |  |  |  | FR-PRD-001 | Product definition | The system shall define products with code, names (EN/KM), description, type (personal, business, employee, secured, unsecured, installment, bullet, pawn-backed) and status. | OWNER | Must / C | BR-PRD-001 | AT-PRD-101 |
|  |  |  |  |  | FR-PRD-002 | Limits and currencies | The system shall set minimum and maximum principal and term and permitted currencies per product version. | OWNER | Must / C | — | AT-PRD-102 |
|  |  |  |  |  | FR-PRD-003 | Interest settings | The system shall set interest method, nominal rate (default and permitted range), rate type (fixed or variable with index and margin), day-count convention and rate unit (annual or monthly). | OWNER | Must / C | BR-CALC-001 | AT-PRD-103 |
|  |  |  |  |  | FR-PRD-004 | Repayment settings | The system shall set permitted frequencies, amortisation methods, grace types and lengths, payment timing (in arrears) and business-day adjustment. | OWNER | Must / C | BR-CALC-004 | AT-PRD-02 |
|  |  |  |  |  | FR-PRD-005 | Fees and late charges | The system shall attach versioned fee rules (application, processing, disbursement, collateral, early repayment) and penalty rule versions. | OWNER | Must / C | BR-PEN-001 | AT-PRD-104 |
|  |  |  |  |  | FR-PRD-006 | Collateral, guarantor and eligibility | The system shall define collateral types and minimum coverage ratio, guarantor requirements and eligibility criteria (age, income, borrower type, branch). | OWNER | Must / C | — | AT-PRD-105 |
|  |  |  |  |  | FR-PRD-007 | Approval authority and documents | The system shall define the approval matrix (amount bands, levels, exception rules) and required documents per product. | OWNER | Must / C | BR-SEC-003 | AT-PRD-106 |
|  |  |  |  |  | FR-PRD-008 | Early repayment, rescheduling and delinquency rules | The system shall define early repayment policy (allowed, minimum notice, fee, interest treatment), rescheduling eligibility and delinquency/write-off parameters. | OWNER | Must / C | BR-CLS-001 | AT-PRD-107 |
|  |  |  |  |  | FR-PRD-009 | Versioning and approval | The system shall version product configurations with effective dates and require approval by a second user; active versions are immutable. | OWNER | Must / C | BR-PRD-002 | AT-PRD-01 |
|  |  |  |  |  | FR-PRD-010 | No change to existing loans | The system shall copy contractual terms to the loan at approval so that later product versions do not change existing loans. | System | Must / C | BR-PRD-003 | AT-PRD-01 |
|  |  |  |  |  | FR-PRD-011 | Test schedule preview | The system shall generate sample schedules from a draft product version for review. | OWNER | Should / P | — | AT-PRD-108 |

### 6.6 Module APP: Loan Application
| Element | Description | From | To | Action | Authorised roles | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Module ID and name | APP — Loan Application |  |  |  |  |  |  |  |  |  |  |  |
| Business purpose | Capture, review and track loan applications from draft to decision with document checks, affordability pre-assessment and complete history. |  |  |  |  |  |  |  |  |  |  |  |
| Actors and user roles | LOANOFF (create, submit, withdraw); BRMGR (review); CRANALYST (assess); CREDAPPR (decide); borrower |  |  |  |  |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |  |  |  |  |
| Business objectives | BO-02 |  |  |  |  |  |  |  |  |  |  |  |
| Preconditions | Borrower registered; product version active. |  |  |  |  |  |  |  |  |  |  |  |
| Main workflow | (1) Loan Officer creates draft: borrower, product, amount, term, frequency, purpose. (2) Records income, expenses, existing debts, collateral, guarantors and uploads documents. (3) System runs eligibility and preliminary affordability checks. (4) Officer submits; reference assigned; terms snapshot stored. (5) Review; missing documents requested. (6) Credit assessment (Section 6.7). (7) Approval decision; approved applications become loans in Pending Acceptance. |  |  |  |  |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Withdrawal by borrower; A2 Rejection with reason; resubmission as new version where permitted; A3 Expiry after configured days without decision or acceptance; Exception to policy requires exception approval (Section 6.7) |  |  |  |  |  |  |  |  |  |  |  |
| Validation rules | Amount and term within product limits; Required documents present before Pending Credit Assessment; Borrower eligibility rules |  |  |  |  |  |  |  |  |  |  |  |
| Business rules | BR-APP-001, BR-APP-002, BR-APP-003, BR-SEC-003 |  |  |  |  |  |  |  |  |  |  |  |
| Expected results | Every loan originates from a submitted, assessed and approved application with preserved history. |  |  |  |  |  |  |  |  |  |  |  |
| Workflows | WF-03 |  |  |  |  |  |  |  |  |  |  |  |
| Database entities | loan_applications, application_versions, application_documents, application_collateral, application_guarantors, application_comments, application_status_history |  |  |  |  |  |  |  |  |  |  |  |
| API groups | /api/v1/loan-applications, /submit, /withdraw, /request-documents |  |  |  |  |  |  |  |  |  |  |  |
| Screens | PG-06 |  |  |  |  |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.6: AT-APP-01, AT-APP-02, AT-APP-03 |  |  |  |  |  |  |  |  |  |  |  |
|  |  | Draft | Submitted | Submit | LOANOFF (owner) |  |  |  |  |  |  |  |
|  |  | Submitted | Under Review | Start review | BRMGR, CRANALYST |  |  |  |  |  |  |  |
|  |  | Under Review | Pending Documents | Request documents | BRMGR, CRANALYST |  |  |  |  |  |  |  |
|  |  | Pending Documents | Under Review | Documents provided | LOANOFF |  |  |  |  |  |  |  |
|  |  | Under Review | Pending Credit Assessment | Complete review | BRMGR |  |  |  |  |  |  |  |
|  |  | Pending Credit Assessment | Pending Approval | Submit assessment recommendation | CRANALYST (≠ creator) |  |  |  |  |  |  |  |
|  |  | Pending Approval | Approved / Rejected / Pending Approval (escalated) | Decide / escalate | CREDAPPR within limit (≠ creator, ≠ analyst) |  |  |  |  |  |  |  |
|  |  | Draft, Submitted, Under Review, Pending Documents, Pending Credit Assessment, Pending Approval | Withdrawn | Withdraw | LOANOFF (borrower request) |  |  |  |  |  |  |  |
|  |  | Pending Documents, Approved (not accepted) | Expired | System after configured days | System |  |  |  |  |  |  |  |
|  |  | Rejected | Draft (new version) | Resubmit (if product allows) | LOANOFF |  |  |  |  |  |  |  |
|  |  |  |  |  |  | FR-APP-001 | Create application | The system shall create applications with borrower, product version, requested amount, currency, term, frequency, purpose and branch. | LOANOFF | Must / C | BR-APP-001 | AT-APP-01 |
|  |  |  |  |  |  | FR-APP-002 | Income, expense and debt capture | The system shall record income, household or business expenses and existing debts for assessment. | LOANOFF | Must / C | — | AT-APP-101 |
|  |  |  |  |  |  | FR-APP-003 | Collateral and guarantor information | The system shall link proposed collateral and guarantors to the application. | LOANOFF | Must / C | — | AT-APP-102 |
|  |  |  |  |  |  | FR-APP-004 | Supporting documents and missing-document tracking | The system shall track required documents per product, show missing items and block progress to assessment until required items are provided or waived with approval. | LOANOFF | Must / C | BR-APP-002 | AT-APP-02 |
|  |  |  |  |  |  | FR-APP-005 | Preliminary affordability | The system shall calculate a preliminary installment using the product’s engine and a debt-service ratio for information before submission. | LOANOFF | Should / C | — | AT-APP-103 |
|  |  |  |  |  |  | FR-APP-006 | Application reference | The system shall assign a unique application reference at submission. | System | Must / C | BR-DOC-001 | AT-APP-104 |
|  |  |  |  |  |  | FR-APP-007 | Submission snapshot | The system shall store an immutable snapshot of submitted terms and data as an application version. | System | Must / C | BR-APP-001 | AT-APP-03 |
|  |  |  |  |  |  | FR-APP-008 | Status workflow | The system shall enforce the transition table and authorised roles for each action. | System | Must / C | BR-APP-003 | AT-APP-01, AT-APP-02 |
|  |  |  |  |  |  | FR-APP-009 | Comments | The system shall record comments by stage, visible according to permission. | All | Should / C | — | AT-APP-105 |
|  |  |  |  |  |  | FR-APP-010 | Withdrawal, rejection and resubmission | The system shall record withdrawals and rejections with reasons and allow resubmission as a new version where the product permits. | LOANOFF | Must / C | — | AT-APP-03 |
|  |  |  |  |  |  | FR-APP-011 | Expiry | The system shall expire applications after configured inactivity or when approved terms are not accepted within the validity period. | System | Should / C | — | AT-APP-106 |
|  |  |  |  |  |  | FR-APP-012 | Application history | The system shall display full history of versions, statuses, decisions and documents. | All | Must / C | BR-AUD-001 | AT-APP-107 |

### 6.7 Module CRA: Credit Assessment and Approval
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | CRA — Credit Assessment and Approval |  |  |  |  |  |  |  |
| Business purpose | Assess repayment capacity and risk with configurable rules and checklists, record analyst recommendations separately from approval decisions, and enforce approval limits, escalation and maker-checker. |  |  |  |  |  |  |  |
| Actors and user roles | CRANALYST (assess, recommend); CREDAPPR (approve, reject, escalate); OWNER (exception approval) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-02, BO-14 |  |  |  |  |  |  |  |
| Preconditions | Application in Pending Credit Assessment with required documents. |  |  |  |  |  |  |  |
| Main workflow | (1) Analyst reviews income and expenses (household or business), existing debts and internal repayment history. (2) System calculates debt-service and affordability metrics per configured rules. (3) Analyst completes checklist, assigns risk classification and recommends (approve, approve with conditions, reject) with rationale. (4) Approver(s) decide within limits: approve, conditionally approve, reject, or escalate. (5) Exceptions to policy require exception approval at configured level. (6) Approved terms recorded and loan account created in Pending Acceptance. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Request more information (back to Pending Documents); A2 Approver changes amount or term within authority (counter-offer) with reason; Limit exceeded: escalate; Credit bureau data used only where authorised and consented (V-07) |  |  |  |  |  |  |  |
| Validation rules | Approver ≠ creator and ≠ analyst; Approved amount ≤ approver limit (aggregate exposure to borrower considered if configured); Conditions recorded with due stage (before disbursement, after) |  |  |  |  |  |  |  |
| Business rules | BR-CRA-001, BR-CRA-002, BR-CRA-003, BR-SEC-003 |  |  |  |  |  |  |  |
| Expected results | Every approval is traceable to an assessment version, decision maker, reasons and conditions. |  |  |  |  |  |  |  |
| Workflows | WF-04 |  |  |  |  |  |  |  |
| Database entities | credit_assessments, assessment_items, risk_classifications, approval_decisions, application_conditions, policy_exceptions |  |  |  |  |  |  |  |
| API groups | /api/v1/credit-assessments, /api/v1/approvals |  |  |  |  |  |  |  |
| Screens | PG-07, PG-08 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.7: AT-CRA-01, AT-CRA-02, AT-CRA-03 |  |  |  |  |  |  |  |
|  |  | FR-CRA-001 | Income and expense assessment | The system shall record verified income and expenses with evidence and calculate net disposable income. | CRANALYST | Must / C | — | AT-CRA-101 |
|  |  | FR-CRA-002 | Existing debt and debt-service calculation | The system shall calculate DSR including the proposed installment from the calculation engine. | System | Must / C | BR-CRA-001 | AT-CRA-03 |
|  |  | FR-CRA-003 | Credit history | The system shall show internal repayment history and, where authorised and consented, external credit bureau results (Phase 7). | CRANALYST | Should / C | — | AT-CRA-102 |
|  |  | FR-CRA-004 | Configurable assessment rules and checklist | The system shall evaluate configurable rules (thresholds, knock-out criteria) and checklists per product and show pass, warning or fail. | System | Must / C | BR-CRA-001 | AT-CRA-103 |
|  |  | FR-CRA-005 | Risk classification | The system shall assign an internal risk grade per configured scheme. | CRANALYST | Should / C | — | AT-CRA-104 |
|  |  | FR-CRA-006 | Analyst recommendation | The system shall record the analyst recommendation and rationale as a versioned assessment, distinct from the approval decision. | CRANALYST | Must / C | BR-CRA-002 | AT-CRA-105 |
|  |  | FR-CRA-007 | Approval decisions within limits | The system shall allow approve, conditional approve, reject and escalate decisions only within the approver’s limits and route to the next level otherwise. | CREDAPPR | Must / C | BR-SEC-003 | AT-CRA-01 |
|  |  | FR-CRA-008 | Multi-level approval | The system shall support multi-level approval according to the product approval matrix. | CREDAPPR | Must / C | BR-SEC-003 | AT-CRA-01 |
|  |  | FR-CRA-009 | Conditions | The system shall record conditions with stage (pre-disbursement or post-disbursement) and track their fulfilment. | CREDAPPR | Must / C | BR-DISB-001 | AT-CRA-106 |
|  |  | FR-CRA-010 | Exception approval | The system shall flag policy exceptions and require approval by the configured exception authority with reason. | OWNER | Must / C | BR-CRA-003 | AT-CRA-107 |
|  |  | FR-CRA-011 | Maker-checker | The system shall prevent the application creator or the analyst from approving the same application. | System | Must / C | BR-SEC-003 | AT-CRA-02 |
|  |  | FR-CRA-012 | Decision record | The system shall record decision maker, timestamp, outcome, reason, conditions, previous status and application and assessment versions. | System | Must / C | BR-CRA-002 | AT-CRA-108 |

### 6.8 Module AGR: Loan Agreements and Document Generation
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | AGR — Loan Agreements and Document Generation |  |  |  |  |  |  |  |
| Business purpose | Generate loan agreements and related documents from approved data using versioned bilingual templates and preserve the exact executed version. |  |  |  |  |  |  |  |
| Actors and user roles | LOANOFF (generate, record signing); BRMGR (verify); borrower, guarantor |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-09 |  |  |  |  |  |  |  |
| Preconditions | Loan approved with terms version and proposed schedule. |  |  |  |  |  |  |  |
| Main workflow | (1) System generates agreement, schedule, disbursement authorisation and other documents from templates. (2) Borrower (and guarantors) review and sign or acknowledge. (3) Signed copy uploaded; executed version locked with hash. (4) Loan moves from Pending Acceptance to Accepted. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Borrower declines terms: loan cancelled; A2 Regeneration before signing after approved correction (new document version); Electronic signature validity not assumed (V-06) |  |  |  |  |  |  |  |
| Validation rules | Document data equals approved terms and schedule version; Template version approved |  |  |  |  |  |  |  |
| Business rules | BR-DOC-001, BR-DOC-002, BR-LOAN-001 |  |  |  |  |  |  |  |
| Expected results | The executed agreement, its template version and the data used are preserved and reproducible. |  |  |  |  |  |  |  |
| Workflows | WF-05 |  |  |  |  |  |  |  |
| Database entities | document_templates, generated_documents, document_signatures |  |  |  |  |  |  |  |
| API groups | /api/v1/loans/{loan_id}/documents, /accept-terms |  |  |  |  |  |  |  |
| Screens | PG-09 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.8: AT-AGR-01, AT-AGR-02 |  |  |  |  |  |  |  |
|  |  | FR-AGR-001 | Document types | The system shall generate loan agreement, repayment schedule, disbursement authorisation, borrower acknowledgement, collateral receipt, guarantor agreement, payment receipt, loan statement, restructuring agreement and closure confirmation. | LOANOFF | Must / C | — | AT-AGR-101 |
|  |  | FR-AGR-002 | Bilingual templates | The system shall manage versioned templates in Khmer, English or bilingual layout with approval. | BRMGR | Must / C | — | AT-AGR-102 |
|  |  | FR-AGR-003 | Required content | The system shall include borrower details, loan account number, principal, interest terms, fees, frequency, schedule, due dates, penalties, collateral, signature fields and document version. | System | Must / C | BR-DOC-002 | AT-AGR-02 |
|  |  | FR-AGR-004 | Executed version preservation | The system shall store the executed PDF, template version, data snapshot and SHA-256 hash; executed documents cannot be replaced. | System | Must / C | BR-DOC-002 | AT-AGR-01 |
|  |  | FR-AGR-005 | Signing and acknowledgement | The system shall record signing date, signatories and method (wet signature upload or electronic acknowledgement, the latter subject to legal validation, V-06). | LOANOFF | Must / C | — | AT-AGR-103 |
|  |  | FR-AGR-006 | Accept terms action | The system shall move the loan to Accepted only after the executed agreement is recorded. | LOANOFF | Must / C | BR-LOAN-001 | AT-AGR-104 |
|  |  | FR-AGR-007 | Document regeneration | The system shall regenerate unsigned documents as new versions when approved data changes; signed versions remain. | LOANOFF | Should / C | — | AT-AGR-105 |

### 6.9 Module CLT: Collateral and Guarantor Management
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | CLT — Collateral and Guarantor Management |  |  |  |  |  |  |  |
| Business purpose | Register, value, hold, link, substitute and release collateral, and manage guarantors, with controls preventing release before obligations are settled. |  |  |  |  |  |  |  |
| Actors and user roles | CLTOFF (register, custody, release); LOANOFF (link); CREDAPPR, BRMGR (approve valuations above thresholds, substitutions, exceptional releases) |  |  |  |  |  |  |  |
| Priority | Should Have |  |  |  |  |  |  |  |
| Business objectives | BO-08 |  |  |  |  |  |  |  |
| Preconditions | Collateral module enabled; collateral types configured. |  |  |  |  |  |  |  |
| Main workflow | (1) Collateral registered with type, description, identifiers, owner and documents. (2) Ownership verified; valuation recorded (date, method, valuer, value, documents). (3) Collateral linked to application/loan with pledged value and coverage ratio. (4) Custody recorded for movable items (location, movements). (5) On loan closure, release authorised and recorded; item returned with acknowledgement. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Revaluation at configured intervals or on events; A2 Substitution with approval; A3 Reuse for another loan (cross-collateral) only if released or explicitly allowed; A4 Guarantor registration and release; Release while obligations outstanding: blocked unless authorised exception recorded |  |  |  |  |  |  |  |
| Validation rules | Collateral identifiers unique per type (e.g., plate number, land title reference); Valuation date not in future; Coverage ratio ≥ product minimum or exception approved |  |  |  |  |  |  |  |
| Business rules | BR-CLT-001, BR-CLT-002, BR-CLT-003, BR-SEC-003 |  |  |  |  |  |  |  |
| Expected results | Collateral status, location and value are known and releases are controlled. |  |  |  |  |  |  |  |
| Workflows | WF-06 |  |  |  |  |  |  |  |
| Database entities | collateral_assets, collateral_valuations, loan_collateral, collateral_movements, guarantors, loan_guarantors |  |  |  |  |  |  |  |
| API groups | /api/v1/collateral, /api/v1/collateral/{id}/valuations, /release, /api/v1/guarantors |  |  |  |  |  |  |  |
| Screens | PG-17 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.9: AT-CLT-01, AT-CLT-02 |  |  |  |  |  |  |  |
|  |  | FR-CLT-001 | Collateral registration | The system shall register collateral with type, description, identification references, owner, location and documents. | CLTOFF | Must / C | BR-CLT-001 | AT-CLT-101 |
|  |  | FR-CLT-002 | Ownership verification | The system shall record ownership verification evidence and verifier. | CLTOFF | Must / C | — | AT-CLT-102 |
|  |  | FR-CLT-003 | Valuation and revaluation | The system shall record valuations (value, currency, date, method, valuer, documents) and flag collateral needing revaluation. | CLTOFF | Must / C | BR-CLT-002 | AT-CLT-103 |
|  |  | FR-CLT-004 | Loan linkage and coverage | The system shall link collateral to loans with pledged value and calculate coverage ratio = pledged value ÷ outstanding exposure. | LOANOFF | Must / C | — | AT-CLT-104 |
|  |  | FR-CLT-005 | Custody and movements | The system shall record custody location and every movement (in, transfer, out) with responsible person and date. | CLTOFF | Must / C | — | AT-CLT-105 |
|  |  | FR-CLT-006 | Release control | The system shall release collateral only after loan obligations are settled, or with an authorised exception (reason, approver), and record a release receipt. | CLTOFF | Must / C | BR-CLT-003 | AT-CLT-01 |
|  |  | FR-CLT-007 | Substitution and reuse | The system shall support substitution with approval and prevent reuse of collateral pledged to an open loan unless cross-collateralisation is approved. | BRMGR | Should / C | BR-CLT-001 | AT-CLT-02 |
|  |  | FR-CLT-008 | Collateral history | The system shall keep collateral history of statuses, valuations, links and movements. | All | Must / C | BR-AUD-001 | AT-CLT-106 |
|  |  | FR-CLT-009 | Guarantors | The system shall register guarantors (details, relationship, contacts, guarantee amount or scope, documents, approval status) and link them to loans. | LOANOFF | Must / C | — | AT-CLT-107 |
|  |  | FR-CLT-010 | Guarantee release | The system shall release guarantees on settlement or by approved amendment. | BRMGR | Should / C | — | AT-CLT-108 |

### 6.10 Module DISB: Loan Disbursement
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | DISB — Loan Disbursement |  |  |  |  |  |  |  |
| Business purpose | Disburse approved loans only when conditions are met, with authorisation, duplicate prevention, fee deduction and atomic posting. |  |  |  |  |  |  |  |
| Actors and user roles | LOANOFF (request); BRMGR or CREDAPPR (authorise); CASHIER or ACCT (execute and confirm) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-04 |  |  |  |  |  |  |  |
| Preconditions | Loan Accepted; pre-disbursement conditions met; collateral pledged where required. |  |  |  |  |  |  |  |
| Main workflow | (1) Disbursement requested with date, method, amount, fees to deduct. (2) Checks: conditions, collateral, limits (Σ disbursed ≤ contractual principal), currency. (3) Authorised by a different user. (4) Executed: cash paid (cashier session) or bank transfer reference recorded. (5) Confirmation posts disbursement, fees and journal atomically; schedule activated with actual disbursement date. (6) Loan becomes Active. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Partial disbursement (tranches) where supported; A2 Bank transfer pending → confirm or fail; A3 Reversal under controlled conditions (same day, before any repayment, approval); Failed transfer: disbursement Failed, no loan balance created, loan remains Pending Disbursement; Duplicate request returns original result |  |  |  |  |  |  |  |
| Validation rules | Amount > 0 and ≤ remaining undisbursed commitment; Idempotency key required; Disbursement date ≥ approval date and in open period |  |  |  |  |  |  |  |
| Business rules | BR-DISB-001, BR-DISB-002, BR-DISB-003, BR-ACC-001, BR-SEC-003 |  |  |  |  |  |  |  |
| Expected results | Loan balance exists only for confirmed disbursements; principal never exceeds the contractual amount. |  |  |  |  |  |  |  |
| Workflows | WF-07 |  |  |  |  |  |  |  |
| Database entities | disbursements, disbursement_fees, loan_transactions, journal_entries |  |  |  |  |  |  |  |
| API groups | /api/v1/disbursements, /authorize, /confirm, /fail, /reverse |  |  |  |  |  |  |  |
| Screens | PG-12 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.10: AT-DISB-01, AT-DISB-02, AT-DISB-03, AT-DISB-04 |  |  |  |  |  |  |  |
|  |  | FR-DISB-001 | Disbursement request | The system shall create disbursement requests with amount, date, method, recipient account and fees to deduct. | LOANOFF | Must / C | BR-DISB-001 | AT-DISB-101 |
|  |  | FR-DISB-002 | Pre-disbursement checks | The system shall verify accepted agreement, fulfilled pre-disbursement conditions, pledged collateral and guarantors, and remaining commitment. | System | Must / C | BR-DISB-001 | AT-DISB-102 |
|  |  | FR-DISB-003 | Disbursement authorisation | The system shall require authorisation by a user other than the requester within limits. | BRMGR | Must / C | BR-SEC-003 | AT-DISB-103 |
|  |  | FR-DISB-004 | Cash and bank transfer methods | The system shall execute cash disbursements in an open cashier session and record bank transfer references and status. | CASHIER | Must / C | — | AT-DISB-104 |
|  |  | FR-DISB-005 | Atomic confirmation | The system shall, in one transaction, record the disbursement, loan transactions (principal, deducted fees), activate the schedule and post the journal. | System | Must / C | BR-ACC-001 | AT-DISB-04 |
|  |  | FR-DISB-006 | Fees deducted from proceeds | The system shall calculate fees per product rules and record them as settled by deduction. | System | Must / C | BR-PEN-001 | AT-DISB-04 |
|  |  | FR-DISB-007 | Duplicate and over-limit prevention | The system shall require idempotency keys and reject disbursements exceeding the remaining contractual commitment. | System | Must / C | BR-DISB-002 | AT-DISB-01, AT-DISB-02 |
|  |  | FR-DISB-008 | Partial disbursement | The system shall support tranches where the product allows, regenerating the proposed schedule per contract rules before first repayment or applying tranche-specific schedules. | LOANOFF | Could / C | BR-CALC-006 | AT-DISB-105 |
|  |  | FR-DISB-009 | Failure handling | The system shall mark failed disbursements without creating balances and allow a new request. | CASHIER | Must / C | BR-DISB-003 | AT-DISB-03 |
|  |  | FR-DISB-010 | Controlled reversal | The system shall reverse a confirmed disbursement only before any repayment, with approval, reversing journal and loan returned to Pending Disbursement. | ACCT | Must / C | BR-SEC-003 | AT-DISB-106 |
|  |  | FR-DISB-011 | Schedule anchoring | The system shall generate the final schedule from the actual disbursement date when it differs from the proposed date (per product rule). | System | Must / C | BR-CALC-005 | AT-DISB-107 |

### 6.11 Module CALC: Repayment Schedule and Interest Engine
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | CALC — Repayment Schedule and Interest Engine |  |  |  |  |  |  |  |
| Business purpose | Generate accurate, reproducible repayment schedules and interest amounts for configured methods using decimal arithmetic, separate from transaction posting. |  |  |  |  |  |  |  |
| Actors and user roles | System; LOANOFF and CRANALYST (preview); CREDAPPR (approve schedules); ACCT (review) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-04, BO-06 |  |  |  |  |  |  |  |
| Preconditions | Product version with enabled methods; holiday calendar. |  |  |  |  |  |  |  |
| Main workflow | (1) Inputs collected from terms version (principal, rate, day count, method, frequency, term, first due date, grace, rounding). (2) Due dates generated with month-end, holiday and business-day rules. (3) Installments calculated per method with decimal arithmetic and rounding. (4) Final installment adjusted so principal sums to contractual principal. (5) Schedule validated and stored as version 1 (Proposed → Active at disbursement). (6) Revisions create new versions. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Custom schedule entered by authorised user and validated; A2 Recalculation after partial prepayment per product option (reduce term or reduce installment); Schedule after repayments recorded cannot be regenerated silently; only versioned revision via approved workflow |  |  |  |  |  |  |  |
| Validation rules | Σ principal = contractual principal; No negative amounts; Dates strictly increasing; Supported method/frequency combination |  |  |  |  |  |  |  |
| Business rules | BR-CALC-001, BR-CALC-002, BR-CALC-003, BR-CALC-004, BR-CALC-005, BR-CALC-006, BR-CALC-007 |  |  |  |  |  |  |  |
| Expected results | Schedules reconcile exactly to contractual principal and match verified test cases. |  |  |  |  |  |  |  |
| Workflows | WF-05, WF-07 |  |  |  |  |  |  |  |
| Database entities | repayment_schedules, repayment_installments, loan_terms_versions |  |  |  |  |  |  |  |
| API groups | /api/v1/loans/{loan_id}/schedule, /api/v1/calculations/schedule-preview |  |  |  |  |  |  |  |
| Screens | PG-10 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.11: AT-CALC-01, AT-CALC-02, AT-CALC-03, AT-CALC-04 |  |  |  |  |  |  |  |
|  |  | FR-CALC-001 | Supported methods | The system shall support reducing-balance, flat-rate, simple-interest (actual/365 bullet), interest-only with bullet principal, and authorised custom schedules, enabled per product. | System | Must / C | BR-CALC-001 | AT-CALC-01 |
|  |  | FR-CALC-002 | Amortisation types | The system shall support equal total installments, equal principal, interest-only, bullet and custom amounts where valid for the interest method. | System | Must / C | BR-CALC-001 | AT-CALC-02 |
|  |  | FR-CALC-003 | Frequencies | The system shall support daily, weekly, biweekly, monthly, quarterly, at-maturity and authorised custom frequencies. | System | Must / C | — | AT-CALC-101 |
|  |  | FR-CALC-004 | Day-count conventions | The system shall support 30/360 periodic, actual/365 and actual/actual conventions as configured per product. | System | Must / C | BR-CALC-002 | AT-CALC-03 |
|  |  | FR-CALC-005 | Date generation | The system shall generate due dates with month-end anchoring, leap years, holiday and non-business-day adjustment (none, next business day, previous business day) per product. | System | Must / C | BR-CALC-004 | AT-CALC-03 |
|  |  | FR-CALC-006 | Grace periods | The system shall support principal grace (interest paid) and full grace (interest capitalised or accrued and payable later) per product. | System | Must / C | — | AT-CALC-102 |
|  |  | FR-CALC-007 | Decimal arithmetic and rounding | The system shall calculate with Decimal (28-digit precision), round interest and installments half-up to currency precision (or configured increment) and adjust the final installment so the schedule reconciles. | System | Must / C | BR-CALC-003 | AT-CALC-01 |
|  |  | FR-CALC-008 | Irregular first period | The system shall calculate first-period interest on actual days (actual-day products) or by configured rule (30/360 products) when the first period is longer or shorter than standard. | System | Must / C | BR-CALC-005 | AT-CALC-103 |
|  |  | FR-CALC-009 | Schedule versioning | The system shall store the original contractual schedule and every approved revision as immutable versions with reason and effective date. | System | Must / C | BR-CALC-006 | AT-CALC-104 |
|  |  | FR-CALC-010 | No silent regeneration | The system shall reject schedule regeneration for loans with recorded repayments except through rescheduling, restructuring or prepayment workflows. | System | Must / C | BR-CALC-006 | AT-CALC-04 |
|  |  | FR-CALC-011 | Separation from posting | The system shall implement the engine as a pure calculation component with no database writes; posting is done by the loan ledger service. | System | Must / C | BR-CALC-007 | AT-CALC-105 |
|  |  | FR-CALC-012 | Schedule preview API | The system shall provide a preview endpoint returning schedule, totals and effective interest indicators for given inputs. | LOANOFF | Must / C | — | AT-CALC-106 |
|  |  | FR-CALC-013 | Variable rate changes | The system shall apply contractually permitted rate changes from an effective date by creating a new schedule version for remaining installments. | ACCT | Could / C | BR-CALC-006 | AT-CALC-107 |
|  |  | FR-CALC-014 | Validation suite | The system shall maintain a regression suite of verified calculation cases executed in CI. | System | Must / P | — | AT-CALC-108 |

### 6.12 Module PAY: Repayment Collection
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | PAY — Repayment Collection |  |  |  |  |  |  |  |
| Business purpose | Record repayments by method, allocate them by configured waterfall to penalties, fees, interest and principal, issue receipts, handle unapplied and excess amounts, and support controlled reversals and reconciliation. |  |  |  |  |  |  |  |
| Actors and user roles | CASHIER (record, receipt); ACCT (allocate, reconcile, request reversals); BRMGR (approve reversals and backdating) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-04, BO-05 |  |  |  |  |  |  |  |
| Preconditions | Loan Active; cashier session open for cash. |  |  |  |  |  |  |  |
| Main workflow | (1) Select borrower and loan; system shows amounts due and total payoff. (2) Enter amount, date, method, external reference (idempotency key generated). (3) System allocates by the loan’s waterfall version. (4) Payment, allocations, loan transactions, receipt and journal saved atomically. (5) Receipt printed. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Partial payment; A2 Advance payment (applied to future installments per product rule or held unapplied); A3 Excess payment held as unapplied credit or refunded with approval; A4 Backdated payment within allowed window with approval; A5 Electronic payment via integration (confirmation required); Duplicate external reference: rejected or flagged; Concurrent payments on the same loan serialised by row lock |  |  |  |  |  |  |  |
| Validation rules | Amount > 0; Σ allocations + unapplied = amount; Payment date ≤ today; backdating limit (e.g., 3 days) without approval; External reference unique per channel |  |  |  |  |  |  |  |
| Business rules | BR-PAY-001, BR-PAY-002, BR-PAY-003, BR-PAY-004, BR-PAY-005, BR-PAY-006, BR-ACC-001 |  |  |  |  |  |  |  |
| Expected results | Each payment is fully explained by component allocations or unapplied balance and reflected in loan and general ledgers. |  |  |  |  |  |  |  |
| Workflows | WF-08, WF-09 |  |  |  |  |  |  |  |
| Database entities | repayment_transactions, repayment_allocations, payment_reversals, receipts, unapplied_balances, cashier_sessions, loan_transactions |  |  |  |  |  |  |  |
| API groups | /api/v1/repayments, /api/v1/repayments/{id}/reverse, /api/v1/cashier-sessions |  |  |  |  |  |  |  |
| Screens | PG-14, PG-15 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.12: AT-PAY-01, AT-PAY-02, AT-PAY-03, AT-PAY-04 |  |  |  |  |  |  |  |
|  |  | FR-PAY-001 | Record repayment | The system shall record repayments with loan, amount, currency, date, value date, method, external reference, cashier and branch. | CASHIER | Must / C | BR-PAY-001 | AT-PAY-101 |
|  |  | FR-PAY-002 | Outstanding display | The system shall show due and overdue amounts by component, total due today and payoff amount before payment. | CASHIER | Must / C | — | AT-PAY-102 |
|  |  | FR-PAY-003 | Configurable waterfall | The system shall allocate payments using the waterfall version attached to the loan (e.g., penalties → fees → overdue interest → overdue principal → current interest → current principal), configurable per product and subject to contract and law (V-02). | System | Must / C | BR-PAY-002 | AT-PAY-01 |
|  |  | FR-PAY-004 | Component allocations | The system shall record the amount allocated to each component and installment. | System | Must / C | BR-PAY-002 | AT-PAY-01 |
|  |  | FR-PAY-005 | Partial and advance payments | The system shall handle partial payments and advance payments per product rule (hold as unapplied until due, or apply as prepayment of principal with schedule effect). | System | Must / C | BR-PAY-003 | AT-PAY-02 |
|  |  | FR-PAY-006 | Unapplied and excess payments | The system shall hold amounts not allocated as unapplied balance (liability), never as principal, until applied or refunded. | System | Must / C | BR-PAY-003 | AT-PAY-02 |
|  |  | FR-PAY-007 | Receipts | The system shall issue numbered receipts showing allocation by component and remaining balances (EN/KM). | CASHIER | Must / C | BR-DOC-001 | AT-PAY-103 |
|  |  | FR-PAY-008 | Duplicate prevention | The system shall require idempotency keys and reject or flag duplicate external references per channel. | System | Must / C | BR-PAY-004 | AT-PAY-104 |
|  |  | FR-PAY-009 | Backdated payments | The system shall allow backdated payments within a configured window, beyond it only with approval, and recalculate accruals, penalties and DPD from the value date. | BRMGR | Must / C | BR-PAY-005 | AT-PAY-105 |
|  |  | FR-PAY-010 | Payment reversal | The system shall reverse payments with reason and approval by another user, keeping the original, reversing allocations and journal, and recalculating DPD and penalties from the original value date. | ACCT | Must / C | BR-PAY-006, BR-SEC-003 | AT-PAY-04 |
|  |  | FR-PAY-011 | Refunds | The system shall refund unapplied balances with approval. | ACCT | Should / C | BR-SEC-003 | AT-PAY-106 |
|  |  | FR-PAY-012 | Concurrency control | The system shall serialise payments for the same loan with row-level locks so concurrent collections cannot double-allocate. | System | Must / P | BR-PAY-001 | AT-PAY-03 |
|  |  | FR-PAY-013 | Daily collection reconciliation | The system shall reconcile cashier sessions and channel collections daily (expected vs counted vs bank). | ACCT | Must / C | — | AT-PAY-107 |

### 6.13 Module LOAN: Loan Account and Outstanding Balances
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | LOAN — Loan Account and Outstanding Balances |  |  |  |  |  |  |  |
| Business purpose | Maintain each loan account with an immutable transaction ledger as the source of truth for balances by component and as-of-date reconstruction. |  |  |  |  |  |  |  |
| Actors and user roles | All staff within scope; ACCT (reconcile) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-05, BO-13 |  |  |  |  |  |  |  |
| Preconditions | Loan created from approved application. |  |  |  |  |  |  |  |
| Main workflow | (1) Every financial event creates loan transactions (disbursement, interest accrual, interest due, fee charge, penalty charge, repayment allocation, waiver, write-off, recovery, reversal, adjustment). (2) Balances derived from transactions; summary balances updated in the same transaction. (3) Daily snapshots stored for reporting. (4) Loan status updated by events. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 As-of-date balance query reconstructs from transactions with effective dates; Closed loan: ordinary transactions rejected unless reopened through approved correction |  |  |  |  |  |  |  |
| Validation rules | Transactions append-only; Summary balances = Σ transactions (nightly verification) |  |  |  |  |  |  |  |
| Business rules | BR-LOAN-001, BR-LOAN-002, BR-LOAN-003, BR-ACC-003 |  |  |  |  |  |  |  |
| Expected results | Any balance at any date can be reconstructed and reconciles to schedule, allocations and general ledger. |  |  |  |  |  |  |  |
| Workflows | WF-08 |  |  |  |  |  |  |  |
| Database entities | loans, loan_terms_versions, loan_transactions, loan_balances, loan_balance_snapshots, loan_status_history |  |  |  |  |  |  |  |
| API groups | /api/v1/loans, /api/v1/loans/{loan_id}/transactions, /balances?as_of= |  |  |  |  |  |  |  |
| Screens | PG-09 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.13: AT-LOAN-01, AT-LOAN-02, AT-LOAN-03 |  |  |  |  |  |  |  |
|  |  | FR-LOAN-001 | Loan account creation | The system shall create a loan account with unique account number at approval, linked to borrower, product version, application, terms version and branch. | System | Must / C | BR-LOAN-001 | AT-LOAN-101 |
|  |  | FR-LOAN-002 | Loan account number | The system shall generate loan account numbers as branch code + product code + sequence + check digit (configurable). | System | Must / C | BR-DOC-001 | AT-LOAN-102 |
|  |  | FR-LOAN-003 | Transaction ledger | The system shall record all financial events as append-only loan transactions with component, amount, currency, value date, posting date, installment reference and source document. | System | Must / C | BR-LOAN-002 | AT-LOAN-103 |
|  |  | FR-LOAN-004 | Separate balance components | The system shall track contractual principal, outstanding principal, accrued interest, due interest, paid interest, outstanding fees, outstanding penalties, unapplied payments, amount overdue, total due, amount received, write-offs and adjustments separately. | System | Must / C | BR-LOAN-002 | AT-LOAN-01, AT-LOAN-02 |
|  |  | FR-LOAN-005 | Interest states | The system shall distinguish accrued (earned to date, not yet due), billed/due (installment due date reached), and collected interest. | System | Must / C | BR-LOAN-003 | AT-LOAN-104 |
|  |  | FR-LOAN-006 | As-of-date balances | The system shall calculate balances as of any date from transactions with value dates up to that date. | All | Must / C | BR-LOAN-002 | AT-LOAN-01 |
|  |  | FR-LOAN-007 | Daily snapshots | The system shall store end-of-day balance snapshots per loan for reporting and PAR history. | System | Must / C | — | AT-LOAN-105 |
|  |  | FR-LOAN-008 | Loan status management | The system shall maintain loan status through events and authorised actions only, with history. | System | Must / C | BR-LOAN-001 | AT-LOAN-106 |
|  |  | FR-LOAN-009 | Closed loan protection | The system shall reject ordinary transactions on closed loans unless an authorised reopening or correction workflow is used. | System | Must / C | BR-CLS-002 | AT-LOAN-107 |
|  |  | FR-LOAN-010 | Reconciliation | The system shall reconcile loan balances to schedule, allocations and general ledger control accounts nightly and report differences. | ACCT | Must / C | BR-ACC-003 | AT-LOAN-03 |
|  |  | FR-LOAN-011 | Loan statement | The system shall produce loan statements for any date range showing transactions and balances (EN/KM). | All | Must / C | — | AT-LOAN-108 |

### 6.14 Module COLL: Delinquency and Collection Management
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | COLL — Delinquency and Collection Management |  |  |  |  |  |  |  |
| Business purpose | Detect overdue loans, compute days past due and buckets, organise lawful collection activities, track promises to pay and report PAR. |  |  |  |  |  |  |  |
| Actors and user roles | COLLOFF (contact, record); BRMGR (assign, escalate); System (DPD, reminders) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-07, BO-11 |  |  |  |  |  |  |  |
| Preconditions | Active loans with schedules; bucket configuration. |  |  |  |  |  |  |  |
| Main workflow | (1) End-of-day job computes DPD per loan from the oldest unpaid installment. (2) Buckets assigned; collection queue created by rules. (3) Collection officer contacts borrower and records activity and outcome. (4) Promises to pay recorded and followed up. (5) Escalation by rules (supervisor visit, restructuring review, legal referral after validation). |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Partial payment updates DPD per tolerance rule; A2 Payment reversal re-opens DPD from original due date; Disputed loan: collection paused with reason |  |  |  |  |  |  |  |
| Validation rules | Contact attempts within allowed hours and frequency (configurable, to align with conduct rules V-08); Promise date ≥ today |  |  |  |  |  |  |  |
| Business rules | BR-COLL-001, BR-COLL-002, BR-COLL-003, BR-SEC-004 |  |  |  |  |  |  |  |
| Expected results | Delinquency status and PAR are accurate and collection actions are recorded and lawful. |  |  |  |  |  |  |  |
| Workflows | WF-10 |  |  |  |  |  |  |  |
| Database entities | delinquency_buckets, loan_delinquency_status, collection_assignments, collection_activities, promises_to_pay |  |  |  |  |  |  |  |
| API groups | /api/v1/collections, /api/v1/collections/assignments, /activities, /promises |  |  |  |  |  |  |  |
| Screens | PG-13, PG-16 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.14: AT-COLL-01, AT-COLL-02, AT-COLL-03 |  |  |  |  |  |  |  |
|  |  | FR-COLL-001 | Missed installment detection | The system shall mark installments overdue when any amount remains unpaid after the due date (plus configured grace for DPD purposes). | System | Must / C | BR-COLL-001 | AT-COLL-101 |
|  |  | FR-COLL-002 | Days-past-due calculation | The system shall compute DPD = reporting date − due date of the oldest installment with unpaid amount above the configured tolerance. | System | Must / C | BR-COLL-001 | AT-COLL-01, AT-COLL-02 |
|  |  | FR-COLL-003 | Configurable buckets | The system shall assign configurable buckets (default: Current, 1–30, 31–60, 61–90, > 90) as operational categories. | System | Must / C | — | AT-COLL-102 |
|  |  | FR-COLL-004 | Collection assignment | The system shall assign delinquent loans to officers by rules (branch, bucket, officer capacity) or manually. | BRMGR | Must / C | — | AT-COLL-103 |
|  |  | FR-COLL-005 | Contact history and notes | The system shall record contacts (channel, time, person reached, outcome, notes) with restricted visibility. | COLLOFF | Must / C | BR-SEC-004 | AT-COLL-104 |
|  |  | FR-COLL-006 | Promises to pay | The system shall record promised amount and date, track fulfilment automatically from payments and flag broken promises. | COLLOFF | Must / C | — | AT-COLL-105 |
|  |  | FR-COLL-007 | Follow-ups and escalation | The system shall schedule follow-ups and escalate by configured rules. | System | Should / C | — | AT-COLL-106 |
|  |  | FR-COLL-008 | Reminders and overdue notices | The system shall send reminders and notices via configured channels and templates with consent where required. | System | Should / C | BR-NTF-001 | AT-COLL-107 |
|  |  | FR-COLL-009 | Lawful collection safeguards | The system shall restrict contact hours and frequency, prevent disclosure of debt information to unauthorised third parties, and record consent for contacting references. | System | Must / P | BR-COLL-003 | AT-COLL-108 |
|  |  | FR-COLL-010 | PAR calculation | The system shall calculate PAR(n) = outstanding principal of loans with DPD > n ÷ total outstanding principal of active loans at the reporting date, with configurable thresholds. | System | Must / C | BR-COLL-002 | AT-COLL-03 |
|  |  | FR-COLL-011 | Collection reports | The system shall report expected vs actual collections, aging, promises and officer performance. | BRMGR | Must / C | — | AT-COLL-109 |

### 6.15 Module RST: Loan Rescheduling and Restructuring
| Element | Description | Type | Meaning | Effect | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Module ID and name | RST — Loan Rescheduling and Restructuring |  |  |  |  |  |  |  |  |  |  |
| Business purpose | Process authorised modifications (rescheduling, restructuring, extensions, rate amendments, waivers, refinancing) with approval, borrower agreement, before/after comparison and preserved history. |  |  |  |  |  |  |  |  |  |  |
| Actors and user roles | LOANOFF (request); CRANALYST (assess); CREDAPPR/OWNER (approve); ACCT (accounting review) |  |  |  |  |  |  |  |  |  |  |
| Priority | Should Have |  |  |  |  |  |  |  |  |  |  |
| Business objectives | BO-06, BO-13 |  |  |  |  |  |  |  |  |  |  |
| Preconditions | Active loan; product rescheduling policy. |  |  |  |  |  |  |  |  |  |  |
| Main workflow | (1) Request with type and reason. (2) System proposes revised terms and schedule with before/after comparison. (3) Assessment and approval by authority level. (4) Borrower signs modification agreement. (5) New terms version and schedule version effective from date; accounting entries posted. (6) Loan flagged Rescheduled/Restructured with counters. |  |  |  |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Refinancing: new loan pays off old loan; A2 Waiver of fees or penalties via PEN module; Accounting and regulatory treatment of restructured loans to be reviewed (V-09) |  |  |  |  |  |  |  |  |  |  |
| Validation rules | Effective date ≥ last transaction date; Capitalisation of overdue interest only if policy permits and approved; Maximum number of restructurings per loan (configurable) |  |  |  |  |  |  |  |  |  |  |
| Business rules | BR-RST-001, BR-RST-002, BR-CALC-006, BR-SEC-003 |  |  |  |  |  |  |  |  |  |  |
| Expected results | Original contract and every modification are preserved and traceable. |  |  |  |  |  |  |  |  |  |  |
| Workflows | WF-11 |  |  |  |  |  |  |  |  |  |  |
| Database entities | restructuring_requests, restructuring_versions, loan_terms_versions, repayment_schedules |  |  |  |  |  |  |  |  |  |  |
| API groups | /api/v1/restructuring, /api/v1/restructuring/{id}/approve, /execute |  |  |  |  |  |  |  |  |  |  |
| Screens | PG-18 |  |  |  |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.15: AT-RST-01, AT-RST-02 |  |  |  |  |  |  |  |  |  |  |
|  |  | Rescheduling | Change of due dates or installment amounts for remaining principal without changing rate or principal | New schedule version |  |  |  |  |  |  |  |
|  |  | Contractual restructuring | Change of key terms (rate, principal including capitalised amounts, term, frequency) due to borrower difficulty | New terms and schedule versions; restructured flag; may affect classification (V-09) |  |  |  |  |  |  |  |
|  |  | Payment extension | Deferral of one or more installments (maturity extended) | New schedule version |  |  |  |  |  |  |  |
|  |  | Interest-rate amendment | Change of rate where contract permits (variable rate or agreed amendment) | New terms version from effective date |  |  |  |  |  |  |  |
|  |  | Waiver of fees or penalties | Forgiveness of charged amounts | Waiver transaction (PEN) |  |  |  |  |  |  |  |
|  |  | Refinancing | New loan used to repay an existing loan | Old loan closed by refinance payoff; new loan created |  |  |  |  |  |  |  |
|  |  | Write-off | Removal of uncollectible balance from active portfolio (recovery still possible) | Write-off transactions and journals |  |  |  |  |  |  |  |
|  |  |  |  |  | FR-RST-001 | Modification request | The system shall create requests with type (rescheduling, restructuring, extension, rate amendment, refinancing) and reason. | LOANOFF | Must / C | BR-RST-001 | AT-RST-101 |
|  |  |  |  |  | FR-RST-002 | Revised terms and schedule | The system shall propose revised terms (rate where permitted, frequency, maturity, grace) and a revised schedule from the effective date using the engine. | System | Must / C | BR-CALC-006 | AT-RST-102 |
|  |  |  |  |  | FR-RST-003 | Before-and-after comparison | The system shall display original and revised schedules, total interest, maturity and installment. | LOANOFF | Must / C | — | AT-RST-103 |
|  |  |  |  |  | FR-RST-004 | Approval workflow | The system shall route requests by type and amount to authorised approvers (≠ requester). | CREDAPPR | Must / C | BR-SEC-003 | AT-RST-104 |
|  |  |  |  |  | FR-RST-005 | Borrower agreement | The system shall generate a restructuring agreement and require recorded acceptance before execution. | LOANOFF | Must / C | BR-DOC-002 | AT-RST-105 |
|  |  |  |  |  | FR-RST-006 | Execution and history | The system shall execute on the effective date, creating new terms and schedule versions while preserving originals, and record accounting consequences. | System | Must / C | BR-RST-002 | AT-RST-01 |
|  |  |  |  |  | FR-RST-007 | Overdue amounts treatment | The system shall handle overdue interest and principal by configured option (keep due, spread, capitalise with approval) and record the choice. | CREDAPPR | Must / C | BR-RST-002 | AT-RST-02 |
|  |  |  |  |  | FR-RST-008 | Restructured flags and counters | The system shall flag loans as rescheduled or restructured with count and date, used in reporting. | System | Must / C | — | AT-RST-106 |
|  |  |  |  |  | FR-RST-009 | Refinancing | The system shall support refinancing by creating a new loan whose disbursement pays off the old loan. | LOANOFF | Could / C | — | AT-RST-107 |
|  |  |  |  |  | FR-RST-010 | DPD after modification | The system shall compute DPD after restructuring from the revised schedule while preserving delinquency history; any regulatory requirement to maintain classification is applied when verified (V-09). | System | Must / C | BR-COLL-001 | AT-RST-02 |

### 6.16 Module CLS: Early Repayment and Loan Closure
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | CLS — Early Repayment and Loan Closure |  |  |  |  |  |  |  |
| Business purpose | Quote and process partial and full early repayment per contract, close loans, release collateral and retain history. |  |  |  |  |  |  |  |
| Actors and user roles | CASHIER, ACCT (quote, process); BRMGR (approve fee or interest waivers); CLTOFF (release) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-04, BO-08 |  |  |  |  |  |  |  |
| Preconditions | Active loan. |  |  |  |  |  |  |  |
| Main workflow | (1) Settlement quotation requested for a date. (2) System calculates outstanding principal + interest accrued to date per contract + due fees and penalties + early repayment fee (if contract) − unapplied credit. (3) Quote valid until expiry date. (4) Payment received and allocated. (5) If fully settled: closure, closure document, collateral release, status Closed. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Partial prepayment: reduce term or reduce installment per product rule (new schedule version); A2 Final scheduled payment closes loan automatically after zero balance check; Outstanding obligations: closure rejected; Overpayment at closure becomes unapplied balance for refund |  |  |  |  |  |  |  |
| Validation rules | Quote date ≥ today and ≤ expiry; Closure only when all components are zero (tolerance 0.00 default) |  |  |  |  |  |  |  |
| Business rules | BR-CLS-001, BR-CLS-002, BR-CLT-003 |  |  |  |  |  |  |  |
| Expected results | Closed loans have zero balances, closure records and released collateral; no further ordinary transactions. |  |  |  |  |  |  |  |
| Workflows | WF-12 |  |  |  |  |  |  |  |
| Database entities | settlement_quotes, loan_closures, loan_transactions |  |  |  |  |  |  |  |
| API groups | /api/v1/loans/{loan_id}/settlement-quotes, /api/v1/closures |  |  |  |  |  |  |  |
| Screens | PG-19 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.16: AT-CLS-01, AT-CLS-02 |  |  |  |  |  |  |  |
|  |  | FR-CLS-001 | Settlement quotation | The system shall calculate a settlement quote for a date with components and expiry, based on the loan’s interest method, accrual convention and contract terms. | CASHIER | Must / C | BR-CLS-001 | AT-CLS-01 |
|  |  | FR-CLS-002 | Interest treatment options | The system shall support contract options: accrued interest to settlement date only; full current-period interest; or other contractual formula (e.g., flat-rate rebate method), without assuming future interest is always charged or waived. | System | Must / C | BR-CLS-001 | AT-CLS-01 |
|  |  | FR-CLS-003 | Early repayment fees | The system shall apply early repayment fees only where defined in the contract and verified (V-02). | System | Must / C | BR-PEN-001 | AT-CLS-101 |
|  |  | FR-CLS-004 | Partial early repayment | The system shall apply partial prepayments to principal and regenerate remaining schedule as a new version (reduce term or installment per product). | ACCT | Must / C | BR-CALC-006 | AT-CLS-102 |
|  |  | FR-CLS-005 | Full settlement and closure | The system shall close the loan when all components are zero, record closure type and date, and generate a closure confirmation. | System | Must / C | BR-CLS-002 | AT-CLS-103 |
|  |  | FR-CLS-006 | Collateral and guarantee release | The system shall trigger collateral and guarantee release on closure. | CLTOFF | Must / C | BR-CLT-003 | AT-CLS-104 |
|  |  | FR-CLS-007 | Closure with outstanding obligations prevented | The system shall reject closure while any component is outstanding unless written off or waived through approved workflows. | System | Must / C | BR-CLS-002 | AT-CLS-02 |
|  |  | FR-CLS-008 | Post-closure restriction and reopening | The system shall block ordinary transactions after closure and allow reopening only by approved correction (e.g., reversal of the final payment). | BRMGR | Must / C | BR-CLS-002 | AT-CLS-105 |
|  |  | FR-CLS-009 | History retention | The system shall retain closed loan history per retention policy. | System | Must / C | — | AT-CLS-106 |

### 6.17 Module PEN: Late Fees, Penalties and Waivers
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | PEN — Late Fees, Penalties and Waivers |  |  |  |  |  |  |  |
| Business purpose | Calculate, post, review, waive and reverse late fees and penalty interest using versioned rules attached to each loan, without retroactive application. |  |  |  |  |  |  |  |
| Actors and user roles | System (assess); ACCT (review); BRMGR/OWNER (approve waivers by limit) |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-06 |  |  |  |  |  |  |  |
| Preconditions | Penalty rule version attached to the loan at approval. |  |  |  |  |  |  |  |
| Main workflow | (1) End-of-day job identifies overdue installments past grace. (2) Charges calculated per rule version: fixed fee, percentage of overdue amount, or penalty interest per day on configured base, with caps. (3) Charges posted as fee assessments and loan transactions (or held for review if configured). (4) Waivers requested and approved within limits. (5) Reversals when the triggering event is reversed or an error occurs. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Backdated payment recalculates penalties from value date; A2 Penalty suspended during approved restructuring or dispute; No rule on loan: no penalty; Legal limits not invented; values verified before activation (V-02) |  |  |  |  |  |  |  |
| Validation rules | Rule version effective at the installment’s due date (as contracted); Caps per installment and per loan; Waiver ≤ outstanding charge |  |  |  |  |  |  |  |
| Business rules | BR-PEN-001, BR-PEN-002, BR-PEN-003, BR-SEC-003 |  |  |  |  |  |  |  |
| Expected results | Every charge is reproducible from rule version, overdue amounts and days, and every waiver is approved. |  |  |  |  |  |  |  |
| Workflows | WF-10 |  |  |  |  |  |  |  |
| Database entities | penalty_rules, penalty_rule_versions, fee_rules, fee_assessments, fee_waivers, loan_transactions |  |  |  |  |  |  |  |
| API groups | /api/v1/fees/assessments, /api/v1/fees/waivers, /api/v1/penalty-rules |  |  |  |  |  |  |  |
| Screens | PG-16, PG-20 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.17: AT-PEN-01, AT-PEN-02, AT-PEN-03 |  |  |  |  |  |  |  |
|  |  | FR-PEN-001 | Late-payment fees | The system shall assess fixed late fees once per overdue installment after the grace period, if configured. | System | Must / C | BR-PEN-001 | AT-PEN-101 |
|  |  | FR-PEN-002 | Penalty interest | The system shall calculate daily penalty interest on the configured base (overdue principal, or overdue principal and interest) for days beyond grace, using the rule version. | System | Must / C | BR-PEN-001 | AT-PEN-01 |
|  |  | FR-PEN-003 | Percentage charges and caps | The system shall support percentage-based charges and caps per installment, per loan or as a percentage of principal. | System | Must / C | BR-PEN-002 | AT-PEN-102 |
|  |  | FR-PEN-004 | Grace periods | The system shall apply penalty grace days separately from DPD tolerance. | System | Must / C | — | AT-PEN-01 |
|  |  | FR-PEN-005 | Versioned rules, no retroactivity | The system shall attach penalty rule versions to loans at approval and never apply a new rule to existing loans without an amendment. | System | Must / C | BR-PEN-003 | AT-PEN-103 |
|  |  | FR-PEN-006 | Posting and review | The system shall post charges as loan transactions with optional pre-posting review queue. | ACCT | Must / C | BR-ACC-001 | AT-PEN-104 |
|  |  | FR-PEN-007 | Waivers | The system shall waive fees or penalties fully or partially with reason and approval within limits. | BRMGR | Must / C | BR-SEC-003 | AT-PEN-02 |
|  |  | FR-PEN-008 | Reversals and recalculation | The system shall reverse or recalculate charges when payments are backdated, reversed or corrected. | System | Must / C | BR-PAY-006 | AT-PEN-03 |
|  |  | FR-PEN-009 | Fee recognition settings | The system shall record per fee type its accounting treatment setting (recognise on charge, on collection, or deferred) as confirmed by the accountant (V-10). | ACCT | Must / C | BR-ACC-002 | AT-PEN-105 |

### 6.18 Module ACC: Accounting and General Ledger
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | ACC — Accounting and General Ledger |  |  |  |  |  |  |  |
| Business purpose | Record the accounting effect of loan events in a balanced, immutable double-entry ledger (or export to an external system), separate from contractual calculations, with reconciliation and period close. |  |  |  |  |  |  |  |
| Actors and user roles | ACCT (configure, post, reconcile, close); OWNER (approve manual journals, write-offs, period reopening); AUDITOR |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-10 |  |  |  |  |  |  |  |
| Preconditions | Chart of accounts and mappings configured; accounting framework confirmed (V-10). |  |  |  |  |  |  |  |
| Main workflow | (1) Loan events generate journals in the same transaction. (2) End-of-day accrual job posts interest accruals (if accrual accounting enabled). (3) Manual journals prepared and approved by another user. (4) Bank statements reconciled. (5) Period closed after checks. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 External accounting system: journal export; A2 Impairment/allowance entries per approved methodology (V-10, V-09); Posting failure rolls back the loan event |  |  |  |  |  |  |  |
| Validation rules | Balanced per currency; Open period; Postable accounts |  |  |  |  |  |  |  |
| Business rules | BR-ACC-001, BR-ACC-002, BR-ACC-003, BR-ACC-004, BR-ACC-005 |  |  |  |  |  |  |  |
| Expected results | Ledger is complete, balanced and reconciled to loan subledgers. |  |  |  |  |  |  |  |
| Workflows | WF-13 |  |  |  |  |  |  |  |
| Database entities | chart_of_accounts, account_mappings, accounting_periods, journal_entries, journal_lines, bank_accounts, bank_transactions, reconciliation_records |  |  |  |  |  |  |  |
| API groups | /api/v1/accounting/accounts, /journals, /periods, /reconciliations |  |  |  |  |  |  |  |
| Screens | PG-23 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.18: AT-ACC-01, AT-ACC-02, AT-ACC-03 |  |  |  |  |  |  |  |
|  |  | FR-ACC-001 | Chart of accounts | The system shall maintain a chart of accounts with types, hierarchy, currency and postable flags, seeded with an illustrative structure to be confirmed. | ACCT | Must / C | — | AT-ACC-101 |
|  |  | FR-ACC-002 | Account mappings | The system shall map products, transaction types, fees, payment methods and branches to accounts. | ACCT | Must / C | — | AT-ACC-102 |
|  |  | FR-ACC-003 | Automatic postings | The system shall post journals for disbursement, principal repayment, interest accrual, interest collection, fee and penalty recognition and collection, write-off, recovery, reversal, restructuring, closure and cash-to-bank settlement. | System | Must / C | BR-ACC-001 | AT-ACC-01 |
|  |  | FR-ACC-004 | Atomic posting | The system shall commit loan transactions and journals in the same database transaction. | System | Must / C | BR-ACC-001 | AT-ACC-01 |
|  |  | FR-ACC-005 | Balanced and immutable journals | The system shall reject unbalanced journals and never edit or delete posted journals; corrections use reversal and adjustment. | System | Must / C | BR-ACC-004 | AT-ACC-02 |
|  |  | FR-ACC-006 | Contract vs recognition separation | The system shall keep contractual calculations in the loan ledger and apply configured recognition policies in accounting (e.g., suspend interest accrual on loans beyond a DPD threshold if the framework requires). | System | Must / C | BR-ACC-002 | AT-ACC-103 |
|  |  | FR-ACC-007 | Interest accrual | The system shall accrue interest daily or monthly per policy and reverse accrual on collection or suspension per configuration. | System | Must / C | BR-ACC-002 | AT-ACC-104 |
|  |  | FR-ACC-008 | Impairment and allowance | The system shall support allowance entries calculated by an approved methodology (configurable rates by bucket) once confirmed (V-09, V-10). | ACCT | Should / C | BR-ACC-002 | AT-ACC-105 |
|  |  | FR-ACC-009 | Manual journals | The system shall allow manual journals with attachments and approval by another user. | ACCT | Must / C | BR-SEC-003 | AT-ACC-106 |
|  |  | FR-ACC-010 | Cash and bank | The system shall maintain cash and bank accounts, cash-to-bank settlements and bank reconciliation from imported statements. | ACCT | Must / C | — | AT-ACC-107 |
|  |  | FR-ACC-011 | Reports | The system shall produce general ledger, trial balance, profit and loss, balance sheet and cash flow statements. | ACCT | Must / C | — | AT-ACC-108 |
|  |  | FR-ACC-012 | Period close | The system shall close periods after checks and block postings to closed periods. | ACCT | Must / C | BR-ACC-005 | AT-ACC-109 |
|  |  | FR-ACC-013 | Subledger reconciliation | The system shall reconcile loan principal, interest receivable, fees and unapplied balances to control accounts daily. | System | Must / C | BR-ACC-003 | AT-ACC-03 |
|  |  | FR-ACC-014 | External export | The system shall export balanced journal files for an external accounting system when configured. | ACCT | Should / P | — | AT-ACC-110 |

### 6.19 Module RPT: Reports and Analytics
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | RPT — Reports and Analytics |  |  |  |  |  |  |  |
| Business purpose | Provide portfolio, collection, financial and credit-risk reports with defined purposes, filters, formulas, sources, permissions and acceptance criteria. |  |  |  |  |  |  |  |
| Actors and user roles | Management, branch managers, accountants, auditors within permissions |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-11, BO-12 |  |  |  |  |  |  |  |
| Preconditions | Report definitions configured. |  |  |  |  |  |  |  |
| Main workflow | (1) Select report and parameters. (2) Permission and scope checks. (3) Generate on screen or as background job. (4) Export PDF, XLSX or CSV; export logged. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Scheduled reports; Large reports processed asynchronously |  |  |  |  |  |  |  |
| Validation rules | Reporting date required for balance-based reports |  |  |  |  |  |  |  |
| Business rules | BR-RPT-001, BR-RPT-002 |  |  |  |  |  |  |  |
| Expected results | Reports reconcile with each other and the ledger and are labelled as management reports unless regulatory formats are confirmed. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | report_definitions, report_jobs, export_logs, loan_balance_snapshots |  |  |  |  |  |  |  |
| API groups | /api/v1/reports/{report_code} |  |  |  |  |  |  |  |
| Screens | PG-03, PG-24 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.19: AT-RPT-01 |  |  |  |  |  |  |  |
|  |  | FR-RPT-001 | Portfolio reports | The system shall provide loan register, active and closed loans, disbursements, outstanding principal and interest, schedule, maturity, product performance, branch summary and borrower loan history. | BRMGR | Must / C | — | AT-RPT-01 |
|  |  | FR-RPT-002 | Collection reports | The system shall provide daily and monthly collections, expected vs actual, overdue installments, delinquency aging, promise-to-pay performance, officer performance, PAR analysis and payment reversals. | BRMGR | Must / C | BR-COLL-002 | AT-RPT-101 |
|  |  | FR-RPT-003 | Financial reports | The system shall provide interest, fee and penalty income, principal disbursements and collections, cash and bank reconciliation, GL, trial balance, P&L and balance sheet. | ACCT | Must / C | — | AT-RPT-102 |
|  |  | FR-RPT-004 | Credit and risk reports | The system shall provide pending applications, approval and rejection rates, concentrations by product, branch and borrower category, delinquency trends, restructured, written-off loans and policy exceptions. | OWNER | Must / C | — | AT-RPT-103 |
|  |  | FR-RPT-005 | Report definitions | The system shall implement each report with the elements defined in Section 18. | System | Must / C | BR-RPT-001 | AT-RPT-01 |
|  |  | FR-RPT-006 | Exports | The system shall export PDF (Khmer-capable), XLSX and CSV (UTF-8 BOM). | All | Must / C | — | AT-RPT-104 |
|  |  | FR-RPT-007 | Regulatory reporting disclaimer | The system shall label reports as management reports; regulatory report formats are added only after requirements are confirmed (V-11). | System | Must / C | BR-RPT-001 | AT-RPT-105 |
|  |  | FR-RPT-008 | Export control | The system shall log exports and restrict exports containing personal data. | System | Must / C | BR-RPT-002 | AT-RPT-106 |

### 6.20 Module NTF: Notifications and Reminders
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | NTF — Notifications and Reminders |  |  |  |  |  |  |  |
| Business purpose | Send configurable reminders and internal alerts in Khmer and English through confirmed channels with consent, delivery status and retries. |  |  |  |  |  |  |  |
| Actors and user roles | System; SYSADMIN (configure); recipients |  |  |  |  |  |  |  |
| Priority | Should Have |  |  |  |  |  |  |  |
| Business objectives | BO-07 |  |  |  |  |  |  |  |
| Preconditions | Templates and rules configured; channels confirmed (DP-04). |  |  |  |  |  |  |  |
| Main workflow | (1) Event or schedule triggers. (2) Consent and preference checked. (3) Template rendered in language. (4) Delivered with status and retries. (5) Communication history stored. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Opt-out for non-essential messages; Channel unavailable: in-app only, logged |  |  |  |  |  |  |  |
| Validation rules | Valid destination and consent |  |  |  |  |  |  |  |
| Business rules | BR-NTF-001 |  |  |  |  |  |  |  |
| Expected results | Messages are lawful, traceable and delivered or failed with reason. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | notifications, notification_templates, notification_rules, notification_deliveries, communication_consents |  |  |  |  |  |  |  |
| API groups | /api/v1/notifications, /api/v1/notification-rules |  |  |  |  |  |  |  |
| Screens | PG-22 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.20: AT-NTF-01 |  |  |  |  |  |  |  |
|  |  | FR-NTF-001 | Borrower reminders | The system shall send upcoming installment, overdue, maturity, promise-to-pay and closure notifications. | System | Should / C | BR-NTF-001 | AT-NTF-101 |
|  |  | FR-NTF-002 | Internal alerts | The system shall alert staff of pending applications, approvals, missing documents, collection follow-ups, failed disbursements and failed payment integrations. | System | Must / C | — | AT-NTF-102 |
|  |  | FR-NTF-003 | Channels | The system shall support in-app and email; SMS and messaging integrations only after provider confirmation. | System | Must / C | — | AT-NTF-103 |
|  |  | FR-NTF-004 | Bilingual templates | The system shall maintain templates in Khmer and English. | SYSADMIN | Must / C | — | AT-NTF-104 |
|  |  | FR-NTF-005 | Consent and preferences | The system shall record borrower consent and channel preferences and respect opt-outs for non-mandatory messages (V-05). | LOANOFF | Must / C | BR-NTF-001 | AT-NTF-105 |
|  |  | FR-NTF-006 | Delivery status and retries | The system shall record status per delivery and retry with backoff up to 3 times. | System | Must / C | — | AT-NTF-01 |
|  |  | FR-NTF-007 | Communication history | The system shall keep communication history per borrower and loan. | COLLOFF | Must / C | — | AT-NTF-106 |

### 6.21 Module FIL: Documents and Files
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | FIL — Documents and Files |  |  |  |  |  |  |  |
| Business purpose | Store borrower, loan, collateral and transaction documents securely with categories, metadata, versions, permissions, retention and access logs. |  |  |  |  |  |  |  |
| Actors and user roles | All staff within permissions |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-09 |  |  |  |  |  |  |  |
| Preconditions | Storage configured. |  |  |  |  |  |  |  |
| Main workflow | (1) Upload with category; validate type and size; malware scan. (2) Store privately encrypted with metadata. (3) Access via permission and signed URLs; log access. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 New version; A2 Retention disposal; Infected or invalid files rejected |  |  |  |  |  |  |  |
| Validation rules | Allowed types PDF, JPG, PNG; max 10 MB (configurable) |  |  |  |  |  |  |  |
| Business rules | BR-FIL-001, BR-AUD-001 |  |  |  |  |  |  |  |
| Expected results | Documents are only accessible to authorised users and are retained per policy. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | attachments, document_categories, document_versions, document_access_logs |  |  |  |  |  |  |  |
| API groups | /api/v1/documents |  |  |  |  |  |  |  |
| Screens | PG-05, PG-09 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.21: AT-FIL-01 |  |  |  |  |  |  |  |
|  |  | FR-FIL-001 | Document categories | The system shall configure categories (ID, photos, income evidence, business documents, agreements, collateral, guarantor, payment evidence, restructuring, closure) with classification and retention. | SYSADMIN | Must / C | BR-FIL-001 | AT-FIL-101 |
|  |  | FR-FIL-002 | Metadata and versions | The system shall store metadata and versions for documents. | All | Must / C | — | AT-FIL-102 |
|  |  | FR-FIL-003 | Permissions and signed URLs | The system shall restrict access by category and branch and serve files via signed URLs ≤ 5 minutes. | System | Must / C | BR-FIL-001 | AT-FIL-01 |
|  |  | FR-FIL-004 | Validation and scanning | The system shall validate type by content and size and scan for malware. | System | Must / C | BR-FIL-001 | AT-FIL-103 |
|  |  | FR-FIL-005 | Access logs | The system shall log views and downloads of sensitive documents. | System | Must / C | BR-AUD-001 | AT-FIL-104 |
|  |  | FR-FIL-006 | Retention | The system shall apply retention per category with legal hold. | System | Should / C | — | AT-FIL-105 |

### 6.22 Module AUD: Audit and Internal Control
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | AUD — Audit and Internal Control |  |  |  |  |  |  |  |
| Business purpose | Maintain a tamper-evident audit trail and internal control reporting. |  |  |  |  |  |  |  |
| Actors and user roles | System; AUDITOR, OWNER |  |  |  |  |  |  |  |
| Priority | Must Have |  |  |  |  |  |  |  |
| Business objectives | BO-13 |  |  |  |  |  |  |  |
| Preconditions | Audit service active. |  |  |  |  |  |  |  |
| Main workflow | (1) Critical actions write audit records in the same transaction. (2) Hash chain maintained. (3) Daily integrity verification. (4) Auditors search and export. |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Control exception reviews; Integrity failure alert |  |  |  |  |  |  |  |
| Validation rules | No secrets in audit data |  |  |  |  |  |  |  |
| Business rules | BR-AUD-001, BR-AUD-002 |  |  |  |  |  |  |  |
| Expected results | Every critical action is attributable and tamper-evident. |  |  |  |  |  |  |  |
| Workflows | — |  |  |  |  |  |  |  |
| Database entities | audit_logs |  |  |  |  |  |  |  |
| API groups | /api/v1/audit-logs |  |  |  |  |  |  |  |
| Screens | PG-21 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.22: AT-AUD-01, AT-AUD-02 |  |  |  |  |  |  |  |
|  |  | FR-AUD-001 | Audited actions | The system shall audit logins, borrower changes, application submissions, assessments, approval decisions, product changes, agreement versions, disbursements, repayments, allocations, reversals, fee and penalty changes, restructuring, closure, accounting entries, permission changes and sensitive exports. | System | Must / C | BR-AUD-001 | AT-AUD-02 |
|  |  | FR-AUD-002 | Audit fields | The system shall record actor, timestamp, action, entity type and ID, previous and new values, reason and correlation ID. | System | Must / C | BR-AUD-001 | AT-AUD-02 |
|  |  | FR-AUD-003 | Tamper protection | The system shall store audit logs append-only with hash chaining and no update/delete privileges. | System | Must / C | BR-AUD-002 | AT-AUD-01 |
|  |  | FR-AUD-004 | Sensitive data exclusion | The system shall not log passwords, secrets or full identification numbers. | System | Must / C | BR-SEC-004 | AT-AUD-101 |
|  |  | FR-AUD-005 | Audit search and export | The system shall let auditors search and export (logged). | AUDITOR | Must / C | — | AT-AUD-102 |
|  |  | FR-AUD-006 | Control exception report | The system shall report overrides, exceptions, reversals, waivers, backdated payments, write-offs and self-approvals in reduced-SoD mode. | OWNER | Should / P | BR-SEC-003 | AT-AUD-103 |

### 6.23 Module PWN: Pawn-Backed Loan Extension
| Element | Description | ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|---|---|
| Module ID and name | PWN — Pawn-Backed Loan Extension |  |  |  |  |  |  |  |
| Business purpose | Support pawn-backed lending with physical item inspection, custody, storage, redemption, extension and handling of unredeemed items, which differ from conventional loans. |  |  |  |  |  |  |  |
| Actors and user roles | CLTOFF (inspect, custody); CASHIER; BRMGR (approve valuations, disposals) |  |  |  |  |  |  |  |
| Priority | Could Have |  |  |  |  |  |  |  |
| Business objectives | BO-08 |  |  |  |  |  |  |  |
| Preconditions | Pawn module enabled; legal requirements for pawn operations verified (V-04). |  |  |  |  |  |  |  |
| Main workflow | (1) Item inspected and described with photos, serial numbers, weight and purity (jewellery). (2) Valuation and loan amount within loan-to-value limit. (3) Pawn ticket issued; item sealed and stored with location. (4) Interest and fees per pawn product (often single-period or monthly renewal). (5) Redemption: payment, identity check, item returned with acknowledgement. (6) Extension (renewal) by paying interest/fees. (7) Unredeemed item after grace: handling per verified legal process (notice, holding period, sale, surplus/deficit treatment). |  |  |  |  |  |  |  |
| Alternative and exception workflows | A1 Partial redemption of multiple items; Item missing or damaged in custody: incident record and escalation |  |  |  |  |  |  |  |
| Validation rules | Loan-to-value ≤ product limit; Seal number unique; Redeemer identity matches pledger or authorised person |  |  |  |  |  |  |  |
| Business rules | BR-CLT-001, BR-CLT-003, BR-PWN-001 |  |  |  |  |  |  |  |
| Expected results | Each pawned item is traceable from intake to redemption or disposal. |  |  |  |  |  |  |  |
| Workflows | WF-14 |  |  |  |  |  |  |  |
| Database entities | collateral_assets, collateral_movements, pawn_tickets, pawn_inspections, disposals |  |  |  |  |  |  |  |
| API groups | /api/v1/pawn/tickets, /redeem, /extend, /dispose |  |  |  |  |  |  |  |
| Screens | PG-17 |  |  |  |  |  |  |  |
| Acceptance criteria | Section 24.2.23: AT-PWN-01 |  |  |  |  |  |  |  |
|  |  | FR-PWN-001 | Item inspection | The system shall record physical inspection details (description, serials, weight, purity, condition, photos, inspector). | CLTOFF | Could / C | — | AT-PWN-101 |
|  |  | FR-PWN-002 | Pawn ticket | The system shall issue numbered pawn tickets (EN/KM) with item, loan amount, charges, maturity and redemption terms. | CASHIER | Could / C | BR-DOC-001 | AT-PWN-102 |
|  |  | FR-PWN-003 | Custody and storage | The system shall record seal numbers, storage location and every movement with dual control for vault access. | CLTOFF | Could / C | BR-CLT-001 | AT-PWN-103 |
|  |  | FR-PWN-004 | Redemption | The system shall release items only after full payment and identity verification, recording acknowledgement. | CASHIER | Could / C | BR-CLT-003 | AT-PWN-01 |
|  |  | FR-PWN-005 | Extension | The system shall extend pawn loans on payment of charges per product rules. | CASHIER | Could / C | — | AT-PWN-104 |
|  |  | FR-PWN-006 | Unredeemed items | The system shall manage unredeemed items through a configurable, legally verified process (notices, holding period, disposal approval, sale proceeds application, surplus handling). | BRMGR | Could / C | BR-PWN-001 | AT-PWN-105 |
|  |  | FR-PWN-007 | Pawn reconciliation | The system shall reconcile items in vault with open pawn tickets periodically. | BRMGR | Could / P | — | AT-PWN-106 |

### 7.1 Performance
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-PERF-001 | Common API reads and writes. | p95 ≤ 400 ms; error rate < 0.5 % | k6 load test | Must | Workload W1 |
| NFR-PERF-002 | Borrower and loan search (code, name EN/KM, phone, account number). | p95 ≤ 500 ms for first 25 results | Load test with trigram indexes | Must | Workload W1 |
| NFR-PERF-003 | Repayment schedule generation/preview. | p95 ≤ 300 ms for ≤ 60 installments; ≤ 1 s for 365 daily installments | Benchmark | Must | Workload W1 |
| NFR-PERF-004 | Repayment recording with allocation, receipt and journal. | p95 ≤ 800 ms; sustained 30 repayments/s without errors | Concurrency load test | Must | Workload W1 |
| NFR-PERF-005 | End-of-day processing (accruals, DPD, penalties, snapshots). | 40,000 loans ≤ 30 minutes | Batch benchmark | Must | Workload W1 |
| NFR-PERF-006 | Dashboard loading. | ≤ 3 s using daily snapshots | Browser timing | Should | Snapshots refreshed after end of day |
| NFR-PERF-007 | Report generation. | Branch/month reports ≤ 10 s; portfolio reports as background jobs ≤ 5 min | Report benchmarks | Should | Workload W1 |
| NFR-PERF-008 | Concurrent users. | ≥ 150 concurrent users within PERF-001 | Load test | Must | Workload W1 |

### 7.2 Security
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-SEC-001 | Secure authentication with Argon2id, lockout and MFA for privileged roles. | MFA enforced for configured roles; lockout after 5 failures | Security tests | Must | — |
| NFR-SEC-002 | RBAC with branch-level authorisation and maker-checker enforced server-side. | 100 % endpoints covered by permission tests | Automated tests | Must | — |
| NFR-SEC-003 | Encryption in transit (TLS 1.2+, HSTS). | TLS grade A | TLS scanner | Must | — |
| NFR-SEC-004 | Encryption at rest; field-level encryption of ID numbers and bank accounts. | Values unreadable in dumps | Dump inspection | Must | KMS available |
| NFR-SEC-005 | Session security: short access tokens, rotating refresh tokens, timeouts, CSRF protection. | Configured values verified | Tests | Must | — |
| NFR-SEC-006 | Input validation (Pydantic), ORM parameterisation, CSP. | 0 high DAST findings | OWASP ZAP | Must | — |
| NFR-SEC-007 | Rate limiting on login, reset, exports and payment endpoints. | Login 10/min/IP; exports 20/h/user | Tests | Must | — |
| NFR-SEC-008 | File upload security: type, size, malware scan, private storage, signed URLs. | 0 public objects | Tests; audit | Must | — |
| NFR-SEC-009 | Audit logs append-only and hash-chained. | Daily verification passes | Integrity test | Must | — |
| NFR-SEC-010 | Secrets management and rotation. | 0 secrets in repository | Secret scanning | Must | — |
| NFR-SEC-011 | Independent penetration test before go-live. | No open critical/high findings | Report | Should | — |

### 7.3 Financial Integrity
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-FIN-001 | Accurate calculations matching verified cases. | 100 % of verified cases (Section 19.3, Section 10.9) pass in CI | Calculation regression suite | Must | Expected values reviewed by finance |
| NFR-FIN-002 | Decimal arithmetic only. | 0 float usage for money or rates (static check) | Linters; code review | Must | — |
| NFR-FIN-003 | Transaction atomicity for financial operations. | 100 % of injected failures leave no partial records | Fault injection | Must | — |
| NFR-FIN-004 | Duplicate-request prevention. | 0 duplicates under retry and concurrency tests | TC-PAY-003, TC-PAY-004, TC-DISB-002 | Must | — |
| NFR-FIN-005 | Ledger consistency: stored balances = Σ loan transactions; loan subledger = GL control accounts. | 0 differences nightly | Reconciliation job | Must | — |
| NFR-FIN-006 | Controlled reversals with originals retained. | 0 deletions of financial records | DB privileges; audit query | Must | — |
| NFR-FIN-007 | Schedule versioning. | 100 % of revised schedules have prior versions retained | Database check | Must | — |
| NFR-FIN-008 | Every journal balanced. | 0 unbalanced journals | Constraint; nightly check | Must | — |

### 7.4 Reliability
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-REL-001 | Availability during business hours (07:00–20:00). | ≥ 99.5 % monthly | Uptime monitoring | Must | Single-region hosting |
| NFR-REL-002 | Backups: WAL archiving and daily full; encrypted off-site. | RPO ≤ 15 min | Backup monitoring | Must | — |
| NFR-REL-003 | Recovery. | RTO ≤ 4 h; quarterly restore test with ledger reconciliation | Restore drill | Must | — |
| NFR-REL-004 | Error handling with standard errors and correlation IDs. | 100 % errors in standard format | API tests | Must | — |
| NFR-REL-005 | Monitoring and alerting (availability, errors, end-of-day job, reconciliation differences, backup failures). | Alert within 5 min | Alert drill | Must | — |
| NFR-REL-006 | End-of-day job restartable and idempotent per loan and date. | Restart produces no duplicate accruals or penalties | Chaos test | Must | — |

### 7.5 Maintainability
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-MAINT-001 | Modular monolith with enforced boundaries. | import-linter passes | CI | Must | — |
| NFR-MAINT-002 | Automated tests. | Backend line coverage ≥ 80 %; engine, allocation and posting ≥ 95 % branch coverage | CI | Must | Coverage complements verified cases |
| NFR-MAINT-003 | OpenAPI documentation for all endpoints. | 100 % | CI check | Must | — |
| NFR-MAINT-004 | Alembic migrations reviewed and tested. | All schema changes via migrations | CI | Must | — |
| NFR-MAINT-005 | Structured JSON logging with correlation IDs, no sensitive data. | 100 % requests logged | Log review | Must | — |
| NFR-MAINT-006 | Code quality: Ruff, mypy strict for engine and ledger, ESLint, TypeScript strict. | CI passes | CI | Must | — |

### 7.6 Usability
| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-USA-001 | Khmer and English UI and documents. | 100 % strings translated; native review of templates | Review | Must | — |
| NFR-USA-002 | Responsive interface; collection and field tasks usable on phones (360 px). | Usability test tasks completed | Usability test | Must | — |
| NFR-USA-003 | Clear loan and installment statuses with text labels. | Consistent labels across screens and documents | UI review | Must | — |
| NFR-USA-004 | Borrower search in ≤ 3 interactions from any page. | Measured in usability test | Usability test | Should | — |
| NFR-USA-005 | Clear payment confirmation showing allocation and remaining balances. | Confirmation and receipt show components | UI review | Must | — |
| NFR-USA-006 | Printable Khmer/English documents with correct shaping. | Native visual check passes | Visual test | Must | Embedded Khmer fonts |
| NFR-USA-007 | Accessible forms (WCAG 2.1 AA guidance). | No critical axe violations | axe-core | Should | — |

### 9.2 Loan Status Model
| Action | Pending Acceptance | Accepted | Pending Disbursement | Active | Written Off | Closed | Cancelled |
|---|---|---|---|---|---|---|---|
| Generate/regenerate documents | ● | ○ unsigned only | — | ○ statements | ○ statements | ○ statements | — |
| Accept terms | ● | — | — | — | — | — | — |
| Request/authorise disbursement | — | ● | ● | ○ tranches | — | — | — |
| Record repayment | — | — | — | ● | ● (recovery) | — | — |
| Reverse repayment | — | — | — | ● | ● | ○ via reopening | — |
| Charge penalties | — | — | — | ● | — | — | — |
| Waive fees/penalties | — | — | — | ● | ○ | — | — |
| Settlement quote | — | — | — | ● | ○ | — | — |
| Reschedule/restructure | — | — | — | ● | — | — | — |
| Write off | — | — | — | ● | — | — | — |
| Release collateral | — | — | — | ○ exception | ○ exception | ● | ● |
| Cancel | ● | ● | ● | — | — | — | — |

### 9.3 Workflow Catalogue
| ID | Workflow | Main actors |
|---|---|---|
| WF-01 | Borrower registration and duplicate review | LOANOFF, BRMGR |
| WF-02 | Product configuration and approval | OWNER, CREDAPPR |
| WF-03 | Loan application | LOANOFF |
| WF-04 | Credit assessment and approval | CRANALYST, CREDAPPR |
| WF-05 | Agreement generation and acceptance | LOANOFF, borrower |
| WF-06 | Collateral registration, custody and release | CLTOFF, BRMGR |
| WF-07 | Disbursement | LOANOFF, BRMGR, CASHIER |
| WF-08 | Repayment collection | CASHIER |
| WF-09 | Repayment reversal | ACCT, BRMGR |
| WF-10 | End-of-day delinquency, penalties and collections | System, COLLOFF |
| WF-11 | Rescheduling and restructuring | LOANOFF, CRANALYST, CREDAPPR |
| WF-12 | Early settlement and closure | CASHIER, CLTOFF |
| WF-13 | End-of-day accounting and period close | System, ACCT |
| WF-14 | Pawn loan lifecycle | CLTOFF, CASHIER |
| WF-15 | Write-off and recovery | ACCT, OWNER |
| WF-16 | Daily cash reconciliation | CASHIER, BRMGR |

### 10.1 Inputs and Conventions
| Input | Description | Default |
|---|---|---|
| P | Principal (disbursed) | — |
| Nominal rate R | Annual nominal rate (or monthly rate where the product states it monthly, converted R = monthly × 12) | — |
| Day count | 30/360 periodic (each month = 1/12 year), actual/365 fixed, actual/actual | 30/360 periodic for monthly products (D-02) |
| Periodic rate i | R ÷ periods per year (12 monthly, 52 weekly, 26 biweekly, 4 quarterly) for periodic conventions | — |
| n | Number of installments | — |
| Frequency | Daily, weekly, biweekly, monthly, quarterly, at maturity, custom | Monthly |
| Amortisation | Equal installment, equal principal, interest-only + bullet, bullet, custom | Equal installment |
| First due date | One period after disbursement, or chosen date (irregular first period) | One period |
| Grace | None; principal grace g periods (interest paid); full grace (interest capitalised or deferred) | None |
| Rounding | Half-up to currency minor unit (USD 0.01, KHR 1) or configured increment (e.g., 100 riel for installments) | Half-up, minor unit (D-03) |
| Business-day rule | None, next business day, previous business day (modified following) | Next business day; interest calculated to the scheduled (unadjusted) date (D-08) |

### 10.2 Supported Combinations
| Interest method | Equal installment | Equal principal | Interest-only + bullet | Bullet (single payment) | Custom | Combination | Typical products | Limitations |
|---|---|---|---|---|---|---|---|---|
| Reducing balance (periodic or actual-day) | ✔ (C1) | ✔ (C2) | ✔ (C4) | ✔ (interest at maturity on reducing balance = simple) | ✔ authorised (C6) |  |  |  |
| Flat rate | ✔ (C3) | — (equivalent to C3 split) | — | ✔ (flat interest for term) | — |  |  |  |
| Simple interest (actual/365) | — | — | ✔ | ✔ (C5) | — |  |  |  |
|  |  |  |  |  |  | C1 Reducing balance, equal installment | Personal, consumer, MFI individual loans | Interest share front-loaded; requires care with irregular first period |
|  |  |  |  |  |  | C2 Reducing balance, equal principal | Business and agricultural loans | Higher early installments; affordability check uses first installment |
|  |  |  |  |  |  | C3 Flat rate, equal installment | Small consumer and employee loans, some MFI products | Interest is charged on original principal; effective rate is much higher than the flat rate (E3: 2 % flat per month ≈ 40.05 % nominal annual effective); disclosure and legality must be verified (V-01, V-03); early settlement treatment must be contractual |
|  |  |  |  |  |  | C4 Interest-only + bullet | Trade and working-capital loans, short secured loans | Large final payment risk; collateral usually required |
|  |  |  |  |  |  | C5 Simple interest bullet | Short-term loans, pawn loans, salary advances | Single due date; DPD jumps from 0 to delinquent at maturity |
|  |  |  |  |  |  | C6 Custom schedule | Seasonal agricultural, tranche or negotiated schedules | Requires approval and validation; higher error risk |

### 10.6 Interest Accrual, Missed and Partial Payments, Rate Changes
| Topic | Rule |
|---|---|
| Accrual dates | Interest accrues daily for reporting and settlement (on the loan’s convention) between installment dates; at each due date the scheduled interest becomes due (billed) |
| Missed installments | Scheduled interest and principal remain due; no additional contractual interest is charged on overdue amounts unless the contract defines penalty interest (Section 10.8); the schedule is not regenerated |
| Partial repayment | Allocated by waterfall (Section 11.2); unpaid parts remain due; DPD continues from the oldest unpaid due date |
| Advance payment | Held as unapplied and applied on due dates (default) or treated as prepayment if the borrower requests and the product allows (D-05) |
| Partial prepayment | Reduces principal immediately; remaining schedule regenerated as a new version either reducing installment (same maturity) or reducing term (same installment) (D-18) |
| Rescheduling | New schedule version for outstanding principal from the effective date (Section 6.15) |
| Rate changes | Only if contractually permitted: from the effective date the remaining balance is re-amortised (or installment kept and term changed) in a new schedule version |
| Maturity | After maturity, unpaid amounts stay due; penalty interest if contracted; no new scheduled interest |
| Currency precision | Engine uses the loan currency precision; conversion occurs only in payment allocation |

### 10.7 Early Settlement
| Contract option | Interest included |
|---|---|
| A — Accrued to date (default for reducing balance) | Due unpaid interest + interest accrued from last due date to d on the loan’s convention |
| B — Full current period | Due unpaid interest + full interest of the current period |
| C — Flat-rate contractual rebate | Remaining flat interest reduced by the contractual rebate method (e.g., pro-rata by remaining installments) — formula must be stated in the contract and verified (V-01, V-03) |
| D — No rebate | All scheduled interest (only if lawful and contracted) |

### 10.9 Verified Examples
| # | Payment | Principal | Interest | Balance | Due date | Days | Interest actual/365 | Interest actual/actual (366) |
|---|---|---|---|---|---|---|---|---|
| 1 | 110.02 | 92.02 | 18.00 | 1,107.98 |  |  |  |  |
| 2 | 110.02 | 93.40 | 16.62 | 1,014.58 |  |  |  |  |
| 3 | 110.02 | 94.80 | 15.22 | 919.78 |  |  |  |  |
| 4 | 110.02 | 96.22 | 13.80 | 823.56 |  |  |  |  |
| 5 | 110.02 | 97.67 | 12.35 | 725.89 |  |  |  |  |
| 6 | 110.02 | 99.13 | 10.89 | 626.76 |  |  |  |  |
| 7 | 110.02 | 100.62 | 9.40 | 526.14 |  |  |  |  |
| 8 | 110.02 | 102.13 | 7.89 | 424.01 |  |  |  |  |
| 9 | 110.02 | 103.66 | 6.36 | 320.35 |  |  |  |  |
| 10 | 110.02 | 105.21 | 4.81 | 215.14 |  |  |  |  |
| 11 | 110.02 | 106.79 | 3.23 | 108.35 |  |  |  |  |
| 12 | 109.98 | 108.35 | 1.63 | 0.00 |  |  |  |  |
| Total | 1,320.20 | 1,200.00 | 120.20 |  |  |  |  |  |
| 1 | 218.00 | 200.00 | 18.00 | 1,000.00 |  |  |  |  |
| 2 | 215.00 | 200.00 | 15.00 | 800.00 |  |  |  |  |
| 3 | 212.00 | 200.00 | 12.00 | 600.00 |  |  |  |  |
| 4 | 209.00 | 200.00 | 9.00 | 400.00 |  |  |  |  |
| 5 | 206.00 | 200.00 | 6.00 | 200.00 |  |  |  |  |
| 6 | 203.00 | 200.00 | 3.00 | 0.00 |  |  |  |  |
| Total | 1,263.00 | 1,200.00 | 63.00 |  |  |  |  |  |
| 1–5 | 186.67 | 166.67 | 20.00 | 833.33 → 166.65 |  |  |  |  |
| 6 | 186.65 | 166.65 | 20.00 | 0.00 |  |  |  |  |
| 1 | 355.03 | 333.33 | 21.70 | 666.67 | 28 Feb 2027 | 44 |  |  |
| 2 | 343.52 | 333.33 | 10.19 | 333.34 | 31 Mar 2027 | 31 |  |  |
| 3 | 338.27 | 333.34 | 4.93 | 0.00 | 30 Apr 2027 | 30 |  |  |
| Total | 1,036.82 | 1,000.00 | 36.82 |  |  |  |  |  |
| 1 |  |  |  |  |  | 29 | 14.30 | 14.26 |
| 2 |  |  |  |  |  | 31 | 10.19 | 10.16 |
| 3 |  |  |  |  |  | 30 | 4.93 | 4.92 |
| Total |  |  |  |  |  |  | 29.42 | 29.34 |

### 11.1 Loan Transaction Ledger
| Transaction type | Component | Effect |
|---|---|---|
| DISBURSEMENT | Principal | + outstanding principal |
| FEE_CHARGED / FEE_DEDUCTED | Fee | + outstanding fee / settled at disbursement |
| INTEREST_ACCRUED | Interest (accrued) | + accrued interest (end of day) |
| INTEREST_DUE | Interest (due) | accrued → due at installment due date (scheduled interest) |
| PENALTY_CHARGED | Penalty | + outstanding penalty |
| REPAYMENT_ALLOCATION | Principal / Interest / Fee / Penalty | − outstanding component |
| UNAPPLIED_IN / UNAPPLIED_OUT | Unapplied | + / − unapplied balance |
| WAIVER | Interest / Fee / Penalty | − outstanding component |
| CAPITALISATION | Interest → Principal | − due interest, + principal (approved modification only) |
| WRITE_OFF | Any | − outstanding component; + written-off memo balance |
| RECOVERY | Written-off | + cash recovered against written-off memo |
| REFUND | Unapplied | − unapplied (cash out) |
| REVERSAL | Mirror of original | Exact negation, linked to original |
| ADJUSTMENT | Any | Approved correction with reason |

### 11.4 Balance Definitions and Sources of Truth
| Balance | Definition | Source of truth |
|---|---|---|
| Contractual principal | Principal per executed agreement (current terms version) | loan_terms_versions |
| Disbursed principal | Σ DISBURSEMENT | loan_transactions |
| Outstanding principal | Disbursed + capitalised − principal allocations − principal write-offs ± adjustments | loan_transactions (principal component) |
| Accrued interest (not yet due) | Σ accrued − amounts transferred to due | loan_transactions |
| Due interest (billed, unpaid) | Σ INTEREST_DUE − interest allocations − waivers − write-offs | loan_transactions |
| Paid interest | Σ interest allocations | repayment_allocations / loan_transactions |
| Outstanding fees / penalties | Σ charged − allocated − waived − written off | loan_transactions |
| Unapplied payments | Σ UNAPPLIED_IN − UNAPPLIED_OUT | loan_transactions |
| Amount overdue | Σ unpaid components of installments past due date | repayment_installments (derived from allocations) |
| Total amount due (as of d) | Overdue + components due on d | derived |
| Amount received | Σ completed repayments (excluding reversed) | repayment_transactions |
| Written-off | Σ WRITE_OFF − RECOVERY applied | loan_transactions |
| Payoff amount (as of d) | Settlement quote (Section 10.7) | engine |

### 11.6 Days Past Due and Portfolio at Risk
| Case | Rule | Example |
|---|---|---|
| Partial payment | DPD remains from the oldest installment until it is fully paid | Installment 1 (110.02) due 5 Mar paid 100.00; on 15 Apr DPD = 41 |
| Several unpaid installments | Oldest unpaid determines DPD | Installments 1 and 2 unpaid on 15 Apr → DPD 41 (from 5 Mar) |
| Payment reversal | DPD recalculated as if the payment never occurred | Installment 1 due 5 Mar paid 6 Mar, reversed 20 Mar → DPD on 20 Mar = 15 |
| Backdated payment | DPD recalculated from the value date | Payment value-dated 5 Mar entered 7 Mar → DPD 0 for 6–7 Mar history (snapshots re-run) |
| Rescheduled/restructured loan | DPD from the revised schedule from the effective date; delinquency history and restructuring flag retained; any regulatory requirement to keep prior classification applied when verified (V-09) | — |
| Grace days | DPD counts from the due date; grace affects penalties only unless configured | — |

### 11.7 Corrections, Reversals, Duplicates and Refunds
| Situation | Handling |
|---|---|
| Duplicate submission | Idempotency key returns the original; repeated external reference per channel rejected (or flagged for confirmation for cash) |
| Wrong loan or amount | Reversal (approved) and new correct payment |
| Bounced bank transfer | Reversal with reason “returned” |
| Backdated payment | Allowed within window (default 3 days) without approval; beyond requires approval; recalculation of accruals, penalties and DPD from value date |
| Refund of unapplied | Approved refund request; cash or transfer; journal |
| Reversal of a payment followed by later payments | Reversal re-runs allocation for subsequent payments in value-date order (re-allocation transactions recorded); original allocations kept with reversal links |

### 12.1 Illustrative Chart of Accounts
| Code | Account | Type |
|---|---|---|
| 1000 | Cash on hand (per branch and currency) | Asset |
| 1010 | Bank accounts | Asset |
| 1100 | Loans receivable – principal (by product/branch sub-accounts) | Asset |
| 1110 | Interest receivable (accrued and due) | Asset |
| 1120 | Fees and penalties receivable | Asset |
| 1190 | Allowance for loan losses (impairment) | Contra-asset |
| 1200 | Collateral held for sale (if repossession allowed) | Asset |
| 2000 | Accounts payable | Liability |
| 2100 | Unapplied borrower payments | Liability |
| 2110 | Deferred fee income (if fees are amortised) | Liability |
| 2200 | Taxes payable (only if verified, V-12) | Liability |
| 4000 | Interest income | Revenue |
| 4100 | Fee income | Revenue |
| 4200 | Penalty income | Revenue |
| 4300 | Recoveries of written-off loans | Revenue |
| 5000 | Impairment / provision expense | Expense |
| 5100 | Write-off expense (if direct method) | Expense |
| 5900 | Exchange and rounding differences | Expense/Income |
| 9000 | Memo: written-off loans (off-balance tracking) | Memo |

### 12.2 Accounting Entries
| # | Event | Debit | Credit | Example |
|---|---|---|---|---|
| 1 | Loan disbursement (1,200.00, processing fee 24.00 deducted, fee recognised at disbursement) | 1100 Loans receivable 1,200.00 | 1000/1010 Cash or bank 1,176.00; 4100 Fee income 24.00 (or 2110 Deferred fee income if amortised) | 1,200.00 |
| 2 | Principal repayment (92.02) | 1000/1010 Cash or bank 92.02 | 1100 Loans receivable 92.02 | — |
| 3 | Interest accrual (accrual basis; e.g., month-end accrual 18.00) | 1110 Interest receivable 18.00 | 4000 Interest income 18.00 | — |
| 4 | Interest collection (18.00, previously accrued) | 1000/1010 Cash 18.00 | 1110 Interest receivable 18.00 | Cash-basis alternative: Dr Cash / Cr 4000 on collection |
| 5a | Fee recognition (charged, e.g., late fee 5.00) | 1120 Fees receivable 5.00 | 4100 Fee income 5.00 | — |
| 5b | Fee collection (5.00) | 1000 Cash 5.00 | 1120 Fees receivable 5.00 | — |
| 6a | Penalty recognition (3.00) | 1120 Penalties receivable 3.00 | 4200 Penalty income 3.00 | Or recognised on collection per policy |
| 6b | Penalty collection (3.00) | 1000 Cash 3.00 | 1120 Penalties receivable 3.00 | — |
| 7 | Loan write-off (principal 500.00, interest receivable 40.00), allowance method | 1190 Allowance 540.00 | 1100 Loans receivable 500.00; 1110 Interest receivable 40.00 | Memo 9000 tracks written-off amounts |
| 8 | Recovery of written-off loan (120.00 cash) | 1000/1010 Cash 120.00 | 4300 Recoveries 120.00 | — |
| 9 | Payment reversal (100.00 repayment allocated 3.00 penalty, 5.00 fee, 18.00 interest, 74.00 principal) | 1120 3.00 + 1120 5.00; 1110 18.00; 1100 74.00 | 1000/1010 Cash 100.00 | Exact mirror of original |
| 10 | Loan restructuring with capitalisation of due interest (30.00) | 1100 Loans receivable 30.00 | 1110 Interest receivable 30.00 | Without capitalisation: no entry at restructuring; impairment/classification effects per policy (V-09) |
| 11 | Loan closure (final payment 108.35 principal + 1.63 interest) | 1000 Cash 109.98 | 1100 108.35; 1110 1.63 (or 4000 if cash basis) | Closure itself has no further entry; any residual rounding < 0.01 not permitted (balances must be zero) |
| 12 | Cash-to-bank settlement (branch deposits 5,000.00) | 1010 Bank 5,000.00 | 1000 Cash on hand 5,000.00 | — |
| 13 | Unapplied payment received (39.98) | 1000 Cash 39.98 | 2100 Unapplied borrower payments 39.98 | Applied later: Dr 2100 / Cr 1100 or 1110 |
| 14 | Waiver of penalty (3.00, previously recognised) | 4200 Penalty income 3.00 (or waiver expense) | 1120 Penalties receivable 3.00 | — |
| 15 | Impairment provision (by approved methodology) | 5000 Impairment expense | 1190 Allowance | Amounts from approved model (V-09, V-10) |
| 16 | Interest accrual suspension (policy: stop accrual after DPD > threshold; reverse unpaid accrued interest) | 4000 Interest income | 1110 Interest receivable | Threshold and treatment to confirm (D-10) |

### 12.4 Contractual vs Accounting Recognition
| Topic | Loan ledger (contractual) | Accounting (configurable policy) |
|---|---|---|
| Interest | Accrued daily; due on installment dates | Accrual or cash basis; suspension after DPD threshold; effective-interest method if required (V-10) |
| Fees | Charged per contract; may be deducted at disbursement | Recognise immediately or amortise over loan life |
| Penalties | Charged per rule | Recognise on charge or on collection |
| Restructuring | New terms and schedule versions | Possible modification gain/loss, classification and provisioning effects (V-09) |
| Write-off | Components moved to written-off memo | Allowance or direct expense method |

### 13.2 Table Catalogue
| Domain | Tables | Purpose |
|---|---|---|
| Organisation and access | companies, branches, users, roles, permissions, user_roles, role_permissions, user_branch_access, approval_limits, delegations, user_sessions, login_history, audit_logs | Structure and RBAC |
| Configuration | currencies, exchange_rates, holiday_calendars, holidays, document_sequences, document_templates, system_settings, feature_flags | Shared settings |
| Borrowers | borrowers, borrower_identifications, borrower_addresses, borrower_contacts, borrower_employment, borrower_income_records, borrower_liabilities, borrower_relationships (emergency contacts, representatives), borrower_notes, complaints | Borrower master |
| Products | loan_products, loan_product_versions, product_fee_rules, penalty_rules, penalty_rule_versions, allocation_waterfalls, product_document_requirements, product_approval_matrix | Configuration |
| Applications | loan_applications, application_versions, application_documents, application_collateral, application_guarantors, application_comments, application_status_history | Origination |
| Credit | credit_assessments, assessment_items, approval_decisions, application_conditions, policy_exceptions | Decisions |
| Loans | loans, loan_terms_versions, repayment_schedules (versions), repayment_installments, loan_transactions, loan_balances (cache), loan_balance_snapshots, loan_status_history, loan_delinquency_status | Loan accounts |
| Collateral | collateral_assets, collateral_valuations, loan_collateral, collateral_movements, guarantors, loan_guarantors, pawn_tickets | Security |
| Disbursement and repayment | disbursements, repayment_transactions, repayment_allocations, payment_reversals, receipts, unapplied_balances (via loan_transactions), refunds, settlement_quotes, loan_closures, cashier_sessions | Money movements |
| Collections and restructuring | collection_assignments, collection_activities, promises_to_pay, restructuring_requests, restructuring_versions, fee_assessments, fee_waivers, write_offs | Servicing |
| Accounting | chart_of_accounts, account_mappings, accounting_periods, journal_entries, journal_lines, bank_accounts, bank_transactions, reconciliation_records | Ledger |
| Supporting | attachments, document_versions, document_access_logs, generated_documents, notifications, notification_templates, notification_rules, notification_deliveries, communication_consents, idempotency_keys, import_batches, export_logs, report_jobs | Platform |

### 13.3 Key Tables (Data Dictionary)
| Column | Type | Null | Default | Constraint / index | Purpose |
|---|---|---|---|---|---|
| loan_account_no | varchar(30) | No | generated | UNIQUE (company_id, loan_account_no) | Branch + product + sequence + check digit |
| borrower_id | uuid | No | — | FK borrowers; INDEX | Borrower |
| branch_id | uuid | No | — | FK; INDEX (branch_id, status) | Branch scope |
| application_id | uuid | No | — | FK; UNIQUE | Origin |
| product_version_id | uuid | No | — | FK | Product version used |
| currency | char(3) | No | — | — | Loan currency |
| status | varchar(30) | No | ‘PENDING_ACCEPTANCE’ | CHECK in statuses | Lifecycle |
| current_terms_version_id | uuid | Yes | — | FK | Effective terms |
| current_schedule_id | uuid | Yes | — | FK | Active schedule version |
| approved_amount | numeric(18,2) | No | — | CHECK > 0 | Approval |
| contractual_principal | numeric(18,2) | No | — | CHECK ≤ approved_amount | Executed agreement |
| disbursed_principal | numeric(18,2) | No | 0 | CHECK ≤ contractual_principal | Cache of Σ disbursements |
| restructure_count | int | No | 0 | — | Flags |
| row_version | int | No | 1 | — | Optimistic lock |

### 13.5 Design Topics
| # | Topic | Design |
|---|---|---|
| 1 | Loan account identifiers | loan_account_no = branch code (3) + product code (3) + yearly sequence (6) + check digit (mod-10), unique per company; never reused |
| 2 | Monetary precision | NUMERIC(18,2); currency precision table; rounding per Section 10.5 |
| 3 | Interest precision | Rates NUMERIC(12,8); Decimal 28+ digits; accrual detail NUMERIC(18,6); posted amounts rounded |
| 4 | Transactional consistency | One command per DB transaction including loan transactions, allocations, receipt, journal and audit; jobs enqueued transactionally |
| 5 | Repayment allocation | repayment_allocations per component and installment; deferred check Σ = amount − unapplied |
| 6 | Schedule versioning | repayment_schedules versions; one ACTIVE; installments immutable; reason codes |
| 7 | Balance reconstruction | loan_transactions append-only with value and posting dates; balances = Σ; snapshots for speed |
| 8 | Historical loan terms | loan_terms_versions with effective dates; executed documents linked |
| 9 | Multi-branch access | branch_id columns; user_branch_access; repository scope filters |
| 10 | Multi-company isolation | company_id everywhere; optional PostgreSQL row-level security with app.company_id session setting |
| 11 | Duplicate payment prevention | Unique idempotency key; unique external reference per channel |
| 12 | Audit history | audit_logs hash-chained; status history tables |
| 13 | Soft deletion | Master data only (deleted_at); financial data never deleted |
| 14 | Indexing | Section 13.6 |
| 15 | Database constraints | CHECKs on amounts and statuses; exclusion and unique indexes; deferred triggers for balancing |
| 16 | Data retention | Configured per category after legal confirmation (D-17, V-05); loan records retained at least the configured years after closure |
| 17 | Concurrency control | SELECT … FOR UPDATE on loan row for disbursements, repayments, reversals, waivers, restructuring; consistent lock order (loan → installments); optimistic locking for master data |
| 18 | Idempotency | idempotency_keys table (key, request hash, response, status, expiry) plus unique keys on business tables; end-of-day unique index on (loan, source, component, type, date) |
| 19 | Loan ledger vs accounting | Every loan transaction references its journal; nightly reconciliation of Σ by component to control accounts per branch and product |

### 13.6 Indexes
| Table | Index | Purpose |
|---|---|---|
| borrowers | trigram on names EN/KM; (company_id, phone_hash); (company_id, id_number_hash) | Search and duplicates |
| loan_applications | (branch_id, status, created_at) | Queues |
| loans | (branch_id, status); (borrower_id) | Portfolio and lookups |
| repayment_installments | partial (due_date) on open statuses | DPD and expected collections |
| loan_transactions | (loan_id, value_date) per partition | Balances and statements |
| repayment_transactions | (loan_id, value_date); unique (channel, external_reference) | History and duplicates |
| loan_balance_snapshots | (snapshot_date, branch_id, product_id) | PAR and reports |
| journal_lines | (account_id), (loan_id) | Ledger and drill-down |
| collection_activities | (loan_id, created_at); (officer_id, follow_up_date) | Collections |

### 15.1 Conventions
| Topic | Convention |
|---|---|
| Base path and versioning | /api/v1; breaking changes only in a new version; old version supported for at least one release |
| Format | JSON, UTF-8; snake_case fields; dates YYYY-MM-DD; timestamps ISO 8601 with offset |
| Money | Decimal strings with currency, e.g. {"amount": "110.02", "currency": "USD"}; never JSON numbers; server rejects more decimals than the currency precision |
| Authentication | Short-lived access token (JWT, 15 minutes) in memory; refresh token in HttpOnly, Secure, SameSite=Strict cookie; CSRF token for cookie-authenticated mutations |
| Authorisation | Permission + branch scope + approval limit + SoD evaluated on the server for every request (FR-AUTH-012) |
| Idempotency | Idempotency-Key header required on all financial commands (disbursements, repayments, reversals, waivers, refunds, write-offs, settlements, journals); same key + same body returns the stored response; same key + different body → 409 IDEMPOTENCY_CONFLICT |
| Concurrency | If-Match with row_version (ETag) on updates of master data; financial commands lock the loan server-side |
| Pagination | Cursor-based ?limit=50&cursor=…; limit ≤ 200 |
| Filtering and sorting | ?branch_id=…&status=ACTIVE&sort=-disbursed_at; whitelisted fields only |
| Errors | RFC 9457 problem details: type, title, status, code, detail, errors[] (field, code, message), trace_id |
| Business actions | Expressed as sub-resource commands (POST /loans/{id}/repayments, POST /applications/{id}/approve), not generic PATCH of status |
| Rate limiting | Per user and per IP; stricter on login and password reset |
| Audit | Every mutating request produces an audit entry with correlation ID |

### 15.2 Endpoint Catalogue
| Method and path | Purpose | Request (key fields) | Response | Permission | Validation and business rules | Errors | Idempotency |
|---|---|---|---|---|---|---|---|
| POST /auth/login | Sign in | username, password, mfa_code? | access token; refresh cookie | Public | Lockout after configured failures | 401, 423, 429 | No |
| POST /auth/refresh | Renew token | refresh cookie | access token | Authenticated | Rotation; reuse detection revokes family | 401 | No |
| POST /auth/password-reset | Request/complete reset | email or token, new_password | 204 | Public | Uniform response; token single-use | 422, 429 | No |
| GET/POST/PATCH /users, /roles | User and role admin | profile, roles, branches | user | user.manage | Admin cannot grant self financial permissions without Owner approval (BR-SEC-002) | 403, 409 | No |
| GET/POST/PATCH /branches, /settings | Organisation | branch data, settings | entity | org.manage | Currency precision locked after use | 409 | No |
| GET/POST/PATCH /borrowers | Borrower register | identity, addresses, contacts, income | borrower (masked fields) | borrower.view / .edit | Duplicate check returns candidates (BR-BOR-001) | 409 POSSIBLE_DUPLICATE | No |
| GET /borrowers/{id}/history | Loans, applications, payments | — | timeline | borrower.view | Branch scope | 403 | No |
| GET/POST /products, POST /products/{id}/versions | Products | full configuration | product version | product.manage | Validation of ranges; new version only, never edits used version (BR-PRD-002) | 422 | No |
| POST /products/{id}/versions/{v}/approve | Activate version | comment | version ACTIVE | product.approve | Maker ≠ checker | 403 | Yes |
| POST /calculations/schedule-preview | Preview schedule | principal, rate, method, day_count, frequency, term, dates, grace, rounding | installments, totals, APR/IRR | calc.preview | Stateless; no persistence (FR-CALC-012) | 422 | No |
| POST /applications | Create application | borrower_id, product_version_id, amount, term, purpose | application DRAFT | application.create | Product limits | 422 | No |
| POST /applications/{id}/submit | Submit | — | SUBMITTED + snapshot | application.create | Required documents and fields | 409 INVALID_STATE, 422 | Yes |
| POST /applications/{id}/assessment | Save assessment | income, expenses, debts, scores, recommendation | assessment | credit.assess | DSR computed server-side | 409 | No |
| POST /applications/{id}/approve | Approve (level n) | approved_amount, term, rate, conditions | decision | credit.approve | Limit, level, maker ≠ approver (BR-SEC-003) | 403 APPROVAL_LIMIT_EXCEEDED, SOD_VIOLATION | Yes |
| POST /applications/{id}/reject, /return, /withdraw | Decisions | reason code, comment | status | per action | Status–action matrix (15.4) | 409 | Yes |
| POST /applications/{id}/accept-terms | Record borrower acceptance; create loan | executed document id, acceptance method | loan PENDING_DISBURSEMENT | agreement.execute | Executed document required (BR-DOC-002) | 409, 422 | Yes |
| GET/POST /collateral, /collateral/{id}/valuations, /movements | Collateral | asset, owner, valuation | asset | collateral.manage | Release requires closure or approval (BR-CLT-003) | 409 | Movements yes |
| POST /loans/{id}/disbursements | Request disbursement | amount, method, bank account, value date | disbursement REQUESTED | disbursement.request | Checks list (FR-DISB-002) | 409, 422 | Yes |
| POST /disbursements/{id}/authorise | Authorise | comment | AUTHORISED | disbursement.authorise | Requester ≠ authoriser | 403 | Yes |
| POST /disbursements/{id}/confirm | Confirm payout | external_reference, cash session | loan ACTIVE; schedule ACTIVE; journal | disbursement.confirm | Atomic; total ≤ commitment (BR-DISB-002) | 409 DUPLICATE_DISBURSEMENT | Yes |
| GET /loans, /loans/{id} | Loan list and detail | filters | loan with balances | loan.view | Branch scope | 403 | No |
| GET /loans/{id}/schedule?version= | Schedule | — | installments with paid amounts | loan.view | — | 404 | No |
| GET /loans/{id}/balances?as_of= | Balances as of date | as_of | components | loan.view | Recomputed from ledger | 422 | No |
| GET /loans/{id}/transactions | Ledger | date range | transactions | loan.view | — | — | No |
| POST /loans/{id}/repayments | Record repayment | amount, currency, method, value_date, external_reference | repayment, allocations, receipt no, new balances | repayment.create | Cash session open; backdating window; waterfall (BR-PAY-001..004) | 409 DUPLICATE_REFERENCE, 403 backdate | Required |
| POST /repayments/{id}/reversal-requests | Request reversal | reason code, comment | request | repayment.reverse.request | Not already reversed | 409 | Yes |
| POST /reversal-requests/{id}/approve | Approve and execute reversal | comment | reversal transactions; recalculated DPD | repayment.reverse.approve | Approver ≠ requester ≠ original cashier (configurable) (BR-PAY-006) | 403, 409 PERIOD_CLOSED handling | Yes |
| POST /loans/{id}/refunds | Refund unapplied | amount, method | refund | refund.create + approval | ≤ unapplied balance | 422 | Yes |
| GET /loans/{id}/settlement-quote?date= | Payoff quote | settlement date | quote with components, validity | loan.view | Option A–D per contract | 422 | No |
| POST /loans/{id}/settlements | Full settlement and closure | quote_id, payment details | loan CLOSED_EARLY_SETTLEMENT | repayment.create | Quote valid; exact amount (BR-CLS-001) | 409 QUOTE_EXPIRED | Yes |
| POST /loans/{id}/prepayments | Partial early repayment | amount, option (reduce term / installment) | new schedule version | repayment.create + loan.modify | D-18 option; new schedule version | 409 | Yes |
| POST /loans/{id}/close | Close paid loan | — | CLOSED_PAID | loan.close | All components zero (BR-CLS-002) | 409 OUTSTANDING_BALANCE | Yes |
| POST /fees/assessments, /fees/waivers | Charges and waivers | loan, type, amount, reason | assessment/waiver | fee.assess / fee.waive | Waiver limits and approval | 403, 422 | Yes |
| GET/POST /collections/assignments, /activities, /promises | Collections | officer, contact outcome, promise | records | collection.manage | Contact hours and frequency limits (BR-COLL-003) | 422 CONTACT_NOT_ALLOWED | No |
| POST /loans/{id}/restructuring-requests | Request modification | type, proposed terms | proposal with comparison | restructure.request | Eligibility | 409 | Yes |
| POST /restructuring-requests/{id}/approve, /execute | Approve and execute | comment; executed document | new terms and schedule version | restructure.approve / .execute | Executed agreement required; maker ≠ checker | 403, 409 | Yes |
| POST /loans/{id}/write-off-requests, /approve | Write-off | components, reason | WRITTEN_OFF | writeoff.request / .approve | Policy thresholds (D-11) | 403 | Yes |
| GET/POST /accounting/accounts, /mappings | Chart and mappings | account data | entity | accounting.configure | Used accounts cannot be deleted | 409 | No |
| POST /accounting/journals, /journals/{id}/approve | Manual journal | lines | journal | journal.create / .approve | Balanced; open period; maker ≠ checker | 422 UNBALANCED, 409 PERIOD_CLOSED | Yes |
| POST /accounting/journals/{id}/reverse | Reverse journal | reason | reversal journal | journal.reverse | Not already reversed | 409 | Yes |
| POST /accounting/periods/{id}/close, /reopen | Period control | — | status | period.close / Owner | Close checklist complete | 409 | Yes |
| POST /accounting/bank-statements, /reconciliations | Import and reconcile | CSV, matches | reconciliation | reconcile.manage | Format per bank (DP-03) | 422 | Import yes |
| GET /reports/{code}, POST /reports/{code}/exports | Reports and exports | parameters, format | data / job | report.{code}.view / export | Branch scope; export logged (FR-RPT-008) | 403 | No |
| GET /documents/{id}/download-url | Signed URL | — | URL valid ≤ 5 min | document.view | Category permission; access logged | 403 | No |
| GET /audit-logs | Audit search | filters | entries | audit.view | Read-only | 403 | No |
| POST /pawn/tickets, /tickets/{id}/redeem, /extend, /dispose | Pawn module | item, valuation, terms | ticket | pawn.* | Module enabled (D-20); disposal per verified law (V-04) | 409 | Yes |

### 15.4 Status–Action Matrix (Applications and Loans)
| Status | Allowed actions (API) | Resulting status |
|---|---|---|
| DRAFT | edit, submit, withdraw | SUBMITTED, WITHDRAWN |
| SUBMITTED | assign analyst, return, withdraw | UNDER_ASSESSMENT, RETURNED, WITHDRAWN |
| UNDER_ASSESSMENT | save assessment, recommend, return | PENDING_APPROVAL, RETURNED |
| RETURNED | edit, resubmit, withdraw | SUBMITTED, WITHDRAWN |
| PENDING_APPROVAL | approve (level n), approve with conditions, reject, return | PENDING_APPROVAL (next level), APPROVED, REJECTED, RETURNED |
| APPROVED | generate documents, accept terms, cancel, expire (job) | LOAN CREATED, CANCELLED, EXPIRED |
| REJECTED / WITHDRAWN / EXPIRED / CANCELLED | view only; new application may reference it | — |
| Loan PENDING_DISBURSEMENT | request / authorise / confirm disbursement, cancel | ACTIVE, CANCELLED |
| Loan ACTIVE | repay, reverse, fee, waive, prepay, settle, restructure, write off | ACTIVE, CLOSED_*, WRITTEN_OFF |
| Loan WRITTEN_OFF | record recovery, close recovered | CLOSED_RECOVERED |
| Loan CLOSED_* | view, statement, approved reopening for correction only | ACTIVE (audited) |

### 16.2 Page Catalogue
| ID | Page | Users | Main content and actions | Key API |
|---|---|---|---|---|
| PG-01 | Login | All | Credentials, MFA, language switch | /auth/login |
| PG-02 | Forgot password | All | Request and complete reset | /auth/password-reset |
| PG-03 | Dashboard | Role-specific | Management, officer, collection, cashier widgets; branch filter; drill-down (metric definitions Section 18.1) | /reports/dashboard-* |
| PG-04 | Borrower register | LOANOFF, BRMGR | Search (name EN/KM, phone, ID, code), filters, duplicate warnings | /borrowers |
| PG-05 | Borrower profile | LOANOFF, CRANALYST | Identity, contacts, income, liabilities, documents, loans, payments, notes, complaints | /borrowers/{id}, /history |
| PG-06 | Application form | LOANOFF | Multi-step: product, amount/term, income and expenses, collateral, guarantors, documents, preview schedule, submit | /applications, /calculations/schedule-preview |
| PG-07 | Credit assessment | CRANALYST | Cash-flow analysis, DSR, credit history, checklist, risk grade, recommendation | /applications/{id}/assessment |
| PG-08 | Approval queue | CREDAPPR, BRMGR | Pending items by level and limit, application summary, approve/reject/return with conditions | /applications?status=PENDING_APPROVAL |
| PG-09 | Loan account detail | All with loan.view | Header (status, DPD, outstanding), tabs (16.3), allowed actions only | /loans/{id} |
| PG-10 | Repayment schedule | LOANOFF, CASHIER | Installments with due, paid, unpaid, status; version selector; comparison | /loans/{id}/schedule |
| PG-11 | Calculator / schedule preview | LOANOFF | Stateless preview of any product method; export PDF marked “Illustration” | /calculations/schedule-preview |
| PG-12 | Disbursement | LOANOFF, BRMGR, CASHIER | Checklist, request, authorise, confirm, fee deductions, net proceeds | /disbursements |
| PG-13 | Delinquency dashboard | COLLOFF, BRMGR | Buckets, PAR, overdue list, assignments, promises due | /collections, /reports/RPT-12.. |
| PG-14 | Repayment collection | CASHIER | Loan search, amount due display, payment entry, allocation preview, confirm, receipt | /loans/{id}/repayments |
| PG-15 | Receipt print | CASHIER | Bilingual receipt; reprint marked “COPY” | /repayments/{id}/receipt |
| PG-16 | Collection activity | COLLOFF | Contact log, outcomes, promises, follow-ups, fee waiver requests | /collections/activities |
| PG-17 | Collateral register | CLTOFF | Assets, valuations, custody, movements, release; pawn tickets when enabled | /collateral, /pawn |
| PG-18 | Restructuring | LOANOFF, CREDAPPR | Request, proposed terms, before/after comparison, approval, execution | /restructuring-requests |
| PG-19 | Loan closure | LOANOFF, CASHIER | Settlement quote, settlement, closure checklist, collateral release, closure letter | /settlement-quote, /settlements, /close |
| PG-20 | Product configuration | OWNER, CREDAPPR | Product versions, rates, fees, penalty rules, waterfall, test preview, approval | /products |
| PG-21 | Users, permissions and audit | SYSADMIN, AUDITOR | Users, roles, branch access, limits, SoD conflicts, audit log search | /users, /roles, /audit-logs |
| PG-22 | Company and branch settings | SYSADMIN, OWNER | Company, branches, currencies, rates, holidays, numbering, notification templates | /settings |
| PG-23 | Accounting | ACCT | Chart, mappings, journals, approvals, periods, bank reconciliation, trial balance | /accounting/* |
| PG-24 | Reports | By report permission | Catalogue, parameters, preview, export (logged) | /reports |

### 16.3 Loan Account Page Tabs
| Tab | Content |
|---|---|
| Summary | Borrower, product version, terms version, status, key dates, outstanding by component, DPD, bucket, flags (restructured, written off) |
| Schedule | Active schedule with paid/unpaid amounts; history of versions |
| Transactions | Ledger with value and posting dates, reversals linked |
| Repayments | Receipts, allocations, reversals, unapplied balance |
| Collateral and guarantors | Linked assets, coverage, custody |
| Collections | Activities, promises, assignments |
| Documents | Agreement versions, receipts, letters (signed URLs) |
| Audit | Audit entries for the loan |

### 17.1 Threat Model (Summary)
| Threat | Example | Primary controls |
|---|---|---|
| Insider fraud | Cashier records a payment without cash, reverses it later; officer creates fictitious borrower and loan | Maker-checker on disbursements and reversals; cashier sessions with counts; control exception report (RPT-42); duplicate detection; branch rotation reports |
| Privilege misuse | Administrator grants self disbursement rights | SoD rules; role changes involving financial permissions need Owner approval; audit of role changes |
| Account takeover | Phished password | MFA (mandatory for approvers, cashiers, accountants, administrators); lockout; anomaly alerts on new device/IP |
| Data leakage | Bulk export of borrower IDs and phones | Export permissions, masking, watermarking, export logs, rate limits |
| Tampering | Edit of posted transactions through SQL | Append-only tables with revoked UPDATE/DELETE; hash-chained audit; DB access via bastion only; DBA actions logged |
| Web attacks | XSS, CSRF, injection, IDOR | Framework escaping, CSP, CSRF tokens, ORM parameterisation, object-level authorisation with branch scope |
| Document exposure | Public link to ID scan | Private object storage; signed URLs ≤ 5 minutes; access logs |
| Availability | Ransomware, outage | Immutable off-site backups; tested restore; least-privilege infrastructure |

### 17.4 Data Protection
| Data | Protection |
|---|---|
| National ID, passport and business registration numbers | Encrypted at application level (AES-256-GCM, envelope keys); hash for search; masked display (last 4) unless permission |
| Phone and address | Stored plaintext for operations; masked in lists for roles without need; exports permissioned |
| Income, liabilities, credit reports | Restricted to credit roles and branch |
| Documents and photos | Private bucket, server-side encryption, signed URLs, virus scan, file-type validation |
| Backups | Encrypted, separate keys and account |
| Logs | No passwords, tokens, OTPs, full ID numbers or document contents; structured logging with redaction filters (NFR-SEC) |
| Transport | TLS 1.2+ (1.3 preferred); HSTS |

### 18.1 Metric Definitions
| Metric | Definition | Source |
|---|---|---|
| Outstanding principal | Σ principal component of loan ledger at reporting date for ACTIVE loans (excludes written-off) | loan_transactions / snapshots |
| Gross loan portfolio | Σ outstanding principal of ACTIVE loans | snapshots |
| Disbursed amount (period) | Σ confirmed disbursements with value date in period, excluding reversed | disbursements |
| Collections (period) | Σ completed repayments with value date in period, excluding reversed, split by component | repayment_allocations |
| Expected collections (period) | Σ installment components with payment due date in period, plus overdue at start of period | repayment_installments |
| Collection rate | Amount collected against amounts due in the period ÷ amounts due in the period (current due only, overdue measured separately); definition displayed on the report | derived |
| DPD | Section 11.6 (BR-COLL-001) | engine |
| PAR(n) | Section 11.6 (BR-COLL-002); example PAR30 = 45,000 ÷ 1,000,000 = 4.50 % | snapshots |
| Arrears amount | Σ unpaid principal + interest (configurably fees, penalties) past due | installments |
| Arrears rate | Arrears amount ÷ gross loan portfolio (a different measure from PAR — both labelled) | derived |
| Write-off ratio | Σ principal written off in period ÷ average gross loan portfolio in period | ledger |
| Interest income | Per accounting policy (accrual or cash basis) from the general ledger (V-10) | journal_lines |
| Yield on portfolio (nominal) | Interest and fee income in period ÷ average gross loan portfolio, annualised by days | GL + snapshots |
| Debt-service ratio (DSR) | Σ monthly installments of all debts (including proposed) ÷ monthly verified net income; example 260.02 ÷ 800 = 32.50 % | assessment |
| Collateral coverage | Latest accepted collateral value (after configured haircut) ÷ outstanding exposure | collateral |
| Approval rate | Applications approved ÷ applications decided in period | applications |
| Turnaround time | Median working days from submission to decision and from approval to disbursement | status history |

### 18.2 Report Catalogue — Portfolio and Collections
| ID | Report | Purpose and content | Users | Parameters |
|---|---|---|---|---|
| RPT-01 | Portfolio summary | Number and outstanding by product, branch, currency, status | OWNER, BRMGR | Date, branch, product, currency |
| RPT-02 | Loan register | All loans with key terms, balances, DPD | BRMGR, AUDITOR | Date, status, filters |
| RPT-03 | Disbursement report | Disbursements by date, product, officer, method; fees deducted; net paid | BRMGR, ACCT | Period |
| RPT-04 | New loans and growth | New loans, average size, growth vs prior period | OWNER | Period |
| RPT-05 | Portfolio by loan officer | Clients, loans, outstanding, PAR per officer | BRMGR | Date |
| RPT-06 | Portfolio by sector and purpose | Concentration by purpose, sector, province | OWNER, CRANALYST | Date |
| RPT-07 | Maturity profile | Outstanding by remaining term and maturity month | OWNER, ACCT | Date |
| RPT-08 | Restructured loans | Loans with modifications, type, date, counts, current DPD | OWNER, CREDAPPR | Date |
| RPT-09 | Closed loans | Closures by type (paid, early settlement, recovered) | BRMGR | Period |
| RPT-10 | Loan statement | Per-loan transactions and balances (borrower copy) | LOANOFF, CASHIER | Loan, period |
| RPT-11 | Schedule vs actual | Scheduled vs received by installment | LOANOFF | Loan |
| RPT-12 | Daily collection report | Receipts by cashier, method, component; reversals | CASHIER, BRMGR | Date |
| RPT-13 | Due list | Installments due in a period by officer | LOANOFF, COLLOFF | Period |
| RPT-14 | Overdue list | Overdue loans with amounts, DPD, contact data, assigned officer | COLLOFF | Date |
| RPT-15 | Aging / bucket report | Count and outstanding by DPD bucket | OWNER, BRMGR | Date |
| RPT-16 | Collection performance | Expected vs collected, collection rate by officer and branch | BRMGR | Period |
| RPT-17 | PAR report | PAR1/7/30/60/90 by branch, product, officer; trend | OWNER, BRMGR | Date, thresholds |
| RPT-18 | Promise-to-pay tracking | Promises made, kept, broken | COLLOFF, BRMGR | Period |
| RPT-19 | Collection activity log | Contacts by officer and outcome; flags contacts outside allowed hours | BRMGR, AUDITOR | Period |
| RPT-20 | Roll-rate (transition) report | Movement of outstanding between buckets month to month | OWNER | Two dates |

### 18.3 Report Catalogue — Financial, Risk and Control
| ID | Report | Purpose and content | Users | Parameters |
|---|---|---|---|---|
| RPT-21 | Trial balance | Accounts with opening, movements, closing | ACCT | Period |
| RPT-22 | General ledger detail | Journal lines by account with source links | ACCT, AUDITOR | Period, account |
| RPT-23 | Journal register | Journals by source, manual journals, reversals | ACCT, AUDITOR | Period |
| RPT-24 | Income statement (management) | Interest, fee, penalty income; impairment; expenses | OWNER, ACCT | Period |
| RPT-25 | Balance sheet (management) | Assets, liabilities, equity from GL | OWNER, ACCT | Date |
| RPT-26 | Interest income and accrual | Accrued, due, collected interest by product; suspended accrual | ACCT | Period |
| RPT-27 | Fees and penalties | Charged, collected, waived, reversed | ACCT, BRMGR | Period |
| RPT-28 | Subledger reconciliation | Loan ledger components vs GL control accounts; differences | ACCT | Date |
| RPT-29 | Cashier and bank reconciliation | Cashier sessions, variances, bank matches and outstanding items | ACCT | Period |
| RPT-30 | Write-off and recovery | Write-offs by date and reason; recoveries | OWNER, ACCT | Period |
| RPT-31 | Application pipeline | Applications by status and age | BRMGR | Date |
| RPT-32 | Approval and rejection analysis | Approval rate, reasons, approver | CREDAPPR | Period |
| RPT-33 | Turnaround time | Submission-to-decision and approval-to-disbursement times | OWNER | Period |
| RPT-34 | Policy exceptions | Approved exceptions and their performance | OWNER, AUDITOR | Period |
| RPT-35 | Risk grade distribution | Outstanding and PAR by internal risk grade | CREDAPPR | Date |
| RPT-36 | Vintage analysis | Delinquency by disbursement cohort and months on book | OWNER | Cohorts |
| RPT-37 | Concentration report | Top borrowers, groups and guarantors exposure | OWNER | Date |
| RPT-38 | Loan classification and provision (policy-based) | Classification and allowance per the institution’s approved policy (V-09) | ACCT, OWNER | Date |
| RPT-39 | Large exposure and related-party | Exposures above threshold; related borrowers | OWNER, AUDITOR | Date |
| RPT-40 | Cash-flow forecast | Scheduled inflows by week/month vs planned disbursements | OWNER, ACCT | Horizon |
| RPT-41 | Collateral coverage | Coverage ratio per loan; expired valuations; collateral in custody | CLTOFF, CREDAPPR | Date |
| RPT-42 | Control exceptions | SoD overrides, backdated payments, reversals, waivers, after-hours actions, manual journals, reopened loans, export volume | AUDITOR, OWNER | Period |

### 18.5 Dashboards
| Dashboard | Key widgets |
|---|---|
| Management | Gross portfolio, disbursements, collections vs expected, PAR30 trend, bucket distribution, write-offs, top branches |
| Loan officer | My pipeline, due this week, overdue clients, promises due, applications returned |
| Collection | Overdue by bucket, assigned cases, promises due today, broken promises |
| Cashier | Session status, receipts today by method, pending reversals, cash count |
| Accountant | Unposted items (should be zero), reconciliation differences, period checklist |

### 19.1 Test Levels
| Level | Scope | Tooling (proposed) | Gate |
|---|---|---|---|
| Unit | Engine functions (rates, day counts, dates, rounding, schedules), waterfall, DPD, validators | pytest, Hypothesis (property tests: Σ principal = loan amount, closing balance ≥ 0, last balance = 0) | 100 % of verified examples; ≥ 90 % line coverage of engine and ledger |
| Integration | API + PostgreSQL: posting, constraints, triggers, locking, idempotency | pytest with Testcontainers PostgreSQL | All financial commands |
| Concurrency | Parallel repayments, disbursements, end-of-day vs payments | pytest with threads/asyncio, repeated runs | Zero duplicates, zero unbalanced journals |
| Contract | OpenAPI schema vs frontend client | schemathesis | No breaking change unflagged |
| End-to-end | Critical user journeys in browser | Playwright | Lifecycle WF-01 to WF-12 |
| Security | ASVS L2 checks, authorisation matrix, IDOR, SoD | ZAP, custom permission matrix tests | No high findings open |
| Performance | Workload W1 (Section 7.1) | k6 / Locust | NFR-PERF targets |
| Reconciliation | Nightly jobs on seeded and migrated data | SQL assertion suite | Zero differences |
| Migration | Opening balances and remaining schedules from legacy data | Reconciliation scripts | Totals match legacy by loan and branch |
| UAT | Business scenarios with real (masked) products | Scripts with sign-off | Section 24 |

### 19.3 Test Cases
| ID | Title | Preconditions / data | Steps | Expected result | Requirements |
|---|---|---|---|---|---|
| TC-CALC-001 | Equal installment, 30/360 (E1) | 1,200.00 USD, 18 % p.a., 12 monthly, half-up | Generate schedule | Installments 1–11 = 110.02, installment 12 = 109.98; installment 1 interest 18.00, principal 92.02; total interest 120.20; Σ principal = 1,200.00 | FR-CALC-001, FR-CALC-002, FR-CALC-007 |
| TC-CALC-002 | Equal principal (E2) | 1,200.00 at 1.5 %/month, 6 months | Generate | Installments 218.00, 215.00, 212.00, 209.00, 206.00, 203.00; interest 63.00 | FR-CALC-002 |
| TC-CALC-003 | Flat rate and disclosure (E3) | 1,000.00 at 2 %/month flat, 6 months | Generate and compute IRR | Installments 186.67 × 5 and 186.65; interest 120.00; IRR 3.3374 %/month (≈ 40.05 % nominal annual, 48.28 % effective annual) shown in preview | FR-CALC-001, FR-CALC-012 |
| TC-CALC-004 | Interest-only with bullet principal (E4) | 5,000.00 at 12 % p.a., 6 months | Generate | Installments 1–5 = 50.00; installment 6 = 5,050.00 | FR-CALC-002 |
| TC-CALC-005 | Single bullet, actual/365 (E5) | 2,000.00 at 15 %, 90 days | Generate | Interest 73.97; payment 2,073.97 | FR-CALC-002, FR-CALC-004 |
| TC-CALC-006 | KHR rounding (E6, E6b) | KHR 4,000,000 at 24 % p.a., 12 monthly | Generate with unit rounding; then with round-up to 100 riel | Unit: 378,238 × 11 and 378,244, interest 538,862. Round-up 100: 378,300 × 11 and 377,475, interest 538,775 | FR-CALC-007, FR-ORG-003 |
| TC-CALC-007 | Actual/365 and business-day adjustment (E7) | 1,000.00 at 18 %, equal principal, disbursed 15 Jan 2027; due 28 Feb, 31 Mar, 30 Apr 2027; following-business-day rule | Generate | Days 44/31/30; interest 21.70/10.19/4.93 (36.82); payment due date of installment 1 = Mon 1 Mar 2027 while interest period still ends 28 Feb | FR-CALC-004, FR-CALC-005 |
| TC-CALC-008 | Leap year (E8) | As TC-CALC-007 but disbursed 31 Jan 2028, due 29 Feb, 31 Mar, 30 Apr 2028 | Generate with actual/365 and actual/366 | actual/365: 14.30/10.19/4.93 = 29.42; actual/366: 14.26/10.16/4.92 = 29.34 | FR-CALC-004 |
| TC-CALC-009 | Principal grace (E9) | 1,200.00 at 1.5 %/month, 2 months principal grace + 6 amortising | Generate | Months 1–2 = 18.00 interest only; months 3–8 = 210.63 except last (principal 207.52, interest 3.11); total interest 99.78 | FR-CALC-006 |
| TC-CALC-010 | Irregular first period (E10) | E1 terms; disbursed 20 Jan 2027, first due 5 Mar 2027, odd-day interest added to installment 1 | Generate | 45 days 30/360; 15 odd days; extra interest 9.00; installment 1 = 119.02 | FR-CALC-008 |
| TC-CALC-011 | Weekly frequency (E11) | 520.00 at 26 % p.a. (0.5 %/week), 10 weeks | Generate | 53.44 × 9 and 53.46; interest 14.42 | FR-CALC-003 |
| TC-CALC-012 | Full grace with capitalisation (E12) | 1,000.00 at 1 %/month, 2 months full grace capitalised, 4 amortising | Generate | Balance 1,010.00 then 1,020.10; installments 261.43 × 3 and 261.44; interest after grace 25.63; total 45.73 | FR-CALC-006 |
| TC-CLS-001 | Settlement quote (E13) | E1 loan after 3 installments; settlement 15 days into period 4; option “interest to settlement date” | Request quote | Principal 919.78 + interest 6.90 = 926.68; future scheduled interest excluded | FR-CLS-001, FR-CLS-002 |
| TC-CLS-002 | Closure blocked with obligations | Loan with principal 0.00 but penalty 0.77 unpaid | Attempt close | 409 OUTSTANDING_BALANCE; loan stays ACTIVE | FR-CLS-007 |
| TC-PEN-001 | Penalty interest (E14) | Installment 110.02 overdue 7 days; rule 0.1 %/day on overdue installment; grace 0 | Run end-of-day 7 times | Penalty 0.77; with principal-only base (92.02) the rule gives 0.64 | FR-PEN-002, FR-PEN-004 |
| TC-PEN-002 | Rule versions not retroactive | Penalty rule changed on day 4 | Run end-of-day | Days 1–3 under old version, days 4+ under new; old charges unchanged | FR-PEN-005 |
| TC-PAY-001 | Waterfall single installment (W1) | Due: penalty 3.00, fee 5.00, interest 18.00, principal 92.02 | Pay 100.00 | Allocations 3.00/5.00/18.00/74.00; principal due left 18.02; Σ allocations = 100.00 | FR-PAY-003, FR-PAY-004 |
| TC-PAY-002 | Waterfall across installments (W2) | Inst. 1 overdue 18.00 + 92.02; inst. 2 due 16.62 + 93.40 | Pay 150.00 | Inst. 1 fully paid; inst. 2 interest 16.62 and principal 23.36; inst. 2 principal remaining 70.04; outstanding principal 1,084.62 | FR-PAY-003, FR-PAY-005 |
| TC-PAY-003 | Duplicate submission (idempotency) | Same request and Idempotency-Key sent twice, then same key with different amount | Submit | Second call returns original response, one repayment and one receipt exist; third call 409 IDEMPOTENCY_CONFLICT | FR-PAY-008 |
| TC-PAY-004 | Concurrent repayments | Two cashiers post 110.02 to the same loan simultaneously (different keys) | Submit in parallel 100 times | Payments serialised; allocations consistent (second goes to next installment or unapplied); no negative balances; all journals balanced | FR-PAY-012 |
| TC-PAY-005 | Reversal keeps original and recalculates DPD | Inst. 1 due 5 Mar paid 6 Mar; reversal approved 20 Mar | Reverse | Original repayment REVERSED with link; mirror transactions and journal; DPD on 20 Mar = 15; receipt marked reversed | FR-PAY-010 |
| TC-PAY-006 | Excess payment held unapplied (W3) | Total due 110.02 | Pay 150.00 (hold policy) | 110.02 allocated; 39.98 unapplied liability; outstanding principal reduced by 92.02 only | FR-PAY-006 |
| TC-PAY-007 | Backdating control | Window 3 days | Post payment value-dated 10 days ago without approval; then with approval | First rejected 403; second accepted, accruals/penalties/DPD recalculated from value date; listed in RPT-42 | FR-PAY-009 |
| TC-DISB-001 | Fee deducted from proceeds | Loan 1,200.00; processing fee 2 % deducted | Confirm disbursement | Fee 24.00; net paid 1,176.00; principal receivable 1,200.00; journal Dr 1100 1,200.00 / Cr cash 1,176.00, Cr fee income 24.00; disclosure IRR 1.826 %/month (21.91 % annual) in preview | FR-DISB-006, FR-ACC-003 |
| TC-DISB-002 | Duplicate disbursement prevented | Disbursement confirmed | Repeat confirm with same and with new key | Same key → original response; new key → 409 INVALID_STATE; one payout, one journal | FR-DISB-007 |
| TC-DISB-003 | Over-commitment rejected | Commitment 1,200.00; tranche 1 of 800.00 disbursed | Request 500.00 | 422; Σ disbursed would exceed commitment | FR-DISB-007, FR-DISB-008 |
| TC-LOAN-001 | Balance vs scheduled amounts | E1 loan after 3 installments paid | View balances | Outstanding principal 919.78; remaining scheduled installments 990.14 shown separately and not called a balance | FR-LOAN-004, FR-LOAN-006 |
| TC-COLL-001 | DPD with partial payment | Inst. 1 (110.02) due 5 Mar paid 100.00 | Run end-of-day 15 Apr | DPD = 41; bucket 31–60 | FR-COLL-002, FR-COLL-003 |
| TC-COLL-002 | PAR30 | Portfolio outstanding 1,000,000.00; loans with DPD > 30 hold 45,000.00; one written-off loan | Run RPT-17 | PAR30 = 4.50 %; written-off loan excluded from numerator and denominator | FR-COLL-010 |
| TC-ACC-001 | Repayment journal balanced | W1 payment | Post | Dr cash 100.00; Cr 1120 8.00, Cr 1110 18.00, Cr 1100 74.00; Σ Dr = Σ Cr | FR-ACC-003, FR-ACC-005 |
| TC-ACC-002 | Missing account mapping | Product without mapping for penalty income | Post a penalty charge | Whole transaction rolled back; 422 MAPPING_MISSING; no loan transaction without journal | FR-ACC-002, FR-ACC-004 |
| TC-ACC-003 | Closed period | March closed | Post payment value-dated 31 Mar on 2 Apr | Accounting date = first open date with reference to value date; loan ledger value date 31 Mar | FR-ACC-012 |
| TC-AUTH-001 | Maker-checker | User creates application | Same user approves | 403 SOD_VIOLATION; audit entry | FR-AUTH-008, FR-CRA-011 |
| TC-AUTH-002 | Branch scope (IDOR) | Officer of branch A | GET loan of branch B by ID | 403 OUT_OF_BRANCH_SCOPE (no data returned) | FR-AUTH-005, FR-AUTH-012 |
| TC-AUTH-003 | Administrator without financial rights | SYSADMIN user | Record repayment; grant self cashier role | Repayment 403; role grant requires Owner approval | FR-AUTH-007 |
| TC-CRA-001 | Debt-service ratio | Net income 800.00; proposed installment 110.02; existing installments 150.00 | Save assessment | DSR = 260.02 ÷ 800.00 = 32.50 % computed server-side | FR-CRA-002 |

### 20.1 Architecture
| Component | Proposed choice | Notes |
|---|---|---|
| Hosting | Managed cloud region or a Cambodian data centre per data-residency decision (D-16, V-05) | Two availability zones where offered |
| Containers | Docker images; orchestration with a managed container service or Kubernetes for larger tenants | Immutable images, tagged by version |
| Database | PostgreSQL 16 managed service with point-in-time recovery | Primary + replica |
| Queue | Redis (managed) with RQ/Celery workers | Jobs idempotent |
| Storage | S3-compatible private bucket | Versioning and object lock for executed documents |
| PDF | Server-side HTML-to-PDF with embedded Khmer fonts | Template versions stored |
| Observability | Structured JSON logs, metrics (Prometheus-compatible), traces (OpenTelemetry), uptime checks | Redaction of sensitive fields |

### 20.2 Environments
| Environment | Purpose | Data |
|---|---|---|
| Development | Developers | Synthetic |
| Test / CI | Automated tests on every merge | Synthetic, golden files |
| Staging | UAT, performance and security tests; mirrors production configuration | Masked or synthetic |
| Production | Live operations | Real |
| Training (optional) | Staff training | Synthetic |

### 20.4 End-of-Day and Scheduled Jobs
| Job | Timing | Function | Restart behaviour |
|---|---|---|---|
| End-of-day | After branch close (A-09) | Accrue interest, move due amounts, compute DPD and buckets, assess penalties and fees, snapshot balances | Idempotent per business date; resumes from last completed loan batch |
| Reconciliation | After end-of-day | Section 11.8 chain; alerts on differences | Re-runnable |
| Notifications | Morning | Reminders and overdue notices within allowed hours | Deduplicated per loan and date |
| Application expiry | Daily | Expire approved-but-not-accepted applications | Idempotent |
| Report snapshots | Daily, month-end | Materialise report data | Re-runnable |
| Backups | Continuous WAL + daily full | PITR | — |

### 20.5 Backup, Recovery and Continuity
| Item | Target (proposed) |
|---|---|
| RPO | ≤ 15 minutes (point-in-time recovery) |
| RTO | ≤ 4 hours for full service |
| Backup retention | 35 days PITR; monthly copies for the configured retention period (D-17) |
| Restore test | Quarterly, including ledger reconciliation after restore |
| Documents | Versioned bucket with cross-region or off-site replica |

### 21.8 Recommended MVP
| Included | Deferred to Phase 7 |
|---|---|
| One company, multiple branches; roles, limits, SoD, MFA | Multi-company hosting for several lenders |
| Borrowers (individual and business) | Credit-bureau integration (D-14, V-07) |
| Products: reducing balance (equal installment, equal principal), flat, interest-only, bullet; monthly and weekly | Daily frequency, custom/manual schedules, variable rates |
| Applications, assessment, multi-level approval | Automated scoring models |
| Bilingual agreements (scanned wet-ink signature) | Electronic signatures (V-06) |
| Collateral register (basic) and guarantors | Pawn module (D-20, V-04), collateral enforcement workflow |
| Full disbursement, cash and bank transfer | Tranche disbursement, payment-gateway payouts |
| Repayments with configurable waterfall, receipts, reversals, refunds | Mobile/e-wallet and bank API integrations |
| Loan ledger, as-of balances, snapshots | — |
| DPD, buckets, PAR, collection activities, promises | Automated dialler or SMS campaigns |
| Late fees and penalty interest with caps configured per verified policy, waivers | — |
| Early settlement and closure; rescheduling if required | Restructuring with capitalisation, refinancing |
| Built-in GL with automatic journals, trial balance, subledger reconciliation | Impairment calculation engine, full financial statements, tax features (V-12) |
| Core portfolio, collection, financial and control reports | Regulatory report formats (V-11), advanced analytics |
| Audit trail and control exception report | — |

### 22. Risk Register
| ID | Risk | L | I | Mitigation | Owner |
|---|---|---|---|---|---|
| RK-01 | Calculation errors in schedules, interest or penalties cause financial loss or borrower disputes | M | H | Exact decimal engine; verified golden examples; property tests; finance sign-off of each product preview before activation | Development Lead, Finance |
| RK-02 | Interest, fee or penalty configuration exceeds legal limits or is not disclosed as required | M | H | No hard-coded limits; configuration validated against limits confirmed in V-01, V-02, V-03; product approval workflow | Owner, Compliance |
| RK-03 | Duplicate or lost payments from retries, double clicks or concurrency | M | H | Idempotency keys, unique references, row locks, concurrency tests (TC-PAY-003, TC-PAY-004) | Development Lead |
| RK-04 | Loan ledger and general ledger diverge | M | H | Atomic posting; reconciliation chain; period close blocked on differences | Accountant |
| RK-05 | Insider fraud (fictitious loans, unrecorded cash, unauthorised reversals) | M | H | SoD, maker-checker, cashier sessions, RPT-42, audit, branch rotation | Owner, Auditor |
| RK-06 | Unauthorised access to borrower personal data | M | H | Encryption, masking, branch scope, export controls, MFA, logging | System Administrator |
| RK-07 | Accounting treatment not aligned with required framework | M | M | Recognition configurable; accountant review (V-10); external accounting option | Accountant |
| RK-08 | Classification and provisioning requirements for licensed lenders unclear | M | H | Policy-based classification only after verification (V-09); reports labelled management reports | Compliance |
| RK-09 | Collection practices breach law or harm borrowers | L | H | Contact hour and frequency rules, conduct guidance, activity log review, complaint handling (V-08) | Head of Collections |
| RK-10 | Data migration errors in opening balances | M | H | Reconciliation by loan, pilot parallel run, sign-off | Project Manager |
| RK-11 | Scope creep from optional modules delays MVP | H | M | MVP definition (Section 21.8), change control | Product Owner |
| RK-12 | Business decisions (D items) not made on time | M | M | Decision log with dates; defaults documented | Owner |
| RK-13 | End-of-day failure blocks next day | L | H | Idempotent restartable jobs, monitoring, runbook | Operations |
| RK-14 | Khmer rendering problems in PDFs and receipts | M | M | Embedded Unicode fonts, early prototype, print tests on branch printers | Development Lead |
| RK-15 | Electronic acceptance relied on without legal validity | M | H | Default to wet-ink signatures until V-06 resolved | Compliance |
| RK-16 | Third-party provider outage (SMS, bank, storage) | M | M | Retries, queues, fallbacks, manual procedures (DP-04) | Operations |
| RK-17 | Performance degradation as ledger grows | M | M | Partitioning, snapshots, read replica, load tests (Workload W1) | Development Lead |
| RK-18 | Staff resistance or insufficient training leads to workarounds | M | M | Bilingual training, pilot branch, champions, simple screens | Project Manager |

### 24.1 Overall Acceptance Criteria (Release 1 / MVP)
| ID | Criterion | Evidence | Reviewer |
|---|---|---|---|
| AC-01 | All Must Have requirements in MVP scope (Section 21.8) implemented; Should/Could items either implemented or formally deferred | RTM (Section 23) with test results | Product Owner |
| AC-02 | All test cases in Section 19.3 pass with exactly the stated expected values | CI report, golden files | QA Lead, Finance |
| AC-03 | Schedules for every active product version reproduced independently by the finance reviewer for at least three sample loans each | Signed comparison sheets | Finance |
| AC-04 | Σ scheduled principal equals contractual principal and final balance is zero for all generated schedules in property tests | Test report | QA Lead |
| AC-05 | No floating-point type used for money or rates in backend or database (code review and static check) | Review checklist, lint rule | Development Lead |
| AC-06 | Duplicate and concurrency tests produce zero duplicate payments or disbursements and zero unbalanced journals | TC-PAY-003, TC-PAY-004, TC-DISB-002 reports | QA Lead |
| AC-07 | Loan ledger reconciles to the general ledger and to balance caches with zero differences on 40,000 synthetic loans after 90 simulated days | Reconciliation report | Accountant |
| AC-08 | Posted transactions and journals cannot be updated or deleted through the application or the application database role | Security test evidence | Auditor |
| AC-09 | Maker-checker, approval limits, branch scope and SoD verified by the permission matrix test suite | Test report | Auditor |
| AC-10 | Administrators have no financial permissions by default; granting them requires Owner approval and is audited | TC-AUTH-003 | Auditor |
| AC-11 | Every financial transaction and approval appears in the audit log with user, time, before/after values and reason | Sample audit review | Auditor |
| AC-12 | Product changes do not alter existing loans; schedule changes after repayments only via approved new versions | Test evidence | Head of Credit |
| AC-13 | Reversals keep the original records, create mirror entries and recalculate DPD correctly | TC-PAY-005 | Accountant |
| AC-14 | DPD, buckets and PAR match manual calculation on a sample of at least 50 loans across scenarios in Section 11.6 | Comparison sheet | Head of Collections |
| AC-15 | Agreements, receipts and statements render correctly in Khmer and English and print on branch printers | Printed samples | Branch Manager |
| AC-16 | Performance targets NFR-PERF met under Workload W1 | Load-test report | Development Lead |
| AC-17 | No open high or critical security findings; MFA enforced for privileged roles | Security assessment | System Administrator |
| AC-18 | Backup restore test completed within RTO with successful ledger reconciliation | Restore report | Operations |
| AC-19 | Migration of pilot branch reconciled to legacy balances and accounting records | Signed reconciliation | Finance |
| AC-20 | Legal, regulatory and accounting items required for MVP products (Section 21.8) answered by qualified advisers and reflected in configuration; reports labelled as management reports | V-item log with adviser responses | Owner, Compliance |

### 24.2.1 Authentication, Users and Access Control (AUTH)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AUTH-01 | Branch restriction | a Loan Officer assigned to Branch A | the officer requests a Branch B loan by ID | the API returns 404 and logs the attempt | FR-AUTH-005, FR-AUTH-012 |
| AT-AUTH-02 | No self-approval | an application created by user U who also holds approver role | U approves it | the request is rejected with SOD_VIOLATION | FR-AUTH-008 |
| AT-AUTH-03 | Administrator without financial rights | a System Administrator | the administrator records a repayment via the API | the API returns 403 | FR-AUTH-007 |

### 24.2.2 Company, Branch and System Configuration (ORG)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-ORG-01 | Holiday not hard-coded | no holiday calendar entries for 2028 | a schedule with dates in 2028 is generated | a warning HOLIDAY_CALENDAR_MISSING is shown and the schedule cannot be approved until confirmed | FR-ORG-005 |

### 24.2.3 Dashboards (DSH)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-DSH-01 | PAR equals report | a reporting date of 31 May 2027 | PAR30 is shown on the dashboard | it equals RPT-17 PAR30 for the same date and scope | FR-DSH-001, FR-DSH-005 |

### 24.2.4 Borrower Management (BOR)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-BOR-01 | Duplicate not merged | borrower C-00045 with phone 012 345 678 | a new borrower with the same phone is registered | a duplicate warning lists C-00045; creation requires Branch Manager confirmation; C-00045 is unchanged | FR-BOR-008 |
| AT-BOR-02 | ID restricted | a Cashier without sensitive-data permission | the cashier searches a borrower and opens the profile | the identification number is masked and documents are not listed | FR-BOR-004, FR-BOR-013 |

### 24.2.5 Loan Product Configuration (PRD)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PRD-01 | Product change does not affect loans | loan L-0001 approved under product PL v1 at 18 % | PL v2 at 20 % is activated | L-0001 terms and schedule remain at 18 % | FR-PRD-009, FR-PRD-010 |
| AT-PRD-02 | Invalid combination | a draft product with flat interest and equal-principal amortisation | the version is validated | validation fails with UNSUPPORTED_METHOD_COMBINATION | FR-PRD-004 |

### 24.2.6 Loan Application (APP)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-APP-01 | Amount outside limits | product limits 100–5,000 USD | an application for 6,000 USD is submitted | submission is rejected with AMOUNT_OUT_OF_RANGE | FR-APP-001, FR-APP-008 |
| AT-APP-02 | Missing documents block | a required income document missing | the reviewer moves the application to Pending Credit Assessment | the transition is rejected with MISSING_REQUIRED_DOCUMENTS | FR-APP-004, FR-APP-008 |
| AT-APP-03 | Submitted terms preserved | an application submitted at 1,200 USD for 12 months | the officer changes the draft copy after a rejection and resubmits 1,000 USD | version 1 (1,200/12) and version 2 (1,000) both remain visible | FR-APP-007, FR-APP-010 |

### 24.2.7 Credit Assessment and Approval (CRA)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-CRA-01 | Escalation above limit | an approver with limit 2,000 USD | the approver approves a 3,000 USD application | the decision is recorded as a level-1 approval and the application escalates to the next level; status remains Pending Approval | FR-CRA-007, FR-CRA-008 |
| AT-CRA-02 | Analyst cannot approve | an application assessed by analyst A who also holds approver role | A approves | the request is rejected with SOD_VIOLATION | FR-CRA-011 |
| AT-CRA-03 | DSR calculation | monthly income 800, existing installments 150, proposed installment 110.02 | the assessment is calculated | DSR = 260.02 ÷ 800 = 32.50 % | FR-CRA-002 |

### 24.2.8 Loan Agreements and Document Generation (AGR)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AGR-01 | Executed agreement immutable | an executed agreement with hash H | a user uploads a different file as the executed agreement | the request is rejected; the original with hash H remains | FR-AGR-004 |
| AT-AGR-02 | Data equals approved terms | approved principal 1,200 USD, 18 %, 12 months | the agreement is generated | the agreement shows 1,200.00, 18 % reducing balance, 12 installments of 110.02 with last 109.98 | FR-AGR-003 |

### 24.2.9 Collateral and Guarantor Management (CLT)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-CLT-01 | Release blocked | a motorcycle pledged to loan L-0101 with 300.00 outstanding | the collateral officer releases it | the release is rejected with OBLIGATIONS_OUTSTANDING unless an exception approval exists | FR-CLT-006 |
| AT-CLT-02 | Double pledge prevented | land title ref T-555 pledged to an open loan | a new application links T-555 | the link is rejected unless cross-collateralisation is approved | FR-CLT-007 |

### 24.2.10 Loan Disbursement (DISB)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-DISB-01 | Over-limit rejected | contractual principal 1,200.00 with 1,200.00 disbursed | a further disbursement of 100.00 is requested | the request is rejected with EXCEEDS_COMMITMENT | FR-DISB-007 |
| AT-DISB-02 | Duplicate prevented | a confirmed disbursement with key K1 | the confirm request with K1 is resent | the original result is returned and only one disbursement exists | FR-DISB-007 |
| AT-DISB-03 | Failed transfer | a bank transfer disbursement in Pending | the bank reports failure | the disbursement is Failed; loan outstanding principal is 0.00; loan remains Pending Disbursement | FR-DISB-009 |
| AT-DISB-04 | Fees deducted | principal 1,200.00 and processing fee 2 % | disbursement is confirmed | net paid 1,176.00; fee 24.00 recorded; outstanding principal 1,200.00 | FR-DISB-005, FR-DISB-006 |

### 24.2.11 Repayment Schedule and Interest Engine (CALC)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-CALC-01 | Annuity schedule | principal 1,200.00, 18 % annual, 12 monthly, reducing balance, 30/360, equal installments | the schedule is generated | installments 1–11 are 110.02, installment 12 is 109.98, total interest 120.20, Σ principal 1,200.00 | FR-CALC-001, FR-CALC-007 |
| AT-CALC-02 | Equal principal | principal 1,200.00, 1.5 % monthly, 6 installments | the schedule is generated | installments 218.00, 215.00, 212.00, 209.00, 206.00, 203.00; total interest 63.00 | FR-CALC-002 |
| AT-CALC-03 | Leap-year actual/365 | principal 1,000.00, 18 %, disbursed 31 Jan 2028, 3 equal-principal month-end installments | the schedule is generated | first period 29 days, interest 14.30; total interest 29.42 | FR-CALC-004, FR-CALC-005 |
| AT-CALC-04 | No silent regeneration | a loan with one repayment recorded | a user calls schedule regenerate | the request is rejected with SCHEDULE_LOCKED | FR-CALC-010 |

### 24.2.12 Repayment Collection (PAY)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PAY-01 | Waterfall allocation | due: penalty 3.00, fee 5.00, interest 18.00, principal 92.02 and waterfall penalties → fees → interest → principal | a payment of 100.00 is recorded | allocations: penalty 3.00, fee 5.00, interest 18.00, principal 74.00; principal still due 18.02 | FR-PAY-003, FR-PAY-004 |
| AT-PAY-02 | Excess as unapplied | total due 110.02 and advance-payment rule “hold unapplied” | a payment of 150.00 is recorded | 110.02 allocated; unapplied balance 39.98; outstanding principal reduced only by the principal portion | FR-PAY-005, FR-PAY-006 |
| AT-PAY-03 | Concurrent repayments | two cashiers record payments on the same loan simultaneously | both requests are processed | allocations are sequential; total allocated never exceeds amounts due; excess becomes unapplied | FR-PAY-012 |
| AT-PAY-04 | Reversal preserves original | a payment of 110.02 allocated to installment 1 | an approved reversal is executed | the payment is Reversed with reversal record; installment 1 is unpaid again; DPD recalculated from its due date | FR-PAY-010 |

### 24.2.13 Loan Account and Outstanding Balances (LOAN)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-LOAN-01 | Balance reconstruction | loan E1 disbursed 1,200.00 with installments 1–3 paid | balance as of the 3rd due date is requested | outstanding principal 919.78 equals 1,200.00 − (92.02 + 93.40 + 94.80) | FR-LOAN-004, FR-LOAN-006 |
| AT-LOAN-02 | Future installments not principal | loan E1 after 3 installments | outstanding principal is displayed | it shows 919.78, not the sum of remaining installments (990.14) | FR-LOAN-004 |
| AT-LOAN-03 | Ledger reconciles | a test day with 200 transactions | nightly reconciliation runs | loan subledger principal equals GL loan principal control account | FR-LOAN-010 |

### 24.2.14 Delinquency and Collection Management (COLL)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-COLL-01 | DPD with partial payment | installment 1 (110.02) due 5 Mar partly paid 100.00, installment 2 due 5 Apr unpaid, tolerance 0.00 | DPD is computed on 15 Apr | DPD is 41 (from 5 Mar) | FR-COLL-002 |
| AT-COLL-02 | Reversal reopens DPD | installment 1 due 5 Mar paid 6 Mar; payment reversed on 20 Mar | DPD is computed on 20 Mar | DPD is 15 | FR-COLL-002 |
| AT-COLL-03 | PAR | outstanding principal of active loans 1,000,000; loans with DPD > 30 total 45,000 | PAR30 is calculated | PAR30 = 4.50 % | FR-COLL-010 |

### 24.2.15 Loan Rescheduling and Restructuring (RST)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-RST-01 | History preserved | loan with schedule v1 (12 months) restructured to 18 months | the restructuring executes | schedule v1 remains readable; v2 is active from the effective date; terms versions 1 and 2 exist | FR-RST-006 |
| AT-RST-02 | Overdue loan restructuring | a loan 45 DPD with overdue interest 30.00 | restructuring with “spread overdue interest” is approved | overdue interest is spread over the new installments, not capitalised; DPD becomes 0 per revised schedule and delinquency history remains | FR-RST-007, FR-RST-010 |

### 24.2.16 Early Repayment and Loan Closure (CLS)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-CLS-01 | Settlement quote | loan E1 after 3 installments (outstanding principal 919.78) with “accrued interest to date, 30/360” and no fee | a quote is calculated 15 days after the 3rd due date | accrued interest 6.90; settlement amount 926.68 | FR-CLS-001, FR-CLS-002 |
| AT-CLS-02 | Closure blocked | a loan with penalty 0.77 outstanding and principal 0 | closure is requested | closure is rejected with OUTSTANDING_OBLIGATIONS | FR-CLS-007 |

### 24.2.17 Late Fees, Penalties and Waivers (PEN)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PEN-01 | Penalty with grace | installment 110.02 overdue, penalty 0.1 % per day on overdue installment amount after 3 grace days (illustrative) | payment is made 10 days after due date | penalty = 110.02 × 0.001 × 7 = 0.77 | FR-PEN-002, FR-PEN-004 |
| AT-PEN-02 | Waiver approval | a penalty of 12.00 and a Loan Officer with waiver limit 0 | the officer requests a waiver | the waiver is pending until a Branch Manager approves | FR-PEN-007 |
| AT-PEN-03 | Reversal recalculation | a payment on day 2 prevented a penalty; the payment is reversed on day 10 | end-of-day runs | penalty is calculated for days 4–10 (7 days) per rule | FR-PEN-008 |

### 24.2.18 Accounting and General Ledger (ACC)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-ACC-01 | Posting failure rollback | the account mapping for penalty income missing | a payment allocating to penalty is recorded | the request fails with ACCOUNT_MAPPING_MISSING and no payment, allocation, receipt or journal is saved | FR-ACC-003, FR-ACC-004 |
| AT-ACC-02 | Unbalanced journal | a manual journal with debit 100.00 and credit 99.99 | posting is attempted | it is rejected with UNBALANCED_JOURNAL | FR-ACC-005 |
| AT-ACC-03 | Subledger reconciliation | end of day with disbursements and repayments | reconciliation runs | Σ outstanding principal of loans equals GL loan principal account; difference 0.00 | FR-ACC-013 |

### 24.2.19 Reports and Analytics (RPT)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-RPT-01 | Outstanding principal reconciles | a reporting date of 31 May | RPT-05 outstanding principal is run | its total equals the GL loan principal control balance for 31 May | FR-RPT-001, FR-RPT-005 |

### 24.2.20 Notifications and Reminders (NTF)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-NTF-01 | Failed delivery | the SMS provider returns errors | a reminder is sent | it is retried 3 times, marked Failed with reason and an in-app alert is raised | FR-NTF-006 |

### 24.2.21 Documents and Files (FIL)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-FIL-01 | No public access | an ID document | its storage URL is requested without a signed token | access is denied | FR-FIL-003 |

### 24.2.22 Audit and Internal Control (AUD)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AUD-01 | Audit immutability | the application database role | UPDATE on audit_logs is attempted | the statement is denied | FR-AUD-003 |
| AT-AUD-02 | Approval audited | an approval decision | the audit trail is searched | it shows decision maker, outcome, reason, conditions and versions | FR-AUD-001, FR-AUD-002 |

### 24.2.23 Pawn-Backed Loan Extension (PWN)
| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PWN-01 | Redemption requires payment | a pawn ticket with 5.00 outstanding | release of the item is attempted | release is rejected until full payment | FR-PWN-004 |

### 25.1 Business Decisions Requiring Confirmation
| ID | Decision | Recommended default | Alternatives | Consequence of choice |
|---|---|---|---|---|
| D-01 | Business model and enabled modules | Credit-company / private lender configuration; collateral and guarantors on; pawn off | MFI configuration; cooperative; employee loans; pawnshop | Determines products, reports, regulatory items and MVP size |
| D-02 | Default interest method and day count | Reducing balance equal installment, monthly, 30/360 | Actual/365 daily accrual; flat rate products | Affects schedules, disclosure and accrual; engine supports all |
| D-03 | Rounding rule | Half-up to currency minor unit; final installment absorbs difference; KHR to 1 riel | Round up to 100 riel; adjust first installment | Installment amounts and receipts |
| D-04 | Allocation waterfall | Penalties → fees → interest → principal, oldest first | Interest → principal → fees → penalties; per-installment | Borrower outcomes and legal compliance (V-02) |
| D-05 | Advance payment handling | Hold as unapplied until due date | Apply to next installment; prepay principal | Interest charged and DPD |
| D-06 | Early settlement policy | Interest accrued to settlement date, no future interest; optional fee | Full contractual interest; rebate formula | Borrower cost and disclosure (V-01, V-03) |
| D-07 | Penalty policy | Penalty interest on overdue installment amount per day after grace 3 days, with cap configured | Fixed late fee; percentage of installment; none | Income and legal limits (V-02) |
| D-08 | Business-day rule | Following business day for payment due date without changing interest period | Modified following; no adjustment | DPD and penalties |
| D-09 | DPD tolerance | 0.00 (any unpaid amount counts) | Small tolerance amount | PAR and collections workload |
| D-10 | Accounting basis and accrual suspension | Accrual basis; suspend accrual above 90 DPD (to confirm) | Cash basis; different threshold | Income recognition (V-10) |
| D-11 | Write-off policy | Approval by Owner; considered after 180 DPD (to confirm) | Other thresholds | Portfolio and provisioning (V-09) |
| D-12 | Built-in ledger or export | Built-in GL as book of record | Export to existing accounting software | Accounting module scope |
| D-13 | Reduced SoD for very small lenders | Not allowed for disbursement and reversal; allowed for other steps with Owner review | Full SoD everywhere | Control strength vs staffing |
| D-14 | Credit bureau use | Manual upload of reports in MVP | API integration after authorisation (V-07) | Assessment quality |
| D-15 | Messaging channels | In-app and email in MVP | SMS, Telegram after provider selection (DP-04) | Reminder effectiveness and cost |
| D-16 | Hosting and data location | Managed cloud with region chosen after V-05 | Cambodian data centre; on-premises | Cost, residency, availability |
| D-17 | Retention periods | To be set after legal advice | — | Storage and deletion processes |
| D-18 | Partial prepayment effect | Reduce remaining term, installment unchanged | Reduce installment, term unchanged; borrower choice | New schedule versions and disclosure |
| D-19 | Schedule anchoring | Schedule generated from actual disbursement date | From approved planned date | Interest of first period |
| D-20 | Pawn module in MVP | Not in MVP | Include for pawnshop deployments | Requires V-04 |

### 25.2 Legal, Regulatory and Accounting Items to Verify
| ID | Item to verify | Why it matters | Affected areas |
|---|---|---|---|
| V-01 | Any maximum interest rates, rules on interest capitalisation and compounding, and early-settlement interest rules applicable to the lender type | Product limits and settlement | PRD, CALC, CLS, RST |
| V-02 | Limits on fees and penalties, and any required order of allocation of payments | Penalty rules and waterfall | PEN, PAY |
| V-03 | Required disclosures (effective rate, total cost, schedules, language) and agreement content | Agreements and previews | AGR, CALC |
| V-04 | Collateral registration, enforcement, repossession and pawn law (including treatment of unredeemed items) | Collateral and pawn processes | CLT, PWN |
| V-05 | Personal data protection, consent, data location and breach notification | Security, hosting, retention | BOR, FIL, NTF, AUD |
| V-06 | Validity of electronic signatures and electronic records for loan, guarantee and collateral documents | Signing process | AGR |
| V-07 | Credit bureau membership, consent and data submission obligations | Credit history and reporting | CRA, RPT |
| V-08 | Debt collection conduct rules (contact hours, third-party disclosure, agents) | Collection safeguards | COLL, NTF |
| V-09 | Loan classification, provisioning, restructuring and write-off requirements for the lender’s licence type | Classification reports and accounting | COLL, RST, ACC, RPT |
| V-10 | Applicable accounting framework and recognition of interest, fees and impairment | Accounting configuration | ACC |
| V-11 | Regulatory reporting obligations and formats | Report catalogue | RPT |
| V-12 | Tax treatment (e.g., on interest income, fees, documents) and invoicing requirements | Tax accounts and documents | ACC, AGR |
| V-13 | AML/CFT and KYC obligations (identification, record keeping, screening, reporting) | Borrower onboarding | BOR, AUD |

### 25.3 Dependencies
| ID | Dependency | Needed for | Status |
|---|---|---|---|
| DP-01 | Business owner availability for decisions D-01 to D-20 | Phase 1 | Open |
| DP-02 | Legal and accounting advisers engaged for V items | Product activation, go-live | Open |
| DP-03 | Bank statement CSV formats from the lender’s banks | Bank reconciliation | Open |
| DP-04 | Messaging provider selection and terms (SMS/Telegram/email) | Notifications beyond in-app | Open |
| DP-05 | Legacy data extracts and documentation | Migration | Open |
| DP-06 | Approved agreement, receipt and letter templates in Khmer and English | AGR | Open |
| DP-07 | Hosting account and domain | Environments | Open |
| DP-08 | Branch hardware (receipt printers, scanners) specifications | Receipts and documents | Open |

### Appendix A. Functional Requirements Catalogue
| ID | Module | Requirement | Priority | Src | Acceptance |
|---|---|---|---|---|---|
| FR-AUTH-001 | AUTH | Sign in and sign out | Must | C | AT-AUTH-101 |
| FR-AUTH-002 | AUTH | Password storage and reset | Must | C | AT-AUTH-102 |
| FR-AUTH-003 | AUTH | Account activation and deactivation | Must | C | AT-AUTH-103 |
| FR-AUTH-004 | AUTH | Roles and permissions | Must | C | AT-AUTH-104 |
| FR-AUTH-005 | AUTH | Branch-level restrictions | Must | C | AT-AUTH-01 |
| FR-AUTH-006 | AUTH | Approval limits and delegation | Must | C | AT-AUTH-105 |
| FR-AUTH-007 | AUTH | Separation of administration and finance | Must | C | AT-AUTH-03 |
| FR-AUTH-008 | AUTH | Maker-checker enforcement | Must | C | AT-AUTH-02 |
| FR-AUTH-009 | AUTH | Session management | Must | C | AT-AUTH-106 |
| FR-AUTH-010 | AUTH | Login history and failed-login monitoring | Must | C | AT-AUTH-107 |
| FR-AUTH-011 | AUTH | Optional MFA | Should | P | AT-AUTH-108 |
| FR-AUTH-012 | AUTH | Server-side authorisation | Must | C | AT-AUTH-01 |
| FR-ORG-001 | ORG | Company profile | Must | C | AT-ORG-101 |
| FR-ORG-002 | ORG | Branches | Must | C | AT-ORG-102 |
| FR-ORG-003 | ORG | Currencies and precision | Must | C | AT-ORG-103 |
| FR-ORG-004 | ORG | Exchange rates | Must | C | AT-ORG-104 |
| FR-ORG-005 | ORG | Business-day calendars | Must | C | AT-ORG-01 |
| FR-ORG-006 | ORG | Document numbering | Must | C | AT-ORG-105 |
| FR-ORG-007 | ORG | Cambodian addresses | Must | C | AT-ORG-106 |
| FR-ORG-008 | ORG | Localisation | Must | C | AT-ORG-107 |
| FR-ORG-009 | ORG | Feature modules | Should | P | AT-ORG-108 |
| FR-DSH-001 | DSH | Management dashboard | Should | C | AT-DSH-01 |
| FR-DSH-002 | DSH | Loan officer dashboard | Should | C | AT-DSH-101 |
| FR-DSH-003 | DSH | Collection dashboard | Should | C | AT-DSH-102 |
| FR-DSH-004 | DSH | Cashier dashboard | Should | C | AT-DSH-103 |
| FR-DSH-005 | DSH | Defined metrics | Must | C | AT-DSH-01 |
| FR-DSH-006 | DSH | No misleading measures | Must | C | AT-DSH-104 |
| FR-BOR-001 | BOR | Individual borrower registration | Must | C | AT-BOR-101 |
| FR-BOR-002 | BOR | Business borrower registration | Must | C | AT-BOR-102 |
| FR-BOR-003 | BOR | Customer code generation | Must | C | AT-BOR-103 |
| FR-BOR-004 | BOR | Identification information | Must | C | AT-BOR-02 |
| FR-BOR-005 | BOR | Employment, income and liabilities | Must | C | AT-BOR-104 |
| FR-BOR-006 | BOR | Emergency contacts and representatives | Should | C | AT-BOR-105 |
| FR-BOR-007 | BOR | Borrower documents and photographs | Must | C | AT-BOR-106 |
| FR-BOR-008 | BOR | Duplicate detection | Must | C | AT-BOR-01 |
| FR-BOR-009 | BOR | Borrower search | Must | C | AT-BOR-107 |
| FR-BOR-010 | BOR | Borrower status | Must | C | AT-BOR-108 |
| FR-BOR-011 | BOR | History views | Must | C | AT-BOR-109 |
| FR-BOR-012 | BOR | Notes, complaints and disputes | Should | C | AT-BOR-110 |
| FR-BOR-013 | BOR | Sensitive data controls | Must | C | AT-BOR-02 |
| FR-PRD-001 | PRD | Product definition | Must | C | AT-PRD-101 |
| FR-PRD-002 | PRD | Limits and currencies | Must | C | AT-PRD-102 |
| FR-PRD-003 | PRD | Interest settings | Must | C | AT-PRD-103 |
| FR-PRD-004 | PRD | Repayment settings | Must | C | AT-PRD-02 |
| FR-PRD-005 | PRD | Fees and late charges | Must | C | AT-PRD-104 |
| FR-PRD-006 | PRD | Collateral, guarantor and eligibility | Must | C | AT-PRD-105 |
| FR-PRD-007 | PRD | Approval authority and documents | Must | C | AT-PRD-106 |
| FR-PRD-008 | PRD | Early repayment, rescheduling and delinquency rules | Must | C | AT-PRD-107 |
| FR-PRD-009 | PRD | Versioning and approval | Must | C | AT-PRD-01 |
| FR-PRD-010 | PRD | No change to existing loans | Must | C | AT-PRD-01 |
| FR-PRD-011 | PRD | Test schedule preview | Should | P | AT-PRD-108 |
| FR-APP-001 | APP | Create application | Must | C | AT-APP-01 |
| FR-APP-002 | APP | Income, expense and debt capture | Must | C | AT-APP-101 |
| FR-APP-003 | APP | Collateral and guarantor information | Must | C | AT-APP-102 |
| FR-APP-004 | APP | Supporting documents and missing-document tracking | Must | C | AT-APP-02 |
| FR-APP-005 | APP | Preliminary affordability | Should | C | AT-APP-103 |
| FR-APP-006 | APP | Application reference | Must | C | AT-APP-104 |
| FR-APP-007 | APP | Submission snapshot | Must | C | AT-APP-03 |
| FR-APP-008 | APP | Status workflow | Must | C | AT-APP-01, AT-APP-02 |
| FR-APP-009 | APP | Comments | Should | C | AT-APP-105 |
| FR-APP-010 | APP | Withdrawal, rejection and resubmission | Must | C | AT-APP-03 |
| FR-APP-011 | APP | Expiry | Should | C | AT-APP-106 |
| FR-APP-012 | APP | Application history | Must | C | AT-APP-107 |
| FR-CRA-001 | CRA | Income and expense assessment | Must | C | AT-CRA-101 |
| FR-CRA-002 | CRA | Existing debt and debt-service calculation | Must | C | AT-CRA-03 |
| FR-CRA-003 | CRA | Credit history | Should | C | AT-CRA-102 |
| FR-CRA-004 | CRA | Configurable assessment rules and checklist | Must | C | AT-CRA-103 |
| FR-CRA-005 | CRA | Risk classification | Should | C | AT-CRA-104 |
| FR-CRA-006 | CRA | Analyst recommendation | Must | C | AT-CRA-105 |
| FR-CRA-007 | CRA | Approval decisions within limits | Must | C | AT-CRA-01 |
| FR-CRA-008 | CRA | Multi-level approval | Must | C | AT-CRA-01 |
| FR-CRA-009 | CRA | Conditions | Must | C | AT-CRA-106 |
| FR-CRA-010 | CRA | Exception approval | Must | C | AT-CRA-107 |
| FR-CRA-011 | CRA | Maker-checker | Must | C | AT-CRA-02 |
| FR-CRA-012 | CRA | Decision record | Must | C | AT-CRA-108 |
| FR-AGR-001 | AGR | Document types | Must | C | AT-AGR-101 |
| FR-AGR-002 | AGR | Bilingual templates | Must | C | AT-AGR-102 |
| FR-AGR-003 | AGR | Required content | Must | C | AT-AGR-02 |
| FR-AGR-004 | AGR | Executed version preservation | Must | C | AT-AGR-01 |
| FR-AGR-005 | AGR | Signing and acknowledgement | Must | C | AT-AGR-103 |
| FR-AGR-006 | AGR | Accept terms action | Must | C | AT-AGR-104 |
| FR-AGR-007 | AGR | Document regeneration | Should | C | AT-AGR-105 |
| FR-CLT-001 | CLT | Collateral registration | Must | C | AT-CLT-101 |
| FR-CLT-002 | CLT | Ownership verification | Must | C | AT-CLT-102 |
| FR-CLT-003 | CLT | Valuation and revaluation | Must | C | AT-CLT-103 |
| FR-CLT-004 | CLT | Loan linkage and coverage | Must | C | AT-CLT-104 |
| FR-CLT-005 | CLT | Custody and movements | Must | C | AT-CLT-105 |
| FR-CLT-006 | CLT | Release control | Must | C | AT-CLT-01 |
| FR-CLT-007 | CLT | Substitution and reuse | Should | C | AT-CLT-02 |
| FR-CLT-008 | CLT | Collateral history | Must | C | AT-CLT-106 |
| FR-CLT-009 | CLT | Guarantors | Must | C | AT-CLT-107 |
| FR-CLT-010 | CLT | Guarantee release | Should | C | AT-CLT-108 |
| FR-DISB-001 | DISB | Disbursement request | Must | C | AT-DISB-101 |
| FR-DISB-002 | DISB | Pre-disbursement checks | Must | C | AT-DISB-102 |
| FR-DISB-003 | DISB | Disbursement authorisation | Must | C | AT-DISB-103 |
| FR-DISB-004 | DISB | Cash and bank transfer methods | Must | C | AT-DISB-104 |
| FR-DISB-005 | DISB | Atomic confirmation | Must | C | AT-DISB-04 |
| FR-DISB-006 | DISB | Fees deducted from proceeds | Must | C | AT-DISB-04 |
| FR-DISB-007 | DISB | Duplicate and over-limit prevention | Must | C | AT-DISB-01, AT-DISB-02 |
| FR-DISB-008 | DISB | Partial disbursement | Could | C | AT-DISB-105 |
| FR-DISB-009 | DISB | Failure handling | Must | C | AT-DISB-03 |
| FR-DISB-010 | DISB | Controlled reversal | Must | C | AT-DISB-106 |
| FR-DISB-011 | DISB | Schedule anchoring | Must | C | AT-DISB-107 |
| FR-CALC-001 | CALC | Supported methods | Must | C | AT-CALC-01 |
| FR-CALC-002 | CALC | Amortisation types | Must | C | AT-CALC-02 |
| FR-CALC-003 | CALC | Frequencies | Must | C | AT-CALC-101 |
| FR-CALC-004 | CALC | Day-count conventions | Must | C | AT-CALC-03 |
| FR-CALC-005 | CALC | Date generation | Must | C | AT-CALC-03 |
| FR-CALC-006 | CALC | Grace periods | Must | C | AT-CALC-102 |
| FR-CALC-007 | CALC | Decimal arithmetic and rounding | Must | C | AT-CALC-01 |
| FR-CALC-008 | CALC | Irregular first period | Must | C | AT-CALC-103 |
| FR-CALC-009 | CALC | Schedule versioning | Must | C | AT-CALC-104 |
| FR-CALC-010 | CALC | No silent regeneration | Must | C | AT-CALC-04 |
| FR-CALC-011 | CALC | Separation from posting | Must | C | AT-CALC-105 |
| FR-CALC-012 | CALC | Schedule preview API | Must | C | AT-CALC-106 |
| FR-CALC-013 | CALC | Variable rate changes | Could | C | AT-CALC-107 |
| FR-CALC-014 | CALC | Validation suite | Must | P | AT-CALC-108 |
| FR-PAY-001 | PAY | Record repayment | Must | C | AT-PAY-101 |
| FR-PAY-002 | PAY | Outstanding display | Must | C | AT-PAY-102 |
| FR-PAY-003 | PAY | Configurable waterfall | Must | C | AT-PAY-01 |
| FR-PAY-004 | PAY | Component allocations | Must | C | AT-PAY-01 |
| FR-PAY-005 | PAY | Partial and advance payments | Must | C | AT-PAY-02 |
| FR-PAY-006 | PAY | Unapplied and excess payments | Must | C | AT-PAY-02 |
| FR-PAY-007 | PAY | Receipts | Must | C | AT-PAY-103 |
| FR-PAY-008 | PAY | Duplicate prevention | Must | C | AT-PAY-104 |
| FR-PAY-009 | PAY | Backdated payments | Must | C | AT-PAY-105 |
| FR-PAY-010 | PAY | Payment reversal | Must | C | AT-PAY-04 |
| FR-PAY-011 | PAY | Refunds | Should | C | AT-PAY-106 |
| FR-PAY-012 | PAY | Concurrency control | Must | P | AT-PAY-03 |
| FR-PAY-013 | PAY | Daily collection reconciliation | Must | C | AT-PAY-107 |
| FR-LOAN-001 | LOAN | Loan account creation | Must | C | AT-LOAN-101 |
| FR-LOAN-002 | LOAN | Loan account number | Must | C | AT-LOAN-102 |
| FR-LOAN-003 | LOAN | Transaction ledger | Must | C | AT-LOAN-103 |
| FR-LOAN-004 | LOAN | Separate balance components | Must | C | AT-LOAN-01, AT-LOAN-02 |
| FR-LOAN-005 | LOAN | Interest states | Must | C | AT-LOAN-104 |
| FR-LOAN-006 | LOAN | As-of-date balances | Must | C | AT-LOAN-01 |
| FR-LOAN-007 | LOAN | Daily snapshots | Must | C | AT-LOAN-105 |
| FR-LOAN-008 | LOAN | Loan status management | Must | C | AT-LOAN-106 |
| FR-LOAN-009 | LOAN | Closed loan protection | Must | C | AT-LOAN-107 |
| FR-LOAN-010 | LOAN | Reconciliation | Must | C | AT-LOAN-03 |
| FR-LOAN-011 | LOAN | Loan statement | Must | C | AT-LOAN-108 |
| FR-COLL-001 | COLL | Missed installment detection | Must | C | AT-COLL-101 |
| FR-COLL-002 | COLL | Days-past-due calculation | Must | C | AT-COLL-01, AT-COLL-02 |
| FR-COLL-003 | COLL | Configurable buckets | Must | C | AT-COLL-102 |
| FR-COLL-004 | COLL | Collection assignment | Must | C | AT-COLL-103 |
| FR-COLL-005 | COLL | Contact history and notes | Must | C | AT-COLL-104 |
| FR-COLL-006 | COLL | Promises to pay | Must | C | AT-COLL-105 |
| FR-COLL-007 | COLL | Follow-ups and escalation | Should | C | AT-COLL-106 |
| FR-COLL-008 | COLL | Reminders and overdue notices | Should | C | AT-COLL-107 |
| FR-COLL-009 | COLL | Lawful collection safeguards | Must | P | AT-COLL-108 |
| FR-COLL-010 | COLL | PAR calculation | Must | C | AT-COLL-03 |
| FR-COLL-011 | COLL | Collection reports | Must | C | AT-COLL-109 |
| FR-RST-001 | RST | Modification request | Must | C | AT-RST-101 |
| FR-RST-002 | RST | Revised terms and schedule | Must | C | AT-RST-102 |
| FR-RST-003 | RST | Before-and-after comparison | Must | C | AT-RST-103 |
| FR-RST-004 | RST | Approval workflow | Must | C | AT-RST-104 |
| FR-RST-005 | RST | Borrower agreement | Must | C | AT-RST-105 |
| FR-RST-006 | RST | Execution and history | Must | C | AT-RST-01 |
| FR-RST-007 | RST | Overdue amounts treatment | Must | C | AT-RST-02 |
| FR-RST-008 | RST | Restructured flags and counters | Must | C | AT-RST-106 |
| FR-RST-009 | RST | Refinancing | Could | C | AT-RST-107 |
| FR-RST-010 | RST | DPD after modification | Must | C | AT-RST-02 |
| FR-CLS-001 | CLS | Settlement quotation | Must | C | AT-CLS-01 |
| FR-CLS-002 | CLS | Interest treatment options | Must | C | AT-CLS-01 |
| FR-CLS-003 | CLS | Early repayment fees | Must | C | AT-CLS-101 |
| FR-CLS-004 | CLS | Partial early repayment | Must | C | AT-CLS-102 |
| FR-CLS-005 | CLS | Full settlement and closure | Must | C | AT-CLS-103 |
| FR-CLS-006 | CLS | Collateral and guarantee release | Must | C | AT-CLS-104 |
| FR-CLS-007 | CLS | Closure with outstanding obligations prevented | Must | C | AT-CLS-02 |
| FR-CLS-008 | CLS | Post-closure restriction and reopening | Must | C | AT-CLS-105 |
| FR-CLS-009 | CLS | History retention | Must | C | AT-CLS-106 |
| FR-PEN-001 | PEN | Late-payment fees | Must | C | AT-PEN-101 |
| FR-PEN-002 | PEN | Penalty interest | Must | C | AT-PEN-01 |
| FR-PEN-003 | PEN | Percentage charges and caps | Must | C | AT-PEN-102 |
| FR-PEN-004 | PEN | Grace periods | Must | C | AT-PEN-01 |
| FR-PEN-005 | PEN | Versioned rules, no retroactivity | Must | C | AT-PEN-103 |
| FR-PEN-006 | PEN | Posting and review | Must | C | AT-PEN-104 |
| FR-PEN-007 | PEN | Waivers | Must | C | AT-PEN-02 |
| FR-PEN-008 | PEN | Reversals and recalculation | Must | C | AT-PEN-03 |
| FR-PEN-009 | PEN | Fee recognition settings | Must | C | AT-PEN-105 |
| FR-ACC-001 | ACC | Chart of accounts | Must | C | AT-ACC-101 |
| FR-ACC-002 | ACC | Account mappings | Must | C | AT-ACC-102 |
| FR-ACC-003 | ACC | Automatic postings | Must | C | AT-ACC-01 |
| FR-ACC-004 | ACC | Atomic posting | Must | C | AT-ACC-01 |
| FR-ACC-005 | ACC | Balanced and immutable journals | Must | C | AT-ACC-02 |
| FR-ACC-006 | ACC | Contract vs recognition separation | Must | C | AT-ACC-103 |
| FR-ACC-007 | ACC | Interest accrual | Must | C | AT-ACC-104 |
| FR-ACC-008 | ACC | Impairment and allowance | Should | C | AT-ACC-105 |
| FR-ACC-009 | ACC | Manual journals | Must | C | AT-ACC-106 |
| FR-ACC-010 | ACC | Cash and bank | Must | C | AT-ACC-107 |
| FR-ACC-011 | ACC | Reports | Must | C | AT-ACC-108 |
| FR-ACC-012 | ACC | Period close | Must | C | AT-ACC-109 |
| FR-ACC-013 | ACC | Subledger reconciliation | Must | C | AT-ACC-03 |
| FR-ACC-014 | ACC | External export | Should | P | AT-ACC-110 |
| FR-RPT-001 | RPT | Portfolio reports | Must | C | AT-RPT-01 |
| FR-RPT-002 | RPT | Collection reports | Must | C | AT-RPT-101 |
| FR-RPT-003 | RPT | Financial reports | Must | C | AT-RPT-102 |
| FR-RPT-004 | RPT | Credit and risk reports | Must | C | AT-RPT-103 |
| FR-RPT-005 | RPT | Report definitions | Must | C | AT-RPT-01 |
| FR-RPT-006 | RPT | Exports | Must | C | AT-RPT-104 |
| FR-RPT-007 | RPT | Regulatory reporting disclaimer | Must | C | AT-RPT-105 |
| FR-RPT-008 | RPT | Export control | Must | C | AT-RPT-106 |
| FR-NTF-001 | NTF | Borrower reminders | Should | C | AT-NTF-101 |
| FR-NTF-002 | NTF | Internal alerts | Must | C | AT-NTF-102 |
| FR-NTF-003 | NTF | Channels | Must | C | AT-NTF-103 |
| FR-NTF-004 | NTF | Bilingual templates | Must | C | AT-NTF-104 |
| FR-NTF-005 | NTF | Consent and preferences | Must | C | AT-NTF-105 |
| FR-NTF-006 | NTF | Delivery status and retries | Must | C | AT-NTF-01 |
| FR-NTF-007 | NTF | Communication history | Must | C | AT-NTF-106 |
| FR-FIL-001 | FIL | Document categories | Must | C | AT-FIL-101 |
| FR-FIL-002 | FIL | Metadata and versions | Must | C | AT-FIL-102 |
| FR-FIL-003 | FIL | Permissions and signed URLs | Must | C | AT-FIL-01 |
| FR-FIL-004 | FIL | Validation and scanning | Must | C | AT-FIL-103 |
| FR-FIL-005 | FIL | Access logs | Must | C | AT-FIL-104 |
| FR-FIL-006 | FIL | Retention | Should | C | AT-FIL-105 |
| FR-AUD-001 | AUD | Audited actions | Must | C | AT-AUD-02 |
| FR-AUD-002 | AUD | Audit fields | Must | C | AT-AUD-02 |
| FR-AUD-003 | AUD | Tamper protection | Must | C | AT-AUD-01 |
| FR-AUD-004 | AUD | Sensitive data exclusion | Must | C | AT-AUD-101 |
| FR-AUD-005 | AUD | Audit search and export | Must | C | AT-AUD-102 |
| FR-AUD-006 | AUD | Control exception report | Should | P | AT-AUD-103 |
| FR-PWN-001 | PWN | Item inspection | Could | C | AT-PWN-101 |
| FR-PWN-002 | PWN | Pawn ticket | Could | C | AT-PWN-102 |
| FR-PWN-003 | PWN | Custody and storage | Could | C | AT-PWN-103 |
| FR-PWN-004 | PWN | Redemption | Could | C | AT-PWN-01 |
| FR-PWN-005 | PWN | Extension | Could | C | AT-PWN-104 |
| FR-PWN-006 | PWN | Unredeemed items | Could | C | AT-PWN-105 |
| FR-PWN-007 | PWN | Pawn reconciliation | Could | P | AT-PWN-106 |

### Appendix B. Non-Functional Requirements Catalogue
| ID | Category | Target | Verification | Priority |
|---|---|---|---|---|
| NFR-PERF-001 | Performance | p95 ≤ 400 ms; error rate < 0.5 % | k6 load test | Must |
| NFR-PERF-002 | Performance | p95 ≤ 500 ms for first 25 results | Load test with trigram indexes | Must |
| NFR-PERF-003 | Performance | p95 ≤ 300 ms for ≤ 60 installments; ≤ 1 s for 365 daily installments | Benchmark | Must |
| NFR-PERF-004 | Performance | p95 ≤ 800 ms; sustained 30 repayments/s without errors | Concurrency load test | Must |
| NFR-PERF-005 | Performance | 40,000 loans ≤ 30 minutes | Batch benchmark | Must |
| NFR-PERF-006 | Performance | ≤ 3 s using daily snapshots | Browser timing | Should |
| NFR-PERF-007 | Performance | Branch/month reports ≤ 10 s; portfolio reports as background jobs ≤ 5 min | Report benchmarks | Should |
| NFR-PERF-008 | Performance | ≥ 150 concurrent users within PERF-001 | Load test | Must |
| NFR-SEC-001 | Security | MFA enforced for configured roles; lockout after 5 failures | Security tests | Must |
| NFR-SEC-002 | Security | 100 % endpoints covered by permission tests | Automated tests | Must |
| NFR-SEC-003 | Security | TLS grade A | TLS scanner | Must |
| NFR-SEC-004 | Security | Values unreadable in dumps | Dump inspection | Must |
| NFR-SEC-005 | Security | Configured values verified | Tests | Must |
| NFR-SEC-006 | Security | 0 high DAST findings | OWASP ZAP | Must |
| NFR-SEC-007 | Security | Login 10/min/IP; exports 20/h/user | Tests | Must |
| NFR-SEC-008 | Security | 0 public objects | Tests; audit | Must |
| NFR-SEC-009 | Security | Daily verification passes | Integrity test | Must |
| NFR-SEC-010 | Security | 0 secrets in repository | Secret scanning | Must |
| NFR-SEC-011 | Security | No open critical/high findings | Report | Should |
| NFR-FIN-001 | Financial Integrity | 100 % of verified cases (Section 19.3, Section 10.9) pass in CI | Calculation regression suite | Must |
| NFR-FIN-002 | Financial Integrity | 0 float usage for money or rates (static check) | Linters; code review | Must |
| NFR-FIN-003 | Financial Integrity | 100 % of injected failures leave no partial records | Fault injection | Must |
| NFR-FIN-004 | Financial Integrity | 0 duplicates under retry and concurrency tests | TC-PAY-003, TC-PAY-004, TC-DISB-002 | Must |
| NFR-FIN-005 | Financial Integrity | 0 differences nightly | Reconciliation job | Must |
| NFR-FIN-006 | Financial Integrity | 0 deletions of financial records | DB privileges; audit query | Must |
| NFR-FIN-007 | Financial Integrity | 100 % of revised schedules have prior versions retained | Database check | Must |
| NFR-FIN-008 | Financial Integrity | 0 unbalanced journals | Constraint; nightly check | Must |
| NFR-REL-001 | Reliability | ≥ 99.5 % monthly | Uptime monitoring | Must |
| NFR-REL-002 | Reliability | RPO ≤ 15 min | Backup monitoring | Must |
| NFR-REL-003 | Reliability | RTO ≤ 4 h; quarterly restore test with ledger reconciliation | Restore drill | Must |
| NFR-REL-004 | Reliability | 100 % errors in standard format | API tests | Must |
| NFR-REL-005 | Reliability | Alert within 5 min | Alert drill | Must |
| NFR-REL-006 | Reliability | Restart produces no duplicate accruals or penalties | Chaos test | Must |
| NFR-MAINT-001 | Maintainability | import-linter passes | CI | Must |
| NFR-MAINT-002 | Maintainability | Backend line coverage ≥ 80 %; engine, allocation and posting ≥ 95 % branch coverage | CI | Must |
| NFR-MAINT-003 | Maintainability | 100 % | CI check | Must |
| NFR-MAINT-004 | Maintainability | All schema changes via migrations | CI | Must |
| NFR-MAINT-005 | Maintainability | 100 % requests logged | Log review | Must |
| NFR-MAINT-006 | Maintainability | CI passes | CI | Must |
| NFR-USA-001 | Usability | 100 % strings translated; native review of templates | Review | Must |
| NFR-USA-002 | Usability | Usability test tasks completed | Usability test | Must |
| NFR-USA-003 | Usability | Consistent labels across screens and documents | UI review | Must |
| NFR-USA-004 | Usability | Measured in usability test | Usability test | Should |
| NFR-USA-005 | Usability | Confirmation and receipt show components | UI review | Must |
| NFR-USA-006 | Usability | Native visual check passes | Visual test | Must |
| NFR-USA-007 | Usability | No critical axe violations | axe-core | Should |

### C.1 Loan Agreement — Data Sections
| Section | Fields populated |
|---|---|
| Header | Company name and registration, branch, agreement number, date, language version |
| Parties | Borrower name (KM/EN), ID type and number, address; co-borrowers; guarantors |
| Loan terms | Principal, currency, purpose, disbursement method, term, frequency, interest method, rate and rate basis, day-count convention, effective rate disclosure (from the engine), fees, penalty rule, grace, first due date |
| Schedule | Repayment schedule annex generated from the schedule version (installment no., due date, principal, interest, fees, total, balance) |
| Collateral | Assets, identifiers, values, custody arrangements |
| Early settlement and modification | Settlement option per contract, prepayment rule |
| Signatures | Signature blocks for parties and witnesses; executed document hash recorded when uploaded |
