# Pilot branch and parallel run plan (SRS §20.7, §21.7)

**Pilot branch:** one branch chosen by the Owner (suggested: a mid-sized branch close to head office, e.g. PP1).
**Duration:** at least one full month including a month-end close (SRS: "at least one month-end").

## Before the pilot

- UAT signed for every role (`UAT_SCRIPTS.md`), finance sign-off included.
- Pilot staff trained (`TRAINING_GUIDE_EN.md` / `TRAINING_GUIDE_KM.md`), each with their own account and MFA where required.
- Branch printers tested with Khmer and English receipts, agreements and statements (AC-15).
- Pilot branch migrated and signed off (`MIGRATION_RUNBOOK.md`).

## Daily during the parallel run

| Step | Who | In the LMS | In legacy |
|---|---|---|---|
| Record every repayment and disbursement | Cashier / loan officer | Yes (system of record for receipts) | Same transaction re-keyed by back-office |
| End of day | Accountant | Run end of day | Legacy day close |
| Daily comparison | Accountant | RPT-01 portfolio, RPT-05 collections, RPT-17 PAR | Same legacy reports |
| Differences log | Accountant | — | — |

Any difference is logged the same day with: loan, component, LMS value, legacy value, cause (LMS defect / legacy
behaviour / keying error / policy difference), action and owner. LMS defects are fixed and re-tested before the next
day where possible.

## Month-end

1. Both systems close the month; Accountant compares the trial balance, interest income, fee/penalty income, PAR30 and
   the loan-count by status.
2. Differences must be explained to the cent; agreed policy differences (e.g. penalty start date, rounding) are written down.
3. Finance reviewer signs the month-end comparison.

## Exit criteria (go / no-go for the other branches)

- One month-end closed with all differences explained and no open LMS defect of severity High.
- Readiness page clean in production; restore test passed in the pilot month.
- Pilot staff confirm they can work without the legacy system (short survey).
- Owner approves the roll-out schedule for the remaining branches (one migration batch per branch, same runbook).

## Differences log

| Date | Loan | Component | LMS | Legacy | Cause | Action | Owner | Closed |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |
