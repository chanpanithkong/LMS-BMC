# LMS staff training guide (English)

Khmer version: `TRAINING_GUIDE_KM.md`. Suggested sessions: 2 hours common + 2 hours per role, hands-on in the training
environment with demo data. Each trainee completes the role's UAT script as the practical exercise.

## 1. Everyone

- **Sign in** with your own username. Never share accounts — every action is recorded in the audit log with your name.
- **Two-step sign-in (MFA):** managers, accountants, approvers, auditors and administrators must set up an authenticator
  app (Google or Microsoft Authenticator) at first sign-in: My Account → Two-step sign-in → Set up → scan/type the key →
  enter the 6-digit code. After that, sign-in asks for the code each time.
- **Language:** switch English / ខ្មែរ at the top bar or in My Account. Printed documents follow the language you choose.
- **Search:** press Ctrl+K and type a name, phone, or a number such as `L-`, `RCP-`, `APP-`.
- **Branch:** you see your own branch only, unless your role covers all branches.
- **Mistakes are never deleted.** Payments and journals are corrected by reversal with a reason and a second person's approval.
- Too many wrong passwords lock the account for a while; ask your administrator if needed.

## 2. Loan officer

1. Borrowers → New: enter name (EN and KM), phone, ID. If the system warns about a duplicate, check it before saving.
2. Upload documents (ID, income, collateral photos). Files over 10 MB are refused.
3. Applications → New: choose the product, amount, term; check the schedule preview; submit.
4. After approval: Loans → agreement (Khmer/English) → record signing → accept terms → request disbursement.

## 3. Credit analyst and approver

- Analyst: open the application, complete the assessment (income, expenses, DSR) and recommend.
- Approver: Approvals queue shows what is within your limit. You cannot approve your own work.

## 4. Branch manager

- Authorise disbursements, approve back-dated payments, waivers within your limit (100 USD), reversals, rescheduling.
- Dashboard: portfolio, PAR, collections for your branch. Reports: export with the management-report label.

## 5. Cashier

1. Open your cashier session with the opening float every morning.
2. Repayments → Record: find the loan, enter amount and method; for transfers enter the bank reference. Print the receipt.
3. Do not press Save twice; if the screen is slow, wait — the system prevents a double receipt.
4. Wrong payment? Request a reversal with the reason; the branch manager approves.
5. Close the session at day end; count the cash; explain any difference.

## 6. Collection officer

- Collections → My overdue accounts. Record each call/visit; contacts are allowed 7:00–20:00, at most 3 a day.
- Record promises to pay; the system marks them kept or broken after the date.

## 7. Accountant

- Run **end of day** daily (Accounting → End of day). It accrues interest, bills installments, calculates penalties,
  sends reminders and reconciles. If it fails, nothing for that date posts until it is re-run successfully.
- Check Reconciliation daily: differences must be zero.
- Manual journals need a second person to approve.
- Data migration (go-live only): Go-live → Data migration, following the migration runbook.

## 8. Administrator

- Users & Roles: create users; giving a financial role needs the Owner's approval.
- Go-live → Readiness checks before go-live and after every upgrade.
- Backups run nightly on the server; check the Backups tab shows a recent backup with a passed restore test.

## Getting help

Write down the screen, the number shown (loan, receipt, application) and the message, then contact the system
administrator. Never send passwords or MFA codes to anyone.
