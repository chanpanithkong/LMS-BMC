"""Phase 9 acceptance tests: variable-rate repricing (FR-CALC-013), capitalisation in a restructuring (FR-RST-007),
tranche disbursement (FR-DISB-008) and refinancing execution (FR-RST-009)."""
from datetime import date, timedelta
from decimal import Decimal
import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.accounting import JournalEntry
from app.models.origination import Loan
from app.models.products import LoanProduct, LoanProductVersion
from tests.conftest import auth
from tests.test_origination import API, code, to_approval, to_assessment
from tests.test_phase8 import gl
from tests.test_servicing import TODAY, accepted_loan, active_loan, cashier_session, ik, pay, servicing
from tests.test_servicing_p5 import loan_due, recon_ok, set_extra

SKIP_COLS = {"id", "created_at", "updated_at", "version_no"}


async def own_version(loan_id: str, **changes) -> None:
    """Give one loan its own copy of its product version, so product changes in a test touch no other loan."""
    async with AsyncSessionLocal() as db:
        loan = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan_id)))).scalar_one()
        v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == loan.product_version_id))).scalar_one()
        # A separate retired product, so the copy is never the current version of a product other tests use.
        tp = LoanProduct(code=f"T9{uuid.uuid4().hex[:8].upper()}", name_en="Phase 9 test copy", product_type="PERSONAL", status="RETIRED")
        db.add(tp)
        await db.flush()
        data = {c.key: getattr(v, c.key) for c in LoanProductVersion.__table__.columns if c.key not in SKIP_COLS}
        data.update(product_id=tp.id, status="SUPERSEDED", version_no=1, change_summary="Test copy", **changes)
        nv = LoanProductVersion(**data)
        db.add(nv)
        await db.flush()
        loan.product_version_id = nv.id
        await db.commit()


async def journals(loan_id: str, source_type: str) -> list[JournalEntry]:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(JournalEntry).where(JournalEntry.loan_id == uuid.UUID(loan_id),
                                                            JournalEntry.source_type == source_type))).scalars().all()


async def versions(client, loan_id: str) -> list[dict]:
    r = await client.get(f"{API}/loans/{loan_id}/schedule-versions", headers=await auth(client, "loanoff"))
    assert r.status_code == 200, r.text
    return r.json()["data"]["versions"]


async def tranche(client, loan_id: str, amount: str, value_date: date = TODAY):
    lo, bm, cs = await auth(client, "loanoff"), await auth(client, "brmgr"), await auth(client, "cashier")
    r = await client.post(f"{API}/loans/{loan_id}/disbursements", json={"amount": amount, "method": "CASH", "value_date": value_date.isoformat()},
                          headers=ik(lo))
    if r.status_code != 201:
        return r
    d = r.json()["data"]
    assert (await client.post(f"{API}/disbursements/{d['id']}/authorise", json={}, headers=bm)).status_code == 200
    await cashier_session(client, cs)
    r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(cs))
    assert r.status_code == 200, r.text
    return r


# ============================================================================ FR-CALC-013 variable-rate repricing
@pytest.mark.asyncio
async def test_index_value_reprices_variable_loans_on_same_due_dates(client: AsyncClient):
    loan = await active_loan(client)
    ix = f"T9IX{uuid.uuid4().hex[:6].upper()}"
    await own_version(loan["id"], rate_type="VARIABLE", rate_index=ix, rate_margin=Decimal("3"), min_rate=Decimal("6"), max_rate=Decimal("36"))
    before = await servicing(client, loan["id"])
    ac, ow = await auth(client, "acct"), await auth(client, "owner")
    r = await client.post(f"{API}/rate-indexes", json={"code": ix, "name_en": "Test reference rate", "currency": "USD"}, headers=ac)
    assert r.status_code == 201, r.text
    idx = r.json()["data"]
    assert idx["active_loans"] == 1 and idx["products"] >= 1
    r = await client.post(f"{API}/rate-indexes/{idx['id']}/values", json={"effective_from": (TODAY - timedelta(days=1)).isoformat(), "value_pct": "12"},
                          headers=ac)
    assert r.status_code == 422 and code(r) == "RATE_CHANGE_NOT_PROSPECTIVE"
    r = await client.post(f"{API}/rate-indexes/{idx['id']}/values", json={"effective_from": TODAY.isoformat(), "value_pct": "12", "note": "Board"},
                          headers=ac)
    assert r.status_code == 201, r.text
    val = r.json()["data"]["values"][0]
    assert val["status"] == "PENDING_APPROVAL" and not val["can_decide"]
    p = (await client.get(f"{API}/rate-index-values/{val['id']}/preview", headers=ac)).json()["data"]
    assert [(x["account_no"], x["new_rate"]) for x in p["loans"]] == [(loan["account_no"], "15.0000")]
    r = await client.post(f"{API}/rate-index-values/{val['id']}/approve", json={}, headers=ac)
    assert r.status_code == 403  # the proposer cannot approve
    r = await client.post(f"{API}/rate-index-values/{val['id']}/approve", json={"comment": "OK"}, headers=ow)
    assert r.status_code == 200, r.text
    val = r.json()["data"]["values"][0]
    assert val["status"] == "APPLIED" and len(val["applied_summary"]["repriced"]) == 1, val
    assert val["applied_summary"]["repriced"][0]["to"] == "15.0000"
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(Loan.rate).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one() == Decimal("15")
    v = await versions(client, loan["id"])
    assert [x["version"] for x in v] == [1, 2]
    old, new = v[0]["installments"], v[1]["installments"]
    assert [i["due_date"] for i in new] == [i["due_date"] for i in old[-len(new):]]  # contractual due dates kept
    assert Decimal(new[0]["interest"]) < Decimal(old[-len(new)]["interest"])
    after = await servicing(client, loan["id"])
    assert after["balances"]["principal_outstanding"] == before["balances"]["principal_outstanding"]
    mods = (await client.get(f"{API}/loans/{loan['id']}/modifications", headers=await auth(client, "loanoff"))).json()["data"]
    rows = mods if isinstance(mods, list) else mods.get("modifications", mods.get("items", []))
    assert any(m["mod_type"] == "RATE_RESET" and m["status"] == "EXECUTED" for m in rows)
    # The same value again changes nothing.
    r = await client.post(f"{API}/rate-indexes/{idx['id']}/values", json={"effective_from": TODAY.isoformat(), "value_pct": "13"}, headers=ac)
    assert r.status_code == 409 and code(r) == "DUPLICATE_DATE"
    await recon_ok(client)


# ============================================================================ FR-RST-007 capitalisation
@pytest.mark.asyncio
async def test_capitalisation_gated_and_posted_in_restructure(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=45))
    before = await servicing(client, loan["id"])
    lo, ow = await auth(client, "loanoff"), await auth(client, "owner")
    body = {"mod_type": "RESTRUCTURE", "reason": "Business closed for repairs", "effective_date": TODAY.isoformat(),
            "new_installments": 18, "overdue_treatment": "CAPITALISE"}
    r = await client.post(f"{API}/loans/{loan['id']}/modifications", json=body, headers=lo)
    assert r.status_code == 422 and code(r) == "CAPITALISATION_NOT_VERIFIED"
    await set_extra("features", {"capitalisation": True})
    try:
        r = await client.post(f"{API}/loans/{loan['id']}/modifications", json={**body, "mod_type": "RESCHEDULE"}, headers=lo)
        assert r.status_code == 422 and code(r) == "VALIDATION_FAILED"
        r = await client.post(f"{API}/loans/{loan['id']}/modifications", json=body, headers=lo)
        assert r.status_code == 201, r.text
        m = r.json()["data"]
        cap = Decimal(m["comparison"]["after"]["interest_capitalised"])
        assert cap > 0
        r = await client.post(f"{API}/modifications/{m['id']}/approve", json={"comment": "Restructure approved"}, headers=ow)
        assert r.status_code == 200, r.text
        r = await client.post(f"{API}/modifications/{m['id']}/accept", json={"accepted_on": TODAY.isoformat(), "method": "WET_SIGNATURE"}, headers=lo)
        assert r.status_code == 200 and r.json()["data"]["status"] == "EXECUTED", r.text
        s = await servicing(client, loan["id"])
        assert Decimal(s["balances"]["principal_outstanding"]) == Decimal(before["balances"]["principal_outstanding"]) + cap
        assert s["balances"]["dpd"] == 0
        assert len(await journals(loan["id"], "CAPITALISATION")) == 1
        await recon_ok(client)
    finally:
        await set_extra("features", {"capitalisation": False})


# ============================================================================ FR-DISB-008 tranches
@pytest.mark.asyncio
async def test_tranches_reamortise_until_first_repayment(client: AsyncClient):
    loan = await accepted_loan(client)
    lo = await auth(client, "loanoff")
    r = await client.post(f"{API}/loans/{loan['id']}/disbursements", json={"amount": "500", "method": "CASH", "value_date": TODAY.isoformat()},
                          headers=ik(lo))
    assert r.status_code == 422 and code(r) == "PARTIAL_DISBURSEMENT_NOT_SUPPORTED"
    await own_version(loan["id"], disbursement={"tranches_allowed": True, "max_tranches": 3})
    chk = (await client.get(f"{API}/loans/{loan['id']}/disbursement-checks", headers=lo)).json()["data"]
    assert chk["tranches_supported"] and chk["max_tranches"] == 3 and chk["tranches_confirmed"] == 0
    r = await tranche(client, loan["id"], "1300")
    assert r.status_code == 409 and code(r) == "EXCEEDS_COMMITMENT"
    assert (await tranche(client, loan["id"], "500")).status_code == 200
    s = await servicing(client, loan["id"])
    assert s["loan"]["status"] == "ACTIVE" if "loan" in s else True
    assert s["balances"]["principal_outstanding"] == "500.00"
    first = await versions(client, loan["id"])
    assert len(first) == 1
    assert (await tranche(client, loan["id"], "400")).status_code == 200
    s = await servicing(client, loan["id"])
    assert s["balances"]["principal_outstanding"] == "900.00"
    v = await versions(client, loan["id"])
    assert [x["version"] for x in v] == [1, 2]
    assert [i["due_date"] for i in v[1]["installments"]] == [i["due_date"] for i in v[0]["installments"]]
    assert sum(Decimal(i["principal"]) for i in v[1]["installments"]) == Decimal("900.00")
    chk = (await client.get(f"{API}/loans/{loan['id']}/disbursement-checks", headers=lo)).json()["data"]
    assert chk["tranches_confirmed"] == 2 and chk["remaining"] == "300.00"
    r = await pay(client, loan["id"], "50.00")
    assert r.status_code == 201, r.text
    r = await tranche(client, loan["id"], "300")
    assert r.status_code == 409 and code(r) == "SCHEDULE_LOCKED", r.text
    await recon_ok(client)


# ============================================================================ FR-RST-009 refinancing
async def accept(client, loan_id: str):
    lo = await auth(client, "loanoff")
    r = await client.post(f"{API}/loans/{loan_id}/documents", json={"doc_type": "LOAN_AGREEMENT", "language": "EN"}, headers=lo)
    assert r.status_code == 201, r.text
    doc = r.json()["data"]
    r = await client.post(f"{API}/loans/{loan_id}/documents/{doc['id']}/execute", headers=lo,
                          data={"method": "ELECTRONIC", "signed_on": TODAY.isoformat(),
                                "signatories": json.dumps([{"name": "Borrower", "role": "BORROWER"}])})
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/loans/{loan_id}/accept-terms", headers=lo)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_refinancing_disbursement_settles_old_loan(client: AsyncClient):
    old = await active_loan(client, days_back=20)
    lo = await auth(client, "loanoff")
    full = (await client.get(f"{API}/loans/{old['id']}", headers=lo)).json()["data"]
    borrower_id = full.get("borrower_id") or full["borrower"]["id"]
    products = (await client.get(f"{API}/loan-products", headers=lo)).json()["data"]
    pl = next(p for p in products if p["code"] == "PL")
    body = {"borrower_id": borrower_id, "product_id": pl["id"], "amount": "2000", "term": 12, "purpose": "Refinance and expand the shop",
            "monthly_income": "800", "monthly_expenses": "300", "existing_installments": "110", "refinances_loan_id": old["id"]}
    r = await client.post(f"{API}/loan-applications", json=body, headers=lo)
    assert r.status_code == 409 and code(r) == "FEATURE_DISABLED", r.text
    await set_extra("features", {"refinancing": True})
    try:
        r = await client.post(f"{API}/loan-applications", json=body, headers=lo)
        assert r.status_code == 201, r.text
        app = r.json()["data"]
        r = await client.post(f"{API}/loan-applications", json=body, headers=lo)
        assert r.status_code == 409 and code(r) == "REFINANCE_TARGET_INVALID"  # one open application per loan
        detail = (await client.get(f"{API}/loan-applications/{app['id']}", headers=lo)).json()["data"]
        assert detail["refinances"]["account_no"] == old["account_no"]
        await to_assessment(client, app["id"])
        await to_approval(client, app["id"])
        r = await client.post(f"{API}/loan-applications/{app['id']}/decision", json={"decision": "APPROVE", "reason": "OK"},
                              headers=await auth(client, "credappr"))
        assert r.status_code == 200, r.text
        new_id = r.json()["data"]["loan_id"]
        await accept(client, new_id)
        r = await client.post(f"{API}/loans/{new_id}/disbursements", json={"amount": "1000", "method": "CASH", "value_date": TODAY.isoformat()},
                              headers=ik(lo))
        assert r.status_code == 422 and code(r) == "PARTIAL_DISBURSEMENT_NOT_SUPPORTED"
        r = await client.post(f"{API}/loans/{new_id}/disbursements", json={"amount": "2000", "method": "CASH", "value_date": TODAY.isoformat()},
                              headers=ik(lo))
        assert r.status_code == 201, r.text
        d = r.json()["data"]
        payoff = Decimal(d["payoff_amount"])
        assert payoff > Decimal("1200") and d["refinance_loan_id"] == old["id"]
        assert Decimal(d["net_amount"]) == Decimal("2000") - Decimal(d["fee_total"]) - payoff
        bm, cs = await auth(client, "brmgr"), await auth(client, "cashier")
        assert (await client.post(f"{API}/disbursements/{d['id']}/authorise", json={}, headers=bm)).status_code == 200
        await cashier_session(client, cs)
        r = await client.post(f"{API}/disbursements/{d['id']}/confirm", json={}, headers=ik(cs))
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["status"] == "CONFIRMED"
        async with AsyncSessionLocal() as db:
            o = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(old["id"])))).scalar_one()
            n = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(new_id)))).scalar_one()
            assert o.status == "CLOSED_EARLY_SETTLEMENT" and n.account_no in (o.status_reason or "")
            assert n.status == "ACTIVE"
        assert (await gl("2190", new_id)) + (await gl("2190", old["id"])) == Decimal("0.00")
        assert (await gl("2190", new_id)) == -Decimal(d["payoff_amount"])
        s = await servicing(client, old["id"])
        assert s["balances"]["principal_outstanding"] == "0.00"
        r = await client.post(f"{API}/disbursements/{d['id']}/reversal-request", json={"reason": "Wrong loan"}, headers=lo)
        assert r.status_code in (403, 409, 422), r.text
        await recon_ok(client)
    finally:
        await set_extra("features", {"refinancing": False})
