# Data migration runbook (SRS §20.7, AC-19, risk RK-10)

Scope loaded by the system: borrowers (name, phone, type, branch, legacy customer code), active loans, outstanding
balances by component, remaining schedules and unapplied credit. **Not loaded:** collateral, guarantors, documents and
DPD history — register collateral and guarantors on the loans after migration; legacy DPD is kept on each loan only to
compare with the system's DPD at cut-over.

Roles: Accountant uploads and posts (migration C, P); Business Owner signs off (migration A); Auditor views.
The person who posts a batch cannot sign it off.

## 1. Prepare

1. Agree the cut-over date (A-10) and freeze legacy postings for the branch at the end of that day.
2. Configure products, branches and the holiday calendar first. Each legacy product must map to a configured product
   whose version is in force on the cut-over date.
3. Download the template: **Go-live → Data migration → Template**. Fill the **Loans** sheet (one row per loan) and, if the
   legacy system can export it, the **Schedule** sheet with each remaining installment. Without schedule rows the system
   generates the remaining schedule from the outstanding principal, the next due date and the number of installments left.

Key columns: `principal_outstanding` includes `overdue_principal`; `interest_due`, `fees_outstanding` and
`penalties_outstanding` are billed and unpaid; `interest_accrued` is earned since `current_period_start` and not yet billed;
`oldest_due_date` is needed whenever something is overdue (it drives DPD).

## 2. Dry run

Upload the file with the cut-over date and the product mapping (`legacy code = product code`). Nothing is posted.
Every row gets a result:

- **Valid** — will be loaded.
- **Manual review** — the product cannot represent the legacy terms (frequency, amortisation, rate range, currency, or a
  schedule the engine cannot generate). These are not loaded; decide case by case (different product, product version,
  or keep in legacy until it closes).
- **Error** — missing or invalid data, totals that do not add up, or a legacy number already migrated. Fix and upload again.

Repeat until the file has only Valid rows plus agreed review items.

## 3. Post

**Post opening balances** loads every Valid row in one database transaction: borrower (reused by legacy customer code),
a MIGRATED application record, the loan (status Active), its schedule (one billed arrears row for overdue amounts plus
the future rows), `MIGRATION` loan-ledger rows per component and one opening journal per loan:

| Debit | Credit |
|---|---|
| Loans receivable – principal (outstanding) | Unapplied borrower payments (unapplied credit) |
| Interest receivable (due + accrued) | **Migration suspense (2900)** for the net |
| Fees and penalties receivable | |

Penalties after cut-over are calculated only from the day after cut-over; legacy late fees on the arrears row count as
already charged.

## 4. Reconcile

The batch shows legacy vs system by loan, branch and product for every component, DPD at cut-over vs legacy DPD,
the opening journals, the migration suspense balance and the full ledger reconciliation. Export it to Excel for the
finance file.

Clear the suspense with the legacy general-ledger opening balances: Accounting → New journal, debit Migration suspense
(2900) with the total and credit the legacy balance-sheet accounts (equity, borrowings, etc.) from the legacy trial
balance; a second user approves it. The suspense must net to **zero**.

## 5. Sign-off

The Business Owner (finance reviewer) enters a sign-off note. The system refuses unless every loan matches the legacy
balances, the ledger reconciles and the suspense is zero. Print the reconciliation export, sign it, and keep it with this
runbook. The readiness check MIGRATION turns Pass.

## 6. After cut-over

- Register collateral and guarantors for migrated loans; scan key documents.
- Run end of day each day; the pilot branch also keeps the legacy system running in parallel (`PILOT_PARALLEL_RUN.md`).
- A wrongly migrated loan is corrected with normal reversing/adjustment entries approved by finance — never by editing
  rows (the database refuses).

## Rehearsal

Run the whole runbook on staging with a copy of the real legacy export at least once before the cut-over weekend, and
record the time taken per 1,000 loans.
