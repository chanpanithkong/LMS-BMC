"""Phase 8 acceptance tests: provisioning policy and runs (FR-ACC-008, RPT-38), accrual suspension and fee recognition
(FR-ACC-006, FR-PEN-009), bank reconciliation (FR-ACC-010), approval limits and delegation (FR-AUTH-006), advance
payments applied to principal (FR-PAY-005) and role dashboards (FR-DSH-002, FR-DSH-004)."""
from datetime import date, timedelta
from decimal import Decimal
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.models.accounting import JournalEntry, JournalLine
from app.models.auth import User
from app.models.ledger import LoanBalance
from app.models.origination import Loan
from app.models.products import LoanProduct, LoanProductVersion
from app.services import recognition as rec
from app.services import servicing as svc
from tests.conftest import auth
from tests.test_origination import API, code
from tests.test_servicing import TODAY, ik, pay, servicing
from tests.test_servicing_p5 import loan_due, recon_ok, reverse, set_extra


async def gl(account: str, loan_id: str | None = None, currency: str = "USD", before: date | None = None) -> Decimal:
    """Debit minus credit on an account (optionally for one loan / before a date)."""
    async with AsyncSessionLocal() as db:
        stmt = (select(func.coalesce(func.sum(JournalLine.debit), 0) - func.coalesce(func.sum(JournalLine.credit), 0))
                .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                .where(JournalLine.account_code == account, JournalEntry.currency == currency,
                       JournalEntry.status.in_(("POSTED", "REVERSED"))))
        if loan_id:
            stmt = stmt.where(JournalEntry.loan_id == uuid.UUID(loan_id))
        if before:
            stmt = stmt.where(JournalEntry.entry_date < before)
        return Decimal((await db.execute(stmt)).scalar_one() or 0).quantize(Decimal("0.01"))


async def user_id(username: str) -> str:
    async with AsyncSessionLocal() as db:
        return str((await db.execute(select(User.id).where(User.username == username))).scalar_one())


# ============================================================================ FR-ACC-008 provisioning
@pytest.mark.asyncio
async def test_provision_policy_maker_checker_run_reverse_and_rpt38(client: AsyncClient):
    acct, owner = await auth(client, "acct"), await auth(client, "owner")
    pols = (await client.get(f"{API}/accounting/provision-policies", headers=acct)).json()["data"]
    template = pols["template"]
    assert [c["code"] for c in template][:2] == ["NORMAL", "SPECIAL_MENTION"]

    bad = [dict(c) for c in template]
    bad[1]["min_dpd"] = 35  # gap 30-34
    r = await client.post(f"{API}/accounting/provision-policies", json={"effective_from": TODAY.isoformat(), "classes": bad}, headers=acct)
    assert r.status_code == 422, r.text

    r = await client.post(f"{API}/accounting/provision-policies", headers=acct,
                          json={"effective_from": TODAY.isoformat(), "classes": template, "restructured_min_class": "SPECIAL_MENTION",
                                "note": "Illustrative rates for the test"})
    assert r.status_code == 201, r.text
    pol = r.json()["data"]
    assert pol["status"] == "DRAFT" and "submit" in pol["actions"]
    assert (await client.post(f"{API}/accounting/provision-policies/{pol['id']}/submit", json={}, headers=acct)).json()["data"]["status"] == "PENDING_APPROVAL"
    # the accountant cannot approve; the Owner (another user) can
    assert (await client.post(f"{API}/accounting/provision-policies/{pol['id']}/approve", json={}, headers=acct)).status_code == 403
    r = await client.post(f"{API}/accounting/provision-policies/{pol['id']}/approve", json={"comment": "Approved"}, headers=owner)
    assert r.status_code == 200 and r.json()["data"]["status"] == "ACTIVE", r.text

    loan = await loan_due(client, 1, TODAY - timedelta(days=41))  # 41 days past due -> special mention, 3 %
    pv = (await client.get(f"{API}/accounting/provision-preview", headers=acct)).json()["data"]
    assert any(g["class_code"] == "SPECIAL_MENTION" and g["loans"] >= 1 for g in pv["summary"])

    r = await client.post(f"{API}/accounting/provision-runs", json={"as_of": TODAY.isoformat()}, headers=acct)
    assert r.status_code == 422 and code(r) == "IDEMPOTENCY_KEY_REQUIRED"
    r = await client.post(f"{API}/accounting/provision-runs", json={"as_of": TODAY.isoformat()}, headers=ik(acct))
    assert r.status_code == 201, r.text
    run = r.json()["data"]
    usd = [t for t in run["totals"] if t["currency"] == "USD"]
    assert usd and all(Decimal(t["adjustment"]) == Decimal(t["required"]) - Decimal(t["previous"]) for t in usd)
    detail = (await client.get(f"{API}/accounting/provision-runs/{run['id']}", headers=acct)).json()["data"]
    mine = next(l for l in detail["lines"] if l["loan_id"] == loan["id"])
    assert mine["class_code"] == "SPECIAL_MENTION" and mine["dpd"] == 41 and mine["required"] == "36.00"
    # the allowance now equals the required total (contra-asset: credit balance)
    assert -(await gl("1190")) == sum((Decimal(t["required"]) for t in usd), Decimal("0"))

    r = await client.post(f"{API}/accounting/provision-runs", json={"as_of": TODAY.isoformat()}, headers=ik(acct))
    assert r.status_code == 409 and code(r) == "PROVISION_RUN_EXISTS"
    rpt = (await client.get(f"{API}/reports/RPT-38", headers=owner)).json()["data"]
    row = next(x for x in rpt["rows"] if x["_loan_id"] == loan["id"])
    assert row["class"] == "Special mention" and row["required"] == "36.00"

    # reversal of the latest run, then a fresh run; a new policy cannot start on or before a posted run
    r = await client.post(f"{API}/accounting/provision-runs/{run['id']}/reverse", json={"reason": "Re-run after data fix"}, headers=acct)
    assert r.status_code == 200 and r.json()["data"]["status"] == "REVERSED", r.text
    r = await client.post(f"{API}/accounting/provision-runs", json={"as_of": TODAY.isoformat()}, headers=ik(acct))
    assert r.status_code == 201, r.text
    p2 = (await client.post(f"{API}/accounting/provision-policies", json={"effective_from": TODAY.isoformat(), "classes": template},
                            headers=acct)).json()["data"]
    r = await client.post(f"{API}/accounting/provision-policies/{p2['id']}/submit", json={}, headers=acct)
    assert r.status_code == 409 and code(r) == "POLICY_NOT_PROSPECTIVE"
    await recon_ok(client)


# ============================================================================ FR-ACC-006 / FR-PEN-009 recognition
@pytest.mark.asyncio
async def test_accrual_suspension_release_on_collection_and_reversal(client: AsyncClient):
    acct = await auth(client, "acct")
    r = await client.put(f"{API}/accounting/recognition-policy", headers=acct,
                         json={"accrual_suspension_dpd": 30, "reverse_accrued_on_suspension": True, "fee_recognition": {"LATE_FEE": "ON_COLLECTION"}})
    assert r.status_code == 200, r.text
    try:
        loan = await loan_due(client, 1, TODAY - timedelta(days=41))
        lid = loan["id"]
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(lid)))).scalar_one()
            ctx = await svc.load_ctx(db, l, None)
            assert await rec.update_suspension(ctx, TODAY) == "SUSPENDED"
            interest = ctx.bal.interest_accrued + ctx.bal.interest_due
            await db.commit()
        held = -(await gl("1115", lid))
        assert held == interest and held > 0  # recognised interest moved to suspense
        assert (await client.get(f"{API}/accounting/recognition-policy", headers=acct)).json()["data"]["loans_suspended"] >= 1

        r = await pay(client, lid, "10.00")  # all of it goes to overdue interest
        assert r.status_code == 201, r.text
        assert -(await gl("1115", lid)) == held - Decimal("10.00")  # released to income as collected
        await recon_ok(client)
        assert (await reverse(client, r.json()["data"]["id"])).status_code == 200
        assert -(await gl("1115", lid)) == held  # the reversal mirrors the release

        # a late fee recognised on collection waits in fee suspense until paid (current loan, installment due today)
        cur = await loan_due(client, 1, TODAY)
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(cur["id"])))).scalar_one()
            ctx = await svc.load_ctx(db, l, None)
            await svc.charge(ctx, 1, "FEE", Decimal("5.00"), TODAY, "Late fee (test)", "LATE_FEE")
            await svc.charge(ctx, 1, "FEE", Decimal("3.00"), TODAY, "Settlement fee (test)", "EARLY_SETTLEMENT_FEE")
            await db.commit()
        assert -(await gl("1125", cur["id"])) == Decimal("5.00")
        s = await servicing(client, cur["id"])
        assert (await pay(client, cur["id"], s["balances"]["total_due"])).status_code == 201
        assert await gl("1125", cur["id"]) == 0
        await recon_ok(client)
    finally:
        await client.put(f"{API}/accounting/recognition-policy", headers=acct, json={"accrual_suspension_dpd": None, "fee_recognition": {}})


@pytest.mark.asyncio
async def test_deferred_processing_fee_amortised(client: AsyncClient):
    acct = await auth(client, "acct")
    async with AsyncSessionLocal() as db:
        pl = (await db.execute(select(LoanProduct).where(LoanProduct.code == "PL"))).scalar_one()
        v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.product_id == pl.id,
                                                               LoanProductVersion.version_no == 1))).scalar_one()
        saved = v.fees
        v.fees = [{"code": "PROCESSING", "basis": "PERCENT", "value": "2", "currency": None, "timing": "DEDUCTED"}]
        await db.commit()
    r = await client.put(f"{API}/accounting/recognition-policy", headers=acct, json={"fee_recognition": {"PROCESSING": "DEFERRED"}})
    assert r.status_code == 200, r.text
    r = await client.put(f"{API}/accounting/recognition-policy", headers=acct, json={"fee_recognition": {"LATE_FEE": "DEFERRED"}})
    assert r.status_code == 422  # deferral is for fees charged at disbursement
    try:
        loan = await loan_due(client, 3, TODAY + timedelta(days=20))  # disbursed about 70 days ago, 12 months
        deferred = -(await gl("2110", loan["id"]))
        assert deferred == Decimal("24.00")  # 2 % of 1,200 credited to deferred fee income, not income
        async with AsyncSessionLocal() as db:
            out = await rec.amortise_fees(db, None, TODAY)
            await db.commit()
        left = -(await gl("2110", loan["id"]))
        assert Decimal("0") < left < deferred and "USD" in out
        async with AsyncSessionLocal() as db:
            await rec.amortise_fees(db, None, TODAY)  # same day again: nothing more
            await db.commit()
        assert -(await gl("2110", loan["id"])) == left
        await recon_ok(client)
    finally:
        await client.put(f"{API}/accounting/recognition-policy", headers=acct, json={"fee_recognition": {}})
        async with AsyncSessionLocal() as db:
            v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == v.id))).scalar_one()
            v.fees = saved
            await db.commit()


# ============================================================================ FR-ACC-010 bank reconciliation
@pytest.mark.asyncio
async def test_bank_statement_import_match_adjust_and_reconcile(client: AsyncClient):
    acct, owner = await auth(client, "acct"), await auth(client, "owner")
    loan = await loan_due(client, 1, TODAY + timedelta(days=15))
    ref = f"BNK-{uuid.uuid4().hex[:8]}"
    assert (await pay(client, loan["id"], "137.43", external_reference=ref)).status_code == 201
    start = TODAY - timedelta(days=2)
    opening = await gl("1010", before=start)
    closing = opening + Decimal("137.43") - Decimal("2.50")
    csv_text = (f"Date,Description,Reference,Amount\n{TODAY.isoformat()},Transfer from borrower,{ref},137.43\n"
                f"{TODAY.strftime('%d/%m/%Y')},Monthly service charge,,-2.50\n")
    body = {"account_code": "1010", "currency": "USD", "statement_ref": "ABA-001", "period_from": start.isoformat(),
            "period_to": TODAY.isoformat(), "opening_balance": str(opening), "closing_balance": str(closing + 1), "csv": csv_text}
    r = await client.post(f"{API}/accounting/bank-statements", json=body, headers=ik(acct))
    assert r.status_code == 422 and code(r) == "STATEMENT_UNBALANCED"
    body["closing_balance"] = str(closing)
    r = await client.post(f"{API}/accounting/bank-statements", json=body, headers=ik(acct))
    assert r.status_code == 201, r.text
    st = r.json()["data"]
    assert st["auto_matched"] == 1 and st["summary"]["open_statement_lines"] == 1
    r = await client.post(f"{API}/accounting/bank-statements", json=body, headers=ik(acct))
    assert r.status_code == 409 and code(r) == "STATEMENT_OVERLAP"

    d = (await client.get(f"{API}/accounting/bank-statements/{st['id']}", headers=acct)).json()["data"]
    paid, charge = d["lines"]
    assert paid["status"] == "MATCHED" and paid["match_method"] == "AUTO" and charge["status"] == "UNMATCHED"
    # unmatch and match by hand; a wrong total is refused
    assert (await client.post(f"{API}/accounting/bank-statement-lines/{paid['id']}/unmatch", headers=acct)).status_code == 200
    cands = (await client.get(f"{API}/accounting/bank-statements/{st['id']}/candidates", headers=acct)).json()["data"]
    target = next(c for c in cands if c["amount"] == "137.43" and c["journal_line_id"] == paid["matches"][0]["journal_line_id"])
    other = next(c for c in cands if c["journal_line_id"] != target["journal_line_id"])
    r = await client.post(f"{API}/accounting/bank-statement-lines/{paid['id']}/match", json={"journal_line_ids": [other["journal_line_id"]]}, headers=acct)
    assert r.status_code in (409, 422)
    r = await client.post(f"{API}/accounting/bank-statement-lines/{paid['id']}/match", json={"journal_line_ids": [target["journal_line_id"]]}, headers=acct)
    assert r.status_code == 200, r.text

    r = await client.post(f"{API}/accounting/bank-statements/{st['id']}/complete", headers=acct)
    assert r.status_code == 409 and code(r) == "RECONCILIATION_INCOMPLETE"
    r = await client.post(f"{API}/accounting/bank-statement-lines/{charge['id']}/adjustment", json={"account_code": "5200", "description": "Bank service charge"},
                          headers=acct)
    assert r.status_code == 201 and r.json()["data"]["status"] == "ADJUSTMENT_PENDING", r.text
    d = (await client.get(f"{API}/accounting/bank-statements/{st['id']}", headers=acct)).json()["data"]
    jid = d["lines"][1]["adjustment"]["id"]
    assert (await client.post(f"{API}/accounting/journals/{jid}/approve", json={}, headers=acct)).status_code in (403, 409)  # maker-checker
    assert (await client.post(f"{API}/accounting/journals/{jid}/approve", json={}, headers=owner)).status_code == 200
    d = (await client.get(f"{API}/accounting/bank-statements/{st['id']}", headers=acct)).json()["data"]
    assert d["lines"][1]["status"] == "ADJUSTED" and d["summary"]["difference"] == "0.00" and d["summary"]["can_complete"], d["summary"]
    r = await client.post(f"{API}/accounting/bank-statements/{st['id']}/complete", headers=acct)
    assert r.status_code == 200 and r.json()["data"]["status"] == "RECONCILED", r.text
    assert (await client.post(f"{API}/accounting/bank-statement-lines/{paid['id']}/unmatch", headers=acct)).status_code == 409


# ============================================================================ FR-AUTH-006 limits and delegation
@pytest.mark.asyncio
async def test_action_limits_and_time_bound_delegation(client: AsyncClient):
    owner, sysadmin, cs, bm = await auth(client, "owner"), await auth(client, "sysadmin"), await auth(client, "cashier"), await auth(client, "brmgr")
    bm_id, owner_id = await user_id("brmgr"), await user_id("owner")
    limits = {"approval_limit_usd": "3000", "approval_limit_khr": "12000000", "action_limits": {"REVERSAL": "10"}}
    assert (await client.put(f"{API}/approval-limits/{bm_id}", json=limits, headers=sysadmin)).status_code == 403
    assert (await client.put(f"{API}/approval-limits/{owner_id}", json=limits, headers=owner)).status_code == 403
    r = await client.put(f"{API}/approval-limits/{bm_id}", json=limits, headers=owner)
    assert r.status_code == 200 and r.json()["data"]["action_limits"] == {"REVERSAL": "10.00"}, r.text
    try:
        loan = await loan_due(client, 1, TODAY + timedelta(days=10))
        rep = (await pay(client, loan["id"], "50.00")).json()["data"]
        req = (await client.post(f"{API}/repayments/{rep['id']}/reversal-requests", json={"reason_code": "RETURNED", "reason": "Returned"},
                                 headers=cs)).json()["data"]
        r = await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(bm))
        assert r.status_code == 403 and code(r) == "APPROVAL_LIMIT_EXCEEDED"

        base = {"from_user_id": owner_id, "to_user_id": bm_id, "actions": ["REVERSAL"], "starts_on": TODAY.isoformat(), "reason": "Owner on leave"}
        r = await client.post(f"{API}/approval-delegations", json={**base, "ends_on": (TODAY + timedelta(days=120)).isoformat()}, headers=owner)
        assert r.status_code == 422
        r = await client.post(f"{API}/approval-delegations", json={**base, "to_user_id": owner_id, "from_user_id": bm_id,
                                                                   "ends_on": TODAY.isoformat()}, headers=owner)
        assert r.status_code == 403
        r = await client.post(f"{API}/approval-delegations", json={**base, "ends_on": (TODAY + timedelta(days=7)).isoformat()}, headers=owner)
        assert r.status_code == 201 and r.json()["data"]["status"] == "ACTIVE", r.text
        dl = r.json()["data"]
        r = await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(bm))
        assert r.status_code == 200, r.text  # the Owner's (unlimited) reversal authority, lent for the week
        r = await client.post(f"{API}/approval-delegations/{dl['id']}/revoke", json={"reason": "Owner is back"}, headers=owner)
        assert r.status_code == 200 and r.json()["data"]["status"] == "REVOKED"
        listed = (await client.get(f"{API}/approval-delegations", headers=owner)).json()["data"]
        assert any(x["id"] == dl["id"] and x["status"] == "REVOKED" for x in listed)
    finally:
        await client.put(f"{API}/approval-limits/{bm_id}", json={**limits, "action_limits": {}}, headers=owner)


# ============================================================================ FR-PAY-005 advance rule PREPAY_PRINCIPAL
@pytest.mark.asyncio
async def test_advance_payment_applied_to_principal_by_product_rule(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY)
    async with AsyncSessionLocal() as db:
        b = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == uuid.UUID(loan["id"])))).scalar_one()
        b.waterfall = {**b.waterfall, "advance": "PREPAY_PRINCIPAL", "prepay_option": "REDUCE_TERM"}
        await db.commit()
    s = await servicing(client, loan["id"])
    due, before = Decimal(s["balances"]["total_due"]), Decimal(s["balances"]["principal_outstanding"])
    inst1_principal = Decimal(s["schedule"][0]["principal"]) if "schedule" in s else None
    r = await pay(client, loan["id"], str(due + Decimal("300.00")))
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["advance"]["applied"] and data["advance"]["amount"] == "300.00"
    s = await servicing(client, loan["id"])
    assert s["balances"]["unapplied"] == "0.00"
    after = Decimal(s["balances"]["principal_outstanding"])
    if inst1_principal is not None:
        assert after == before - inst1_principal - Decimal("300.00")
    else:
        assert after < before - Decimal("300.00")
    x = await reverse(client, data["id"])
    assert x.status_code == 409 and code(x) == "SCHEDULE_CHANGED"
    await recon_ok(client)


# ============================================================================ FR-DSH-002 / FR-DSH-004
@pytest.mark.asyncio
async def test_officer_and_cashier_dashboards(client: AsyncClient):
    lo, cs, bm = await auth(client, "loanoff"), await auth(client, "cashier"), await auth(client, "brmgr")
    p = (await client.get(f"{API}/dashboard/summary", headers=lo)).json()["data"]["role_panel"]
    assert p["role"] == "LOANOFF"
    keys = {k["key"] for k in p["kpis"]}
    assert {"my_borrowers", "needs_documents", "awaiting_decision", "follow_ups", "loans_review"} <= keys
    assert all(k["definition"] for k in p["kpis"])
    p = (await client.get(f"{API}/dashboard/summary", headers=cs)).json()["data"]["role_panel"]
    assert p["role"] == "CASHIER"
    k = {x["key"]: x for x in p["kpis"]}
    assert Decimal(k["collected_today"]["value"]) > 0 and "not income" in k["collected_today"]["definition"]
    assert (await client.get(f"{API}/dashboard/summary", headers=bm)).json()["data"]["role_panel"] is None


@pytest.mark.asyncio
async def test_borrower_history_lists_loans_repayments_and_assessments(client: AsyncClient):
    """FR-BOR-011: the borrower history shows loans, repayments and credit assessments, not only field changes."""
    ow = await auth(client, "owner")
    async with AsyncSessionLocal() as db:
        loan = (await db.execute(select(Loan).where(Loan.status == "ACTIVE"))).scalars().first()
    assert loan is not None
    h = (await client.get(f"{API}/borrowers/{loan.borrower_id}/history", headers=ow)).json()["data"]
    assert any(l["id"] == str(loan.id) for l in h["loans"])
    assert all(r["account_no"] for r in h["repayments"])
    assert isinstance(h["assessments"], list) and "timeline" in h
