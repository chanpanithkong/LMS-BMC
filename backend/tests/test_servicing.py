"""Acceptance tests — DISB, PAY, LOAN, ACC and end of day (§24.2.10, 24.2.12, 24.2.13, 24.2.18; phase 4).

Loan E1: 1,200.00 at 18 % a year, 12 monthly equal installments, 30/360 -> installment 110.02, principal 92.02 / 93.40 / 94.80.
Past-dated scenarios move the approval date back in the database and disburse with an earlier value date, so the
schedule is re-anchored to the actual disbursement date (FR-DISB-011) and earlier installments are already due.
"""
import asyncio
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models.accounting import AccountMapping, JournalEntry
from app.models.ledger import Disbursement, LoanTransaction, Repayment
from app.models.origination import Loan, LoanApplication
from app.models.products import LoanProduct, LoanProductVersion
from app.services import servicing as svc
from tests.conftest import auth
from tests.test_origination import API, approved_loan, code

TODAY = date.today()


def ik(extra: dict | None = None) -> dict:
    return {"Idempotency-Key": str(uuid.uuid4()), **(extra or {})}


async def accepted_loan(client, approved_on: date | None = None) -> dict:
    """E1 loan with an executed agreement and accepted terms."""
    app, loan = await approved_loan(client, amount="1200", term=12)
    lo = await auth(client, "loanoff")
    r = await client.post(f"{API}/loans/{loan['id']}/documents", json={"doc_type": "LOAN_AGREEMENT", "language": "EN"}, headers=lo)
    assert r.status_code == 201, r.text
    doc = r.json()["data"]
    r = await client.post(f"{API}/loans/{loan['id']}/documents/{doc['id']}/execute", headers=lo,
                          data={"method": "ELECTRONIC", "signed_on": TODAY.isoformat(),
                                "signatories": json.dumps([{"name": "Borrower", "role": "BORROWER"}])})
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/loans/{loan['id']}/accept-terms", headers=lo)
    assert r.status_code == 200 and r.json()["data"]["status"] == "ACCEPTED", r.text
    if approved_on:
        async with AsyncSessionLocal() as db:
            a = (await db.execute(select(LoanApplication).where(LoanApplication.id == uuid.UUID(app["id"])))).scalar_one()
            a.decided_at = datetime(approved_on.year, approved_on.month, approved_on.day, 9, tzinfo=timezone.utc)
            await db.commit()
    return loan


async def cashier_session(client, h):
    r = await client.post(f"{API}/cashier-sessions", json={"currency": "USD", "opening_float": "100000"}, headers=h)
    assert r.status_code in (201, 409), r.text


async def disburse(client, loan_id: str, value_date: date = TODAY, method: str = "CASH", confirm: bool = True) -> dict:
    lo, bm, cs = await auth(client, "loanoff"), await auth(client, "brmgr"), await auth(client, "cashier")
    body = {"amount": "1200.00", "method": method, "value_date": value_date.isoformat()}
    if method == "BANK_TRANSFER":
        body["recipient_account"] = "ABA 000 111 222"
    r = await client.post(f"{API}/loans/{loan_id}/disbursements", json=body, headers=ik(lo))
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    r = await client.post(f"{API}/disbursements/{d['id']}/authorise", json={}, headers=bm)
    assert r.status_code == 200, r.text
    if not confirm:
        return r.json()["data"]
    if method == "CASH":
        await cashier_session(client, cs)
        r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(cs))
    else:
        ac = await auth(client, "acct")
        assert (await client.post(f"{API}/disbursements/{d['id']}/execute", json={"external_reference": f"TRF-{d['id'][:6]}"},
                                  headers=ac)).status_code == 200
        r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(ac))
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def active_loan(client, days_back: int = 0, penalty: bool = False) -> dict:
    """Phase 4 scenarios run without the product's penalty rule (penalty rules are tested in test_servicing_p5)."""
    vd = TODAY - timedelta(days=days_back)
    loan = await accepted_loan(client, approved_on=vd - timedelta(days=1) if days_back else None)
    if not penalty:
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
            l.terms_snapshot = {**l.terms_snapshot, "penalty": {"daily_rate_pct": "0"}}
            await db.commit()
    await disburse(client, loan["id"], vd)
    return loan


async def servicing(client, loan_id: str, as_of: date | None = None) -> dict:
    r = await client.get(f"{API}/loans/{loan_id}/servicing", params={"as_of": as_of.isoformat()} if as_of else None,
                         headers=await auth(client, "loanoff"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def pay(client, loan_id: str, amount: str, value_date: date = TODAY, method: str = "BANK_TRANSFER", h=None, **kw):
    h = h or await auth(client, "cashier")
    body = {"amount": amount, "method": method, "value_date": value_date.isoformat(), **kw}
    if method != "CASH" and "external_reference" not in kw:
        body["external_reference"] = f"REF-{uuid.uuid4().hex[:10]}"
    return await client.post(f"{API}/loans/{loan_id}/repayments", json=body, headers=ik(h))


# ============================================================================ DISB
@pytest.mark.asyncio
async def test_disbursement_checks_sod_and_at_disb_04_fee_deducted(client: AsyncClient):
    async with AsyncSessionLocal() as db:  # AT-DISB-04 uses an illustrative 2 % processing fee
        pl = (await db.execute(select(LoanProduct).where(LoanProduct.code == "PL"))).scalar_one()
        v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.product_id == pl.id,
                                                               LoanProductVersion.version_no == 1))).scalar_one()
        saved = v.fees
        v.fees = [{"code": "PROCESSING", "basis": "PERCENT", "value": "2", "currency": None, "timing": "DEDUCTED"}]
        await db.commit()
    try:
        app, loan = await approved_loan(client, amount="1200", term=12)
        lo, bm = await auth(client, "loanoff"), await auth(client, "brmgr")
        chk = (await client.get(f"{API}/loans/{loan['id']}/disbursement-checks", headers=lo)).json()["data"]
        failed = {i["code"] for i in chk["items"] if not i["ok"]}
        assert {"TERMS_ACCEPTED", "AGREEMENT_EXECUTED"} <= failed
        r = await client.post(f"{API}/loans/{loan['id']}/disbursements", headers=ik(lo),
                              json={"amount": "1200", "method": "CASH", "value_date": TODAY.isoformat()})
        assert r.status_code == 409 and code(r) == "DISBURSEMENT_CHECKS_FAILED"
        r = await client.post(f"{API}/loans/{loan['id']}/disbursements", json={"amount": "1200", "method": "CASH",
                                                                                 "value_date": TODAY.isoformat()}, headers=lo)
        assert r.status_code == 422 and code(r) == "IDEMPOTENCY_KEY_REQUIRED"

        loan = await accepted_loan(client)
        r = await client.post(f"{API}/loans/{loan['id']}/disbursements", headers=ik(lo),
                              json={"amount": "600", "method": "CASH", "value_date": TODAY.isoformat()})
        assert r.status_code == 422 and code(r) == "PARTIAL_DISBURSEMENT_NOT_SUPPORTED"
        r = await client.post(f"{API}/loans/{loan['id']}/disbursements", headers=ik(lo),
                              json={"amount": "1200", "method": "CASH", "value_date": TODAY.isoformat()})
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        assert d["fee_total"] == "24.00" and d["net_amount"] == "1176.00" and d["status"] == "REQUESTED"
        # Requester cannot authorise (BR-SEC-003); the loan officer has no authorise permission anyway.
        assert (await client.post(f"{API}/disbursements/{d['id']}/authorise", json={}, headers=lo)).status_code == 403
        assert (await client.post(f"{API}/disbursements/{d['id']}/authorise", json={}, headers=bm)).status_code == 200
        cs = await auth(client, "cashier")
        await cashier_session(client, cs)
        r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(cs))
        assert r.status_code == 200 and r.json()["data"]["status"] == "CONFIRMED", r.text
        s = await servicing(client, loan["id"])
        assert s["balances"]["principal_outstanding"] == "1200.00" and s["balances"]["fees_outstanding"] == "0.00"
        got = (await client.get(f"{API}/loans/{loan['id']}", headers=lo)).json()["data"]
        assert got["status"] == "ACTIVE"
        async with AsyncSessionLocal() as db:
            j = (await db.execute(select(JournalEntry).where(JournalEntry.source_id == uuid.UUID(d["id"])))).scalar_one()
            await db.refresh(j, attribute_names=["lines"])
            lines = {(l.account_code, str(l.debit), str(l.credit)) for l in j.lines}
        assert lines == {("1100", "1200.00", "0.00"), ("1000", "0.00", "1176.00"), ("4100", "0.00", "24.00")}
    finally:
        async with AsyncSessionLocal() as db:
            v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == v.id))).scalar_one()
            v.fees = saved
            await db.commit()


@pytest.mark.asyncio
async def test_at_disb_01_over_limit_and_at_disb_02_duplicate_confirm(client: AsyncClient):
    loan = await accepted_loan(client)
    d = await disburse(client, loan["id"], confirm=False)
    cs = await auth(client, "cashier")
    await cashier_session(client, cs)
    key = {"Idempotency-Key": "K1-" + d["id"]}
    r1 = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers={**cs, **key})
    r2 = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers={**cs, **key})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json()["data"]["reference"] == r1.json()["data"]["reference"] and r2.json().get("idempotent_replay")
    async with AsyncSessionLocal() as db:
        n = (await db.execute(select(func.count()).select_from(LoanTransaction).where(
            LoanTransaction.loan_id == uuid.UUID(loan["id"]), LoanTransaction.txn_type == "DISBURSEMENT"))).scalar_one()
    assert n == 1
    r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(cs))
    assert r.status_code == 409 and code(r) == "DUPLICATE_DISBURSEMENT"
    r = await client.post(f"{API}/loans/{loan['id']}/disbursements", headers=ik(await auth(client, "loanoff")),
                          json={"amount": "100", "method": "CASH", "value_date": TODAY.isoformat()})
    assert r.status_code == 409 and code(r) == "EXCEEDS_COMMITMENT"


@pytest.mark.asyncio
async def test_at_disb_03_failed_transfer_creates_no_balance(client: AsyncClient):
    loan = await accepted_loan(client)
    d = await disburse(client, loan["id"], method="BANK_TRANSFER", confirm=False)
    ac = await auth(client, "acct")
    r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(ac))
    assert r.status_code == 409  # a transfer is confirmed only after it was sent
    assert (await client.post(f"{API}/disbursements/{d['id']}/execute", json={"external_reference": "TRF-9"}, headers=ac)).status_code == 200
    r = await client.post(f"{API}/disbursements/{d['id']}/fail", json={"reason": "Bank returned: account closed"}, headers=ac)
    assert r.status_code == 200 and r.json()["data"]["status"] == "FAILED"
    lo = await auth(client, "loanoff")
    assert (await client.get(f"{API}/loans/{loan['id']}", headers=lo)).json()["data"]["status"] == "PENDING_DISBURSEMENT"
    r = await client.get(f"{API}/loans/{loan['id']}/servicing", headers=lo)
    assert r.status_code == 409 and code(r) == "LOAN_NOT_DISBURSED"
    async with AsyncSessionLocal() as db:
        n = (await db.execute(select(func.count()).select_from(JournalEntry).where(JournalEntry.loan_id == uuid.UUID(loan["id"])))).scalar_one()
    assert n == 0
    await disburse(client, loan["id"], method="BANK_TRANSFER")  # a new request is allowed
    assert (await servicing(client, loan["id"]))["balances"]["principal_outstanding"] == "1200.00"


@pytest.mark.asyncio
async def test_disbursement_reversal_needs_second_user_and_no_repayment(client: AsyncClient):
    loan = await accepted_loan(client)
    d = await disburse(client, loan["id"])
    ac, bm = await auth(client, "acct"), await auth(client, "brmgr")
    assert (await client.post(f"{API}/disbursements/{d['id']}/reversal-request", json={"reason": "Wrong borrower paid"},
                              headers=ac)).status_code == 200
    r = await client.post(f"{API}/disbursements/{d['id']}/reverse", json={}, headers=bm)
    assert r.status_code == 200 and r.json()["data"]["status"] == "REVERSED", r.text
    lo = await auth(client, "loanoff")
    assert (await client.get(f"{API}/loans/{loan['id']}", headers=lo)).json()["data"]["status"] == "PENDING_DISBURSEMENT"
    async with AsyncSessionLocal() as db:
        total = (await db.execute(select(func.sum(LoanTransaction.amount)).where(LoanTransaction.loan_id == uuid.UUID(loan["id"]),
                                                                                 LoanTransaction.component == "PRINCIPAL"))).scalar_one()
    assert Decimal(total) == 0


# ============================================================================ PAY
@pytest.mark.asyncio
async def test_at_pay_01_waterfall_and_receipt(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    async with AsyncSessionLocal() as db:
        l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
        l.terms_snapshot = {**l.terms_snapshot, "penalty": {"daily_rate_pct": "0"}}  # fixed charges only (rules: phase 5 tests)
        ctx = await svc.load_ctx(db, l, None)
        await svc.charge(ctx, 1, "PENALTY", Decimal("3.00"), TODAY, "Late payment penalty (test)")
        await svc.charge(ctx, 1, "FEE", Decimal("5.00"), TODAY, "Late fee (test)")
        await db.commit()
    s = await servicing(client, loan["id"])
    inst1 = s["installments"][0]
    assert inst1["billed"] and inst1["interest"] == "18.00" and inst1["principal"] == "92.02"
    assert s["installments"][1]["billed"] is False
    pv = (await client.post(f"{API}/loans/{loan['id']}/repayments/preview", json={"amount": "100.00"},
                            headers=await auth(client, "cashier"))).json()["data"]
    assert [(a["component"], a["amount"]) for a in pv["allocations"]] == [("PENALTY", "3.00"), ("FEE", "5.00"), ("INTEREST", "18.00"), ("PRINCIPAL", "74.00")]
    r = await pay(client, loan["id"], "100.00")
    assert r.status_code == 201, r.text
    rep = r.json()["data"]
    assert [(a["component"], a["amount"]) for a in rep["allocations"]] == [("PENALTY", "3.00"), ("FEE", "5.00"), ("INTEREST", "18.00"), ("PRINCIPAL", "74.00")]
    s = await servicing(client, loan["id"])
    assert s["installments"][0]["unpaid"]["PRINCIPAL"] == "18.02"
    assert s["balances"]["principal_outstanding"] == "1126.00" and s["balances"]["penalties_outstanding"] == "0.00"
    cs = await auth(client, "cashier")
    first = await client.get(f"{API}/repayments/{rep['id']}/receipt", headers=cs)
    second = await client.get(f"{API}/repayments/{rep['id']}/receipt", headers=cs)
    assert first.content.startswith(b"%PDF") and "COPY" not in first.headers["content-disposition"]
    assert "COPY" in second.headers["content-disposition"]


@pytest.mark.asyncio
async def test_at_pay_02_excess_held_unapplied_and_duplicate_reference(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    r = await pay(client, loan["id"], "150.00", external_reference="BANK-DUP-1")
    assert r.status_code == 201, r.text
    rep = r.json()["data"]
    assert rep["unapplied_amount"] == "39.98"
    assert sum(Decimal(a["amount"]) for a in rep["allocations"] if a["component"] != "UNAPPLIED") == Decimal("110.02")
    s = await servicing(client, loan["id"])
    assert s["balances"]["unapplied"] == "39.98" and s["balances"]["principal_outstanding"] == "1107.98"
    r = await pay(client, loan["id"], "10.00", external_reference="BANK-DUP-1")
    assert r.status_code == 409 and code(r) == "DUPLICATE_REFERENCE"
    # Same key + same body replays; same key + different body is a conflict (§15.1).
    h = {**(await auth(client, "cashier")), "Idempotency-Key": "pay-" + loan["id"]}
    body = {"amount": "5.00", "method": "BANK_TRANSFER", "value_date": TODAY.isoformat(), "external_reference": "IDEM-" + loan["id"][:8]}
    a = await client.post(f"{API}/loans/{loan['id']}/repayments", json=body, headers=h)
    b = await client.post(f"{API}/loans/{loan['id']}/repayments", json=body, headers=h)
    c = await client.post(f"{API}/loans/{loan['id']}/repayments", json={**body, "amount": "6.00"}, headers=h)
    assert a.status_code == 201 and b.status_code == 201 and a.json()["data"]["receipt_no"] == b.json()["data"]["receipt_no"]
    assert c.status_code == 409 and code(c) == "IDEMPOTENCY_CONFLICT"


@pytest.mark.asyncio
async def test_at_pay_03_concurrent_repayments_serialised(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    cs = await auth(client, "cashier")
    r1, r2 = await asyncio.gather(pay(client, loan["id"], "100.00", h=cs), pay(client, loan["id"], "100.00", h=cs))
    assert r1.status_code == 201 and r2.status_code == 201, (r1.text, r2.text)
    allocated = sum(Decimal(a["amount"]) for r in (r1, r2) for a in r.json()["data"]["allocations"] if a["component"] != "UNAPPLIED")
    assert allocated == Decimal("110.02")
    s = await servicing(client, loan["id"])
    assert s["balances"]["unapplied"] == "89.98" and s["installments"][0]["status"] == "PAID"


@pytest.mark.asyncio
async def test_at_pay_04_reversal_keeps_original_and_restores_dpd(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    r = await pay(client, loan["id"], "110.02")
    rep = r.json()["data"]
    s = await servicing(client, loan["id"])
    assert s["installments"][0]["status"] == "PAID" and s["balances"]["dpd"] == 0
    cs, bm = await auth(client, "cashier"), await auth(client, "brmgr")
    r = await client.post(f"{API}/repayments/{rep['id']}/reversal-requests", json={"reason_code": "RETURNED", "reason": "Transfer returned"},
                          headers=cs)
    assert r.status_code == 201, r.text
    req = r.json()["data"]
    assert (await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(cs))).status_code == 403
    r = await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(bm))
    assert r.status_code == 200, r.text
    got = (await client.get(f"{API}/repayments/{rep['id']}", headers=cs)).json()["data"]
    assert got["status"] == "REVERSED" and got["reversal_requests"][0]["status"] == "APPROVED"
    s = await servicing(client, loan["id"])
    inst1 = s["installments"][0]
    assert inst1["total_unpaid"] == "110.02"
    assert s["balances"]["dpd"] == (TODAY - date.fromisoformat(inst1["due_date"])).days
    assert s["balances"]["principal_outstanding"] == "1200.00"


@pytest.mark.asyncio
async def test_reversal_reallocates_later_payments(client: AsyncClient):
    """§11.7: after reversing an earlier payment, a later one is re-run in value-date order and settles the oldest installment."""
    loan = await active_loan(client, days_back=66)  # two installments due
    first = (await pay(client, loan["id"], "110.02")).json()["data"]
    second = (await pay(client, loan["id"], "110.02")).json()["data"]
    assert second["allocations"][0]["installment_no"] == 2
    cs, bm = await auth(client, "cashier"), await auth(client, "brmgr")
    req = (await client.post(f"{API}/repayments/{first['id']}/reversal-requests", json={"reason_code": "WRONG_LOAN", "reason": "Wrong loan"},
                             headers=cs)).json()["data"]
    r = await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(bm))
    assert r.status_code == 200 and r.json()["data"]["reallocated"] == [second["receipt_no"]]
    s = await servicing(client, loan["id"])
    assert s["installments"][0]["status"] == "PAID" and s["installments"][1]["total_unpaid"] == "110.02"


@pytest.mark.asyncio
async def test_backdating_window_needs_manager_approval(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    vd = TODAY - timedelta(days=4)
    r = await pay(client, loan["id"], "50.00", value_date=vd)
    assert r.status_code == 403 and code(r) == "BACKDATE_APPROVAL_REQUIRED"
    bm = await auth(client, "brmgr")
    a = (await client.post(f"{API}/loans/{loan['id']}/backdate-approvals", json={"value_date": vd.isoformat(), "reason": "Paid at agent"},
                           headers=bm)).json()["data"]
    r = await pay(client, loan["id"], "50.00", value_date=vd, backdate_approval_id=a["id"])
    assert r.status_code == 201, r.text
    r = await pay(client, loan["id"], "50.00", value_date=vd, backdate_approval_id=a["id"])
    assert r.status_code == 403  # an approval is used once


@pytest.mark.asyncio
async def test_cash_needs_session_and_variance_is_reviewed(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    lo = await auth(client, "brmgr")  # branch manager has no cashier session
    bm_pay = await client.post(f"{API}/loans/{loan['id']}/repayments", headers=ik(lo),
                               json={"amount": "10.00", "method": "CASH", "value_date": TODAY.isoformat()})
    assert bm_pay.status_code == 403  # recording payments is the cashier's job
    cs = await auth(client, "cashier")
    sess = (await client.get(f"{API}/cashier-sessions/current", headers=cs)).json()["data"]
    if not sess:
        await cashier_session(client, cs)
        sess = (await client.get(f"{API}/cashier-sessions/current", headers=cs)).json()["data"]
    s = sess[0]
    r = await pay(client, loan["id"], "20.00", method="CASH")
    assert r.status_code == 201, r.text
    s = (await client.get(f"{API}/cashier-sessions/current", headers=cs)).json()["data"][0]
    counted = Decimal(s["expected_now"]) - Decimal("1.50")
    r = await client.post(f"{API}/cashier-sessions/{s['id']}/close", json={"counted": str(counted)}, headers=cs)
    assert r.status_code == 200 and r.json()["data"]["status"] == "PENDING_REVIEW" and r.json()["data"]["variance"] == "-1.50"
    r = await client.post(f"{API}/cashier-sessions/{s['id']}/review", json={"comment": "Counted twice"}, headers=await auth(client, "acct"))
    assert r.status_code == 200 and r.json()["data"]["status"] == "CLOSED"
    r = await pay(client, loan["id"], "20.00", method="CASH")
    assert r.status_code == 409 and code(r) == "CASHIER_SESSION_REQUIRED"


# ============================================================================ LOAN
@pytest.mark.asyncio
async def test_at_loan_01_02_balance_reconstruction(client: AsyncClient):
    loan = await active_loan(client, days_back=95)
    s = await servicing(client, loan["id"])
    due = [i for i in s["installments"] if i["billed"]]
    assert len(due) == 3
    bm = await auth(client, "brmgr")
    for i in due:
        vd = date.fromisoformat(i["due_date"])
        appr = None
        if (TODAY - vd).days > 3:
            appr = (await client.post(f"{API}/loans/{loan['id']}/backdate-approvals", json={"value_date": vd.isoformat(), "reason": "On time"},
                                      headers=bm)).json()["data"]["id"]
        r = await pay(client, loan["id"], "110.02", value_date=vd, **({"backdate_approval_id": appr} if appr else {}))
        assert r.status_code == 201, r.text
    third = date.fromisoformat(due[2]["due_date"])
    b = (await client.get(f"{API}/loans/{loan['id']}/balances", params={"as_of": third.isoformat()},
                          headers=await auth(client, "loanoff"))).json()["data"]
    assert b["principal_outstanding"] == "919.78" and b["source"] == "ledger"
    assert Decimal("1200.00") - (Decimal("92.02") + Decimal("93.40") + Decimal("94.80")) == Decimal(b["principal_outstanding"])
    s = await servicing(client, loan["id"])
    assert s["balances"]["principal_outstanding"] == "919.78"  # AT-LOAN-02: not the remaining installments
    remaining = sum(Decimal(i["total"]) for i in s["installments"][3:])
    assert remaining == Decimal("990.14")
    before_second = (await client.get(f"{API}/loans/{loan['id']}/balances", params={"as_of": due[1]["period_start"]},
                                      headers=await auth(client, "loanoff"))).json()["data"]
    assert before_second["principal_outstanding"] == "1107.98"


# ============================================================================ ACC
@pytest.mark.asyncio
async def test_at_acc_01_missing_mapping_rolls_back_payment(client: AsyncClient):
    loan = await active_loan(client, days_back=35)
    async with AsyncSessionLocal() as db:
        l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
        ctx = await svc.load_ctx(db, l, None)
        await svc.charge(ctx, 1, "PENALTY", Decimal("3.00"), TODAY, "Penalty (test)")
        await db.commit()
        m = (await db.execute(select(AccountMapping).where(AccountMapping.key == "PENALTY_RECEIVABLE"))).scalar_one()
        mid, saved = m.id, m.account_code
        journals_before = (await db.execute(select(func.count()).select_from(JournalEntry))).scalar_one()
    ac = await auth(client, "acct")
    assert (await client.delete(f"{API}/accounting/mappings/{mid}", headers=ac)).status_code == 200
    try:
        r = await pay(client, loan["id"], "100.00")
        assert r.status_code == 422 and code(r) == "ACCOUNT_MAPPING_MISSING", r.text
        async with AsyncSessionLocal() as db:
            reps = (await db.execute(select(func.count()).select_from(Repayment).where(Repayment.loan_id == uuid.UUID(loan["id"])))).scalar_one()
            journals_after = (await db.execute(select(func.count()).select_from(JournalEntry))).scalar_one()
        assert reps == 0 and journals_after == journals_before
    finally:
        rr = await client.put(f"{API}/accounting/mappings", json={"key": "PENALTY_RECEIVABLE", "account_code": saved}, headers=ac)
        assert rr.status_code == 200, rr.text
    assert (await pay(client, loan["id"], "100.00")).status_code == 201


@pytest.mark.asyncio
async def test_at_acc_02_unbalanced_manual_journal_and_maker_checker(client: AsyncClient):
    ac, ow = await auth(client, "acct"), await auth(client, "owner")
    body = {"entry_date": TODAY.isoformat(), "currency": "USD", "description": "Office rent",
            "lines": [{"account_code": "5200", "debit": "100.00"}, {"account_code": "1010", "credit": "99.99"}]}
    r = await client.post(f"{API}/accounting/journals", json=body, headers=ik(ac))
    assert r.status_code == 422 and code(r) == "UNBALANCED_JOURNAL"
    body["lines"][1]["credit"] = "100.00"
    r = await client.post(f"{API}/accounting/journals", json=body, headers=ik(ac))
    assert r.status_code == 201 and r.json()["data"]["status"] == "PENDING_APPROVAL", r.text
    j = r.json()["data"]
    assert (await client.post(f"{API}/accounting/journals/{j['id']}/approve", json={}, headers=ac)).status_code == 403
    r = await client.post(f"{API}/accounting/journals/{j['id']}/approve", json={}, headers=ow)
    assert r.status_code == 200 and r.json()["data"]["status"] == "POSTED"
    r = await client.post(f"{API}/accounting/journals/{j['id']}/reverse", json={"reason": "Booked to wrong month"}, headers=ac)
    assert r.status_code == 200 and r.json()["data"]["reversal_of_id"] == j["id"]
    tb = (await client.get(f"{API}/accounting/trial-balance", headers=ac)).json()["data"]
    assert tb["balanced"] is True


@pytest.mark.asyncio
async def test_at_acc_03_at_loan_03_reconciliation_and_end_of_day(client: AsyncClient):
    """Runs last: end of day for today, then the subledger equals the GL control accounts."""
    loan = await active_loan(client, days_back=10)
    await pay(client, loan["id"], "30.00")
    ac = await auth(client, "acct")
    r = await client.post(f"{API}/accounting/eod", json={"business_date": TODAY.isoformat()}, headers=ac)
    assert r.status_code == 200, r.text
    run = r.json()["data"][-1]
    assert run["status"] == "COMPLETED" and run["loans_processed"] >= 1
    assert run["summary"]["reconciliation"]["balanced"] is True, run["summary"]["reconciliation"]
    again = await client.post(f"{API}/accounting/eod", json={"business_date": TODAY.isoformat()}, headers=ac)
    assert again.json()["data"][-1]["id"] == run["id"]  # idempotent per business date
    rec = (await client.get(f"{API}/accounting/reconciliation", headers=ac)).json()["data"]
    principal = next(i for i in rec["control_accounts"] if i["account_code"] == "1100" and i["currency"] == "USD")
    assert principal["difference"] == "0.00" and rec["cache_differences"] == []
    s = await servicing(client, loan["id"])
    assert Decimal(s["balances"]["interest_accrued"]) > 0  # accrued, not yet due
