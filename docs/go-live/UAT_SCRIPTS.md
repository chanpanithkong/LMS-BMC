# User acceptance test scripts (SRS §21.7, finance sign-off)

Run on staging with a copy of the configuration and synthetic or migrated data. Each tester uses their own account.
Record Pass/Fail, the reference shown by the system (application, loan, receipt, journal number) and notes.
A Fail is logged as a defect with steps and screenshot; the script is re-run after the fix.

## Loan officer (LOANOFF)

| ID | Steps | Expected |
|---|---|---|
| LO-01 | Borrowers → New; enter a borrower with an ID number that already exists | Duplicate warning with the matching borrower; save only with a reason |
| LO-02 | Upload ID and income documents; open the access log | Versions kept; download link expires after 5 minutes; access logged |
| LO-03 | New application (product PL, 1,200 USD, 12 months); check the schedule preview | Installment 110.02 USD (E1); first due date per calendar |
| LO-04 | Submit with a missing required document | Blocked with the missing document named |
| LO-05 | After approval: generate the agreement in Khmer and English; record execution; accept terms | PDFs print correctly; loan status Pending disbursement |

## Credit analyst / approver (CRANALYST, CREDAPPR)

| ID | Steps | Expected |
|---|---|---|
| CR-01 | Complete an assessment with income and expenses | DSR and NDI shown; recommendation saved |
| CR-02 | Approver approves an amount above their limit | Refused; escalation required |
| CR-03 | Analyst tries to approve own recommendation | Refused (segregation of duties) |

## Branch manager (BRMGR)

| ID | Steps | Expected |
|---|---|---|
| BR-01 | Authorise a disbursement requested by the loan officer | Authorised; the requester cannot authorise |
| BR-02 | Approve a back-dated repayment beyond the window | Approval needed before the cashier can post |
| BR-03 | Approve a waiver above BRMGR's limit (100 USD) | Refused; Owner can approve |
| BR-04 | View another branch's loan by URL | Not found (branch scope) |
| BR-05 | Print agreement, receipt and statement on the branch printer in KM and EN (AC-15) | Correct Khmer rendering, totals, page breaks |

## Cashier (CASHIER)

| ID | Steps | Expected |
|---|---|---|
| CSH-01 | Open session with float; confirm a cash disbursement | Cash out recorded; loan Active; journal posted |
| CSH-02 | Record a repayment of 110.02 USD on loan from LO-03 | Receipt; allocation penalty → fees → interest → principal; DPD 0 |
| CSH-03 | Submit the same repayment twice quickly (double click) | One receipt only |
| CSH-04 | Request reversal; branch manager approves | Original kept, mirror entries, DPD restored (AC-13) |
| CSH-05 | Close session with a variance | Variance needs review |

## Collections (COLLOFF)

| ID | Steps | Expected |
|---|---|---|
| COL-01 | Open My overdue accounts; record a contact at 21:00 | Refused (contact hours 7–20) unless overridden with permission |
| COL-02 | Record a promise to pay; run end of day after the date | Promise Kept / Partly kept / Broken |
| COL-03 | Export RPT-12 and RPT-17 for 50 loans; compare DPD/PAR with a manual sheet (AC-14) | Same values |

## Accountant (ACCT) — finance sign-off section

| ID | Steps | Expected |
|---|---|---|
| FIN-01 | Run end of day; open Accounting → Reconciliation | Zero differences |
| FIN-02 | For 3 loans per active product version recompute the schedule independently (spreadsheet) (AC-03) | Same to the cent; signed comparison sheet |
| FIN-03 | Manual journal unbalanced | Refused (AT-ACC-02) |
| FIN-04 | Trial balance, income statement (RPT-24), balance sheet (RPT-25) | Balanced; labelled management report |
| FIN-05 | Settlement quote and early settlement; closure letter | Quote valid on its date; loan Closed – early settlement; security released |
| FIN-06 | Migration dry run, post, reconciliation, suspense clearing (`MIGRATION_RUNBOOK.md`) | Zero differences; Owner sign-off accepted |

## Auditor (AUDITOR) and administrator (SYSADMIN)

| ID | Steps | Expected |
|---|---|---|
| AUD-01 | Pick 20 financial transactions and approvals; find each in the audit log (AC-11) | User, time, before/after, reason present; chain verifies |
| AUD-02 | Try any change | No create/update rights |
| ADM-01 | Create a user with a financial role | Needs Owner approval (AC-10) |
| ADM-02 | Sign in with a privileged role without MFA in production mode | Sent to My Account to set up MFA; nothing else works until done |
| ADM-03 | Go-live → Readiness checks | Every item Pass or explained |

## Sign-off

| Role | Tester | Scripts passed | Open defects | Signature | Date |
|---|---|---|---|---|---|
| Loan officer | | | | | |
| Credit | | | | | |
| Branch manager | | | | | |
| Cashier | | | | | |
| Collections | | | | | |
| **Finance (Accountant + Finance reviewer)** | | | | | |
| Auditor | | | | | |
