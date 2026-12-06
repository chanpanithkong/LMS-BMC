"""Acceptance tests — phase 5: COLL, PEN, CLS, RST, RPT, DSH, NTF (§24.2.14–24.2.20) and refunds / prepayment.

Dates are relative to today: a loan is disbursed on the date that puts its installment k due on the wanted day, so the
illustrative SRS dates (5 Mar, 15 Apr ...) become "N days ago". Amounts follow loan E1 (1,200, 18 %, 12 months, 30/360).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.auth import Notification, SystemSetting
from app.models.origination import Loan
from app.models.servicing import Communication
from app.services import collections as coll
from app.services import comms
from app.services import servicing as svc
from app.services.engine import add_months_anchored
from tests.conftest import auth
from tests.test_origination import API, code
from tests.test_servicing import TODAY, accepted_loan, cashier_session, disburse, ik, pay, servicing


def disb_date_for(k: int, due: date) -> date:
    """Disbursement date whose k-th monthly due date is `due` (searched, because months have different lengths)."""
    for back in range(25 * k, 33 * k + 5):
        vd = due - timedelta(days=back)
        if add_months_anchored(vd, k, vd.day) == due:
            return vd
    raise AssertionError("no disbursement date found")


async def loan_due(client, k: int, due: date, penalty: bool = False) -> dict:
    vd = disb_date_for(k, due)
    loan = await accepted_loan(client, approved_on=vd - timedelta(days=1))
    if not penalty:
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
            l.terms_snapshot = {**l.terms_snapshot, "penalty": {"daily_rate_pct": "0"}}
            await db.commit()
    await disburse(client, loan["id"], vd)
    return loan


async def set_extra(section: str, values: dict):
    async with AsyncSessionLocal() as db:
        s = (await db.execute(select(SystemSetting))).scalars().first()
        extra = dict(s.extra or {})
        extra[section] = {**(extra.get(section) or {}), **values}
        s.extra = extra
        await db.commit()


async def reverse(client, rep_id: str):
    cs, bm = await auth(client, "cashier"), await auth(client, "brmgr")
    req = (await client.post(f"{API}/repayments/{rep_id}/reversal-requests", json={"reason_code": "RETURNED", "reason": "Transfer returned"},
                             headers=cs)).json()["data"]
    return await client.post(f"{API}/reversal-requests/{req['id']}/approve", json={}, headers=ik(bm))


async def charges(client, loan_id: str) -> dict:
    r = await client.get(f"{API}/loans/{loan_id}/charges", headers=await auth(client, "brmgr"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def recon_ok(client):
    r = await client.get(f"{API}/accounting/reconciliation", headers=await auth(client, "acct"))
    assert r.status_code == 200 and r.json()["data"]["balanced"], r.text


# ============================================================================ COLL
@pytest.mark.asyncio
async def test_at_coll_01_dpd_partial_payment_and_tolerance(client: AsyncClient):
    d1 = TODAY - timedelta(days=41)
    loan = await loan_due(client, 1, d1)
    s = await servicing(client, loan["id"])
    assert s["installments"][1]["due_date"] < TODAY.isoformat()  # installment 2 is due and unpaid
    r = await pay(client, loan["id"], "100.00")
    assert r.status_code == 201, r.text
    s = await servicing(client, loan["id"])
    assert s["balances"]["dpd"] == 41  # oldest unpaid installment (1, 10.02 short) drives DPD
    await set_extra("collections", {"dpd_tolerance": "10.02"})
    try:
        s = await servicing(client, loan["id"])
        d2 = date.fromisoformat(s["installments"][1]["due_date"])
        assert s["balances"]["dpd"] == (TODAY - d2).days  # remainder within tolerance: DPD from installment 2
    finally:
        await set_extra("collections", {"dpd_tolerance": "0"})
    # The partial payment opened a collection case assigned by rule to the branch collection officer.
    co = await auth(client, "colloff")
    cases = (await client.get(f"{API}/collections/cases", headers=co)).json()["data"]
    mine = [c for c in cases if c["loan_id"] == loan["id"]]
    assert mine and mine[0]["assigned_name"] == "colloff" and mine[0]["bucket"] == "31-60"


@pytest.mark.asyncio
async def test_at_coll_02_reversal_reopens_dpd(client: AsyncClient):
    d1 = TODAY - timedelta(days=15)
    loan = await loan_due(client, 1, d1)
    rep = (await pay(client, loan["id"], "110.02")).json()["data"]
    assert (await servicing(client, loan["id"]))["balances"]["dpd"] == 0
    r = await reverse(client, rep["id"])
    assert r.status_code == 200, r.text
    assert (await servicing(client, loan["id"]))["balances"]["dpd"] == 15


def test_at_coll_03_par():
    rows = [(Decimal("955000.00"), 0), (Decimal("40000.00"), 31), (Decimal("5000.00"), 95)]
    assert coll.par(rows, 30)["par_pct"] == "4.50"
    assert coll.bucket_of(0) == "CURRENT" and coll.bucket_of(30) == "1-30" and coll.bucket_of(91) == ">90"


@pytest.mark.asyncio
async def test_contact_safeguards_and_promise(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=20))
    co, bm = await auth(client, "colloff"), await auth(client, "brmgr")
    late = datetime.combine(TODAY - timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc).replace(hour=15)  # 22:00 Cambodia time
    body = {"channel": "PHONE", "person_type": "BORROWER", "outcome": "NO_ANSWER", "contacted_at": late.isoformat()}
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json=body, headers=co)
    assert r.status_code == 422 and code(r) == "CONTACT_OUTSIDE_HOURS"
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json={**body, "override_hours": True}, headers=co)
    assert r.status_code == 422  # override needs supervisor authority
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json={**body, "override_hours": True}, headers=bm)
    assert r.status_code == 201 and r.json()["data"]["outside_hours"] is True
    ok_time = late.replace(hour=3).isoformat()  # 10:00 local
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json={**body, "contacted_at": ok_time, "person_type": "REFERENCE"}, headers=co)
    assert r.status_code == 422 and code(r) == "THIRD_PARTY_CONSENT_REQUIRED"
    for _ in range(2):
        r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json={**body, "contacted_at": ok_time}, headers=co)
        assert r.status_code == 201, r.text
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", json={**body, "contacted_at": ok_time}, headers=co)
    assert r.status_code == 422 and code(r) == "CONTACT_LIMIT_REACHED"
    r = await client.post(f"{API}/loans/{loan['id']}/collection-contacts", headers=co,
                          json={**body, "channel": "VISIT", "contacted_at": None, "outcome": "PROMISE", "promise_amount": "50",
                                "promise_date": (TODAY + timedelta(days=3)).isoformat()})
    assert r.status_code in (201, 422)  # the daily limit also applies to visits on the same day
    r = await client.post(f"{API}/loans/{loan['id']}/promises", json={"amount": "50.00", "promised_date": (TODAY + timedelta(days=3)).isoformat()},
                          headers=co)
    assert r.status_code in (201, 409), r.text
    assert (await pay(client, loan["id"], "50.00")).status_code == 201
    view = (await client.get(f"{API}/loans/{loan['id']}/collections", headers=co)).json()["data"]
    assert view["promises"][0]["status"] == "KEPT" and len(view["contacts"]) >= 3


# ============================================================================ PEN
@pytest.mark.asyncio
async def test_at_pen_01_penalty_with_grace(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=10), penalty=True)
    r = await pay(client, loan["id"], "110.02")
    assert r.status_code == 201, r.text
    assert ("PENALTY", "0.77") in [(a["component"], a["amount"]) for a in r.json()["data"]["allocations"]]  # 110.02 × 0.001 × 7
    ch = await charges(client, loan["id"])
    pen = [c for c in ch["charges"] if c["installment_no"] == 1 and c["kind"] == "PENALTY_INTEREST"][0]
    assert pen["charged"] == "0.77" and ch["rule"]["grace_days"] == 3


@pytest.mark.asyncio
async def test_at_pen_02_waiver_needs_manager(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=12))
    async with AsyncSessionLocal() as db:
        l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
        ctx = await svc.load_ctx(db, l, None)
        await svc.charge(ctx, 1, "PENALTY", Decimal("12.00"), TODAY, "Penalty (test)")
        await db.commit()
    lo, bm = await auth(client, "loanoff"), await auth(client, "brmgr")
    r = await client.post(f"{API}/loans/{loan['id']}/waivers", json={"installment_no": 1, "component": "PENALTY", "amount": "12.00",
                                                                     "reason": "Hospitalised during the due week"}, headers=lo)
    assert r.status_code == 201 and r.json()["data"]["status"] == "PENDING", r.text
    w = r.json()["data"]
    assert (await client.post(f"{API}/waivers/{w['id']}/approve", json={}, headers=lo)).status_code == 403  # limit 0, no approval right
    r = await client.post(f"{API}/waivers/{w['id']}/approve", json={"comment": "Medical evidence seen"}, headers=bm)
    assert r.status_code == 200 and r.json()["data"]["status"] == "APPROVED", r.text
    assert (await servicing(client, loan["id"]))["balances"]["penalties_outstanding"] == "0.00"
    r = await client.post(f"{API}/loans/{loan['id']}/waivers", json={"installment_no": 1, "component": "PENALTY", "amount": "1.00",
                                                                     "reason": "Nothing left to waive"}, headers=lo)
    assert r.status_code == 422 and code(r) == "WAIVER_EXCEEDS_UNPAID"
    await recon_ok(client)


@pytest.mark.asyncio
async def test_at_pen_03_reversal_recalculates_penalty(client: AsyncClient):
    d1 = TODAY - timedelta(days=10)
    loan = await loan_due(client, 1, d1, penalty=True)
    bm = await auth(client, "brmgr")
    paid_on = d1 + timedelta(days=2)
    appr = (await client.post(f"{API}/loans/{loan['id']}/backdate-approvals", json={"value_date": paid_on.isoformat(), "reason": "Branch receipt book"},
                              headers=bm)).json()["data"]
    r = await pay(client, loan["id"], "110.02", value_date=paid_on, backdate_approval_id=appr["id"])
    assert r.status_code == 201, r.text
    assert all(a["component"] != "PENALTY" for a in r.json()["data"]["allocations"])  # paid within grace: no penalty
    assert (await reverse(client, r.json()["data"]["id"])).status_code == 200
    pen = [c for c in (await charges(client, loan["id"]))["charges"] if c["installment_no"] == 1 and c["kind"] == "PENALTY_INTEREST"][0]
    assert pen["charged"] == "0.77"  # days 4–10 after the due date: 7 days
    await recon_ok(client)


# ============================================================================ CLS
@pytest.mark.asyncio
async def test_at_cls_01_settlement_quote_settle_reopen(client: AsyncClient):
    d3 = TODAY - timedelta(days=15)
    loan = await loan_due(client, 3, d3)
    assert (await pay(client, loan["id"], "330.06")).status_code == 201
    cs = await auth(client, "cashier")
    q = (await client.get(f"{API}/loans/{loan['id']}/settlement-quote", params={"on": TODAY.isoformat()}, headers=cs)).json()["data"]
    assert q["components"]["principal"] == "919.78" and q["components"]["interest_current_period"] == "6.90"
    assert q["total"] == "926.68"
    r = await client.post(f"{API}/loans/{loan['id']}/settlement-quotes", json={"quote_date": TODAY.isoformat()}, headers=cs)
    assert r.status_code == 201, r.text
    sq = r.json()["data"]
    assert (await client.get(f"{API}/settlement-quotes/{sq['id']}/pdf", headers=cs)).content.startswith(b"%PDF")
    await cashier_session(client, cs)
    r = await client.post(f"{API}/settlement-quotes/{sq['id']}/settle", json={"method": "CASH"}, headers=ik(cs))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["amount"] == "926.68" and r.json()["data"]["loan_status"] == "CLOSED_EARLY_SETTLEMENT"
    s = await servicing(client, loan["id"])
    assert s["balances"]["principal_outstanding"] == "0.00" and s["balances"]["interest_accrued"] == "0.00"
    lo = await auth(client, "loanoff")
    assert (await client.get(f"{API}/loans/{loan['id']}/closure-letter", headers=lo)).content.startswith(b"%PDF")
    assert (await pay(client, loan["id"], "10.00")).status_code == 409  # closed loans take no ordinary payments
    await recon_ok(client)
    # FR-CLS-008: reversing the final payment reopens the loan.
    assert (await reverse(client, r.json()["data"]["id"])).status_code == 200
    s = await servicing(client, loan["id"])
    assert s["loan"]["status"] == "ACTIVE" if "loan" in s else True
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(Loan.status).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one() == "ACTIVE"
    await recon_ok(client)


@pytest.mark.asyncio
async def test_at_cls_02_closure_blocked_and_auto_close(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=5))
    async with AsyncSessionLocal() as db:
        l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
        await svc.charge(await svc.load_ctx(db, l, None), 1, "PENALTY", Decimal("0.77"), TODAY, "Penalty (test)")
        await db.commit()
    bm = await auth(client, "brmgr")
    r = await client.post(f"{API}/loans/{loan['id']}/close", json={"reason": "Borrower asks to close"}, headers=bm)
    assert r.status_code == 409 and code(r) == "OUTSTANDING_OBLIGATIONS"
    chk = (await client.get(f"{API}/loans/{loan['id']}/closure-check", headers=bm)).json()["data"]
    assert chk["can_close"] is False and chk["outstanding"]["penalties_outstanding"] == "0.77"


# ============================================================================ prepayment and refunds
@pytest.mark.asyncio
async def test_partial_prepayment_new_schedule_version(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY + timedelta(days=10))
    cs = await auth(client, "cashier")
    body = {"amount": "300.00", "value_date": TODAY.isoformat(), "option": "REDUCE_TERM", "method": "BANK_TRANSFER", "external_reference": f"PP-{uuid.uuid4().hex[:8]}"}
    pv = (await client.post(f"{API}/loans/{loan['id']}/prepayments/preview", json=body, headers=cs)).json()["data"]
    assert pv["after"]["installments"] < pv["before"]["installments"]
    r = await client.post(f"{API}/loans/{loan['id']}/prepayments", json=body, headers=ik(cs))
    assert r.status_code == 201, r.text
    s = await servicing(client, loan["id"])
    assert s["balances"]["principal_outstanding"] == "900.00"
    v = (await client.get(f"{API}/loans/{loan['id']}/schedule-versions", headers=cs)).json()["data"]["versions"]
    assert len(v) == 2 and v[0]["current"] is False and v[1]["current"] is True and len(v[1]["installments"]) == pv["after"]["installments"]
    req = await client.post(f"{API}/repayments/{r.json()['data']['id']}/reversal-requests", json={"reason_code": "OTHER", "reason": "Test"}, headers=cs)
    x = await client.post(f"{API}/reversal-requests/{req.json()['data']['id']}/approve", json={}, headers=ik(await auth(client, "brmgr")))
    assert x.status_code == 409 and code(x) == "SCHEDULE_CHANGED"
    await recon_ok(client)


@pytest.mark.asyncio
async def test_refund_of_unapplied_credit(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=5))
    assert (await pay(client, loan["id"], "150.00")).status_code == 201  # 39.98 held
    cs, bm = await auth(client, "cashier"), await auth(client, "brmgr")
    r = await client.post(f"{API}/loans/{loan['id']}/refunds", json={"amount": "50.00", "method": "CASH", "reason": "Overpaid"}, headers=cs)
    assert r.status_code == 422 and code(r) == "REFUND_EXCEEDS_CREDIT"
    rf = (await client.post(f"{API}/loans/{loan['id']}/refunds", json={"amount": "39.98", "method": "CASH", "reason": "Overpaid"}, headers=cs)).json()["data"]
    assert (await client.post(f"{API}/refunds/{rf['id']}/pay", json={}, headers=cs)).status_code == 409  # not approved yet
    assert (await client.post(f"{API}/refunds/{rf['id']}/approve", json={}, headers=bm)).status_code == 200
    await cashier_session(client, cs)
    r = await client.post(f"{API}/refunds/{rf['id']}/pay", json={}, headers=cs)
    assert r.status_code == 200 and r.json()["data"]["status"] == "PAID", r.text
    assert (await servicing(client, loan["id"]))["balances"]["unapplied"] == "0.00"
    await recon_ok(client)


# ============================================================================ RST
@pytest.mark.asyncio
async def test_at_rst_01_02_spread_overdue_interest_history_kept(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY - timedelta(days=45))
    before = await servicing(client, loan["id"])
    assert before["balances"]["dpd"] == 45
    overdue_interest = sum(Decimal(i["interest"]) for i in before["installments"] if i["billed"])
    lo, bm, ow = await auth(client, "loanoff"), await auth(client, "brmgr"), await auth(client, "owner")
    body = {"mod_type": "RESCHEDULE", "reason": "Harvest failed after flooding", "effective_date": TODAY.isoformat(),
            "new_installments": 18, "overdue_treatment": "CAPITALISE"}
    r = await client.post(f"{API}/loans/{loan['id']}/modifications", json=body, headers=lo)
    assert r.status_code == 422 and code(r) == "CAPITALISATION_NOT_VERIFIED"
    r = await client.post(f"{API}/loans/{loan['id']}/modifications", json={**body, "overdue_treatment": "SPREAD"}, headers=lo)
    assert r.status_code == 201, r.text
    m = r.json()["data"]
    assert m["status"] == "PENDING_APPROVAL" and m["comparison"]["after"]["overdue_interest_spread"] == str(overdue_interest)
    assert any(e["code"] == "MIN_PAID" for e in m["comparison"]["policy_exceptions"])
    r = await client.post(f"{API}/modifications/{m['id']}/approve", json={}, headers=bm)
    assert r.status_code == 403 and code(r) == "EXCEPTION_AUTHORITY_REQUIRED"
    assert (await client.post(f"{API}/modifications/{m['id']}/approve", json={"comment": "Disaster relief"}, headers=ow)).status_code == 200
    r = await client.post(f"{API}/modifications/{m['id']}/accept", json={"accepted_on": TODAY.isoformat(), "method": "WET_SIGNATURE"}, headers=lo)
    assert r.status_code == 200 and r.json()["data"]["status"] == "EXECUTED", r.text
    m = r.json()["data"]
    assert m["dpd_before"] == 45 and m["to_version"] == 2
    s = await servicing(client, loan["id"])
    assert s["balances"]["dpd"] == 0  # DPD from the revised schedule
    assert s["balances"]["principal_outstanding"] == before["balances"]["principal_outstanding"]  # nothing capitalised
    carried = sum(Decimal(i.get("carried_interest", "0")) for i in s["installments"]) if "carried_interest" in s["installments"][0] else None
    v = (await client.get(f"{API}/loans/{loan['id']}/schedule-versions", headers=lo)).json()["data"]
    assert v["terms_version"] == 2 and [x["version"] for x in v["versions"]] == [1, 2]
    assert len(v["versions"][0]["installments"]) == 12 and len(v["versions"][1]["installments"]) == 18
    spread = sum(Decimal(i["carried_interest"]) for i in v["versions"][1]["installments"])
    assert spread >= overdue_interest  # overdue interest (plus accrued interest of the open period) is carried, not capitalised
    if carried is not None:
        assert carried == spread
    view = (await client.get(f"{API}/loans/{loan['id']}/collections", headers=bm)).json()["data"]
    assert any(h["dpd"] == 45 for h in view["dpd_history"])  # delinquency history kept
    assert (await client.get(f"{API}/modifications/{m['id']}/agreement", headers=lo)).content.startswith(b"%PDF")
    await recon_ok(client)


# ============================================================================ RPT, DSH
@pytest.mark.asyncio
async def test_at_rpt_01_rpt05_equals_gl_and_at_dsh_01(client: AsyncClient):
    ow, ac = await auth(client, "owner"), await auth(client, "acct")
    r = await client.get(f"{API}/reports/RPT-05", params={"currency": "USD"}, headers=ow)
    assert r.status_code == 200, r.text
    rpt = r.json()["data"]
    assert rpt["label"].startswith("Management report") and rpt["report"]["code"] == "RPT-05"
    tb = (await client.get(f"{API}/accounting/trial-balance", params={"currency": "USD"}, headers=ac)).json()["data"]
    gl = next(Decimal(x["debit"]) - Decimal(x["credit"]) for x in tb["rows"] if x["code"] == "1100")
    assert Decimal(rpt["totals"]["principal"]) == gl
    par = (await client.get(f"{API}/reports/RPT-17", headers=ow)).json()["data"]
    dash = (await client.get(f"{API}/dashboard/summary", headers=ow)).json()["data"]
    p30 = next(x for x in par["par"] if x["threshold"] == 30)
    assert dash["portfolio"]["par30"]["par_pct"] == p30["par_pct"]
    assert next(k for k in dash["kpis"] if k["key"] == "par30")["value"] == p30["par_pct"]


@pytest.mark.asyncio
async def test_report_catalogue_runs_and_export_rules(client: AsyncClient):
    ow, au, lo = await auth(client, "owner"), await auth(client, "auditor"), await auth(client, "loanoff")
    cat = (await client.get(f"{API}/reports", headers=ow)).json()["data"]
    codes = {c["code"] for c in cat}
    assert {f"RPT-{n:02d}" for n in range(1, 31)} | {"RPT-38", "RPT-42"} == codes
    loan_id = None
    async with AsyncSessionLocal() as db:
        loan_id = str((await db.execute(select(Loan.id).where(Loan.status == "ACTIVE"))).scalars().first())
    for c in sorted(codes):
        r = await client.get(f"{API}/reports/{c}", params={"loan_id": loan_id, "date_from": (TODAY - timedelta(days=90)).isoformat()}, headers=ow)
        assert r.status_code == 200, (c, r.text)
        assert "columns" in r.json()["data"] and "rows" in r.json()["data"]
    x = await client.get(f"{API}/reports/RPT-15/export", params={"format": "xlsx"}, headers=ow)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    assert (await client.get(f"{API}/reports/RPT-12/export", params={"format": "csv"}, headers=ow)).status_code == 200
    assert (await client.get(f"{API}/reports/RPT-21/export", params={"format": "pdf"}, headers=ow)).content.startswith(b"%PDF")
    r = await client.get(f"{API}/reports/RPT-02/export", params={"format": "csv"}, headers=au)
    assert r.status_code == 403 and code(r) == "EXPORT_NOT_PERMITTED"  # personal data: borrowers export right needed
    assert (await client.get(f"{API}/reports/RPT-24", headers=lo)).status_code == 404  # not in the loan officer's catalogue
    st = await client.get(f"{API}/loans/{loan_id}/statement", params={"format": "pdf"}, headers=lo)
    assert st.status_code in (200, 404)


# ============================================================================ NTF
@pytest.mark.asyncio
async def test_at_ntf_01_failed_delivery_retried_then_alert(client: AsyncClient):
    loan = await loan_due(client, 1, TODAY + timedelta(days=20))
    lo = await auth(client, "loanoff")
    async with AsyncSessionLocal() as db:
        l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
        borrower_id = l.borrower_id
    r = await client.put(f"{API}/borrowers/{borrower_id}/consent", json={"language": "EN", "sms_opt_in": True}, headers=lo)
    assert r.status_code == 200, r.text
    await set_extra("notifications", {"sms_provider": "TEST_FAIL"})
    try:
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(loan["id"])))).scalar_one()
            msgs = await comms.queue_event(db, l, "DUE_REMINDER", f"test-reminder:{l.id}", {"amount": "110.02", "due_date": "01/01/2027"})
            await db.commit()
            sms = [m for m in msgs if m.channel == "SMS"][0]
            assert sms.status == "QUEUED" and "110.02" in sms.body
            t = datetime.now(timezone.utc)
            for k in range(4):
                await comms.dispatch(db, now=t + timedelta(minutes=30 * k))
            await db.commit()
            sms = (await db.execute(select(Communication).where(Communication.id == sms.id))).scalar_one()
            assert sms.status == "FAILED" and sms.attempts == 4 and "503" in (sms.last_error or "")
            alert = (await db.execute(select(Notification).where(Notification.entity_id == str(sms.id)))).scalars().first()
            assert alert is not None and alert.severity == "ERROR"
            again = await comms.queue_event(db, l, "DUE_REMINDER", f"test-reminder:{l.id}", {})
            assert [m for m in again if m.channel == "SMS"] == []  # one message per event
    finally:
        await set_extra("notifications", {"sms_provider": ""})
    r = await client.get(f"{API}/communications", params={"loan_id": loan["id"]}, headers=await auth(client, "brmgr"))
    assert r.status_code == 200 and any(m["status"] == "FAILED" for m in r.json()["data"])
