"""Role dashboards (FR-DSH-002 loan officer, FR-DSH-004 cashier). Phase 8.

Each figure states its definition (FR-DSH-005); disbursements, collections and cash are labelled separately and never as
income (FR-DSH-006). "My" means records the officer created (borrowers, applications) and loans from those applications.
"""
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Optional
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.borrowers import Borrower
from app.models.ledger import CashierSession, Disbursement, Repayment
from app.models.origination import OPEN_APPLICATION_STATUSES, Loan, LoanApplication
from app.models.servicing import CollectionCase, PromiseToPay
from app.services.posting import q2

ZERO = Decimal("0.00")


def k(key, label, value, fmt="number", href=None, definition="", currency=None) -> dict:
    out = {"key": key, "label": label, "value": value, "format": fmt, "definition": definition}
    if href:
        out["href"] = href
    if currency:
        out["currency"] = currency
    return out


async def officer(db: AsyncSession, user_id: uuid.UUID) -> dict:
    today = date.today()
    borrowers = (await db.execute(select(func.count(Borrower.id)).where(Borrower.created_by == user_id))).scalar_one()
    apps = (await db.execute(select(LoanApplication.status, func.count()).where(LoanApplication.created_by == user_id,
                                                                                 LoanApplication.status.in_(OPEN_APPLICATION_STATUSES))
                             .group_by(LoanApplication.status))).all()
    by = dict(apps)
    my_loans = select(Loan.id).join(LoanApplication, LoanApplication.id == Loan.application_id).where(LoanApplication.created_by == user_id)
    review = (await db.execute(select(func.count(CollectionCase.id)).where(CollectionCase.status == "OPEN",
                                                                           CollectionCase.loan_id.in_(my_loans)))).scalar_one()
    follow = (await db.execute(select(func.count(CollectionCase.id)).where(CollectionCase.status == "OPEN", CollectionCase.loan_id.in_(my_loans),
                                                                           CollectionCase.next_follow_up.is_not(None),
                                                                           CollectionCase.next_follow_up <= today))).scalar_one()
    promises = (await db.execute(select(func.count(PromiseToPay.id)).where(PromiseToPay.status == "PENDING", PromiseToPay.loan_id.in_(my_loans),
                                                                           PromiseToPay.promised_date <= today))).scalar_one()
    rows = (await db.execute(select(LoanApplication, Borrower).join(Borrower, Borrower.id == LoanApplication.borrower_id)
                             .where(LoanApplication.created_by == user_id,
                                    LoanApplication.status.in_(("DRAFT", "PENDING_DOCUMENTS", "REJECTED")))
                             .order_by(LoanApplication.updated_at.desc()).limit(8))).all()
    items = [{"id": str(a.id), "reference": a.reference or "—", "borrower": b.name_en, "borrower_km": b.name_km, "status": a.status,
              "amount": str(a.amount), "currency": a.currency, "href": f"/applications/{a.id}"} for a, b in rows]
    return {"role": "LOANOFF", "title": "My work",
            "kpis": [k("my_borrowers", "My borrowers", borrowers, href="/borrowers", definition="Borrowers you registered"),
                     k("my_pending", "My applications in progress", sum(by.values()), href="/applications",
                       definition="Your applications from draft to awaiting approval"),
                     k("needs_documents", "Applications needing documents", by.get("PENDING_DOCUMENTS", 0), href="/applications?status=PENDING_DOCUMENTS",
                       definition="Your applications returned for documents"),
                     k("awaiting_decision", "Awaiting decision", by.get("PENDING_CREDIT_ASSESSMENT", 0) + by.get("PENDING_APPROVAL", 0),
                       href="/applications", definition="Your applications with the analyst or the approver"),
                     k("follow_ups", "Follow-ups due", follow + promises, href="/collections",
                       definition="Collection follow-ups and payment promises due on your loans, today or earlier"),
                     k("loans_review", "Loans requiring review", review, href="/collections",
                       definition="Your loans with an open collection case (past due)")],
            "items_title": "Applications needing your action", "items": items}


async def cashier(db: AsyncSession, user_id: uuid.UUID, branch_id: Optional[uuid.UUID], currency: str) -> dict:
    today = date.today()

    def scoped(stmt, col):
        return stmt.where(col == branch_id) if branch_id else stmt

    disb = (await db.execute(scoped(select(func.count(Disbursement.id), func.coalesce(func.sum(Disbursement.amount), 0),
                                           func.coalesce(func.sum(Disbursement.net_amount), 0))
                                    .where(Disbursement.status == "CONFIRMED", Disbursement.value_date == today, Disbursement.currency == currency),
                                    Disbursement.branch_id))).one()
    cash_out = (await db.execute(scoped(select(func.coalesce(func.sum(Disbursement.net_amount), 0))
                                        .where(Disbursement.status == "CONFIRMED", Disbursement.value_date == today, Disbursement.method == "CASH",
                                               Disbursement.currency == currency), Disbursement.branch_id))).scalar_one()
    reps = (await db.execute(scoped(select(Repayment.method, func.count(Repayment.id), func.coalesce(func.sum(Repayment.amount), 0))
                                    .where(Repayment.status == "COMPLETED", Repayment.value_date == today, Repayment.method != "UNAPPLIED",
                                           Repayment.currency == currency).group_by(Repayment.method), Repayment.branch_id))).all()
    collected = q2(sum((Decimal(a) for _, _, a in reps), ZERO))
    cash_in = q2(sum((Decimal(a) for m, _, a in reps if m == "CASH"), ZERO))
    count = sum(n for _, n, _ in reps)
    sessions = (await db.execute(scoped(select(CashierSession.status, func.count(CashierSession.id))
                                        .where(CashierSession.status.in_(("OPEN", "PENDING_REVIEW"))).group_by(CashierSession.status),
                                        CashierSession.branch_id))).all()
    by = dict(sessions)
    mine = (await db.execute(select(CashierSession).where(CashierSession.user_id == user_id, CashierSession.status == "OPEN",
                                                          CashierSession.currency == currency))).scalars().first()
    items = []
    if mine:
        items.append({"id": str(mine.id), "reference": mine.reference, "status": mine.status, "amount": str(mine.opening_float),
                      "currency": mine.currency, "borrower": f"Opened {mine.business_date.isoformat()}", "href": "/cashier"})
    return {"role": "CASHIER", "title": "Today at the counter",
            "kpis": [k("disbursed_today", "Disbursed today", str(q2(Decimal(disb[1]))), "money", "/disbursements",
                       f"{disb[0]} confirmed disbursement(s), principal; not income", currency),
                     k("collected_today", "Collected today", str(collected), "money", "/repayments",
                       f"{count} receipt(s), all methods; collections are not income", currency),
                     k("cash_receipts", "Cash receipts", str(cash_in), "money", "/cashier", "Repayments received in cash today", currency),
                     k("cash_payments", "Cash payments", str(q2(Decimal(cash_out))), "money", "/cashier",
                       "Net cash paid out for disbursements today", currency),
                     k("sessions_open", "Open cashier sessions", by.get("OPEN", 0), href="/cashier", definition="Sessions not yet closed"),
                     k("pending_reconciliation", "Pending cash reconciliation", by.get("PENDING_REVIEW", 0), href="/cashier",
                       definition="Closed sessions waiting for the manager's review")],
            "items_title": "My open session", "items": items}
