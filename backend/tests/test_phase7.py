"""Phase 7 acceptance tests: write-off and recovery (WF-15, RPT-30), backlog hardening, pawn lending (§6.23, AT-PWN-01,
AT-PWN-101..106), payment gateway, borrower self-service portal."""
from datetime import timedelta
from decimal import Decimal
import uuid

import pytest
from httpx import AsyncClient

from tests.conftest import auth
from tests.test_origination import API, code
from tests.test_servicing import TODAY, ik, pay, servicing
from tests.test_servicing_p5 import loan_due, recon_ok, reverse


# ============================================================================ WF-15 write-off and recovery
@pytest.mark.asyncio
async def test_write_off_needs_owner_then_recovery_and_reversal(client: AsyncClient):
    acct, owner, lo = await auth(client, "acct"), await auth(client, "owner"), await auth(client, "loanoff")
    loan = await loan_due(client, 1, TODAY - timedelta(days=41))
    lid = loan["id"]

    chk = (await client.get(f"{API}/loans/{lid}/write-off", headers=acct)).json()["data"]
    assert chk["dpd"] == 41 and chk["threshold_days"] == 360 and not chk["meets_criteria"] and chk["can_propose"]
    assert chk["collection_history"]["contacts"] == 0
    total = Decimal(chk["outstanding"]["total"])
    assert total > Decimal("1200")

    assert (await client.post(f"{API}/loans/{lid}/write-offs", json={"reason": "Borrower left the province, no assets"}, headers=lo)).status_code == 403
    r = await client.post(f"{API}/loans/{lid}/write-offs", json={"reason": "Borrower left the province, no assets"}, headers=acct)
    assert r.status_code == 201, r.text
    wo = r.json()["data"]
    assert wo["status"] == "PENDING_APPROVAL" and wo["below_threshold"] and wo["method"] == "ALLOWANCE"
    r = await client.post(f"{API}/loans/{lid}/write-offs", json={"reason": "Second proposal for the same loan"}, headers=acct)
    assert r.status_code == 409 and code(r) == "WRITE_OFF_PENDING"

    # the accountant cannot approve; the Owner needs an Idempotency-Key (financial command)
    assert (await client.post(f"{API}/write-offs/{wo['id']}/approve", json={}, headers=ik(acct))).status_code == 403
    r = await client.post(f"{API}/write-offs/{wo['id']}/approve", json={}, headers=owner)
    assert r.status_code == 422 and code(r) == "IDEMPOTENCY_KEY_REQUIRED"
    r = await client.post(f"{API}/write-offs/{wo['id']}/approve", json={"comment": "Approved per policy"}, headers=ik(owner))
    assert r.status_code == 200, r.text
    wo = r.json()["data"]
    assert wo["status"] == "EXECUTED" and Decimal(wo["total"]) >= total

    s = await servicing(client, lid)
    assert s["loan"]["status"] == "WRITTEN_OFF" if "loan" in s else True
    assert s["balances"]["principal_outstanding"] == "0.00" and s["balances"]["interest_due"] == "0.00"
    await recon_ok(client)  # receivables, memo 9000/9010 and the cache all agree

    # ordinary repayments are refused; the cash is a recovery
    r = await pay(client, lid, "10.00")
    assert r.status_code == 409
    r = await client.post(f"{API}/loans/{lid}/recoveries", headers=ik(acct), json={
        "amount": "120.00", "method": "BANK_TRANSFER", "external_reference": f"RCV-{uuid.uuid4().hex[:8]}"})
    assert r.status_code == 201, r.text
    rec = r.json()["data"]
    assert Decimal(rec["written_off_remaining"]) == Decimal(wo["total"]) - Decimal("120.00") and rec["recovered"] == "120.00"
    await recon_ok(client)

    rpt = (await client.get(f"{API}/reports/RPT-30", params={"date_from": (TODAY - timedelta(days=1)).isoformat()}, headers=owner)).json()["data"]
    mine = [x for x in rpt["rows"] if x["_loan_id"] == lid]
    assert {x["kind"] for x in mine} == {"Write-off", "Recovery"}
    assert next(x for x in mine if x["kind"] == "Recovery")["recovered"] == "120.00"

    # a wrong recovery is reversed through the normal reversal request (second user)
    r = await reverse(client, rec["id"])
    assert r.status_code == 200, r.text
    st = (await client.get(f"{API}/loans/{lid}/write-off", headers=acct)).json()["data"]
    assert st["recovered"] == "0.00" and Decimal(st["written_off"]) == Decimal(wo["total"])
    assert not st["can_propose"] and st["loan_status"] == "WRITTEN_OFF"
    await recon_ok(client)


@pytest.mark.asyncio
async def test_write_off_rejected_and_cancelled(client: AsyncClient):
    acct, owner = await auth(client, "acct"), await auth(client, "owner")
    loan = await loan_due(client, 1, TODAY - timedelta(days=20))
    wo = (await client.post(f"{API}/loans/{loan['id']}/write-offs", json={"reason": "Test proposal to be rejected"}, headers=acct)).json()["data"]
    r = await client.post(f"{API}/write-offs/{wo['id']}/reject", json={"reason": "Keep collecting"}, headers=owner)
    assert r.status_code == 200 and r.json()["data"]["status"] == "REJECTED"
    assert (await client.post(f"{API}/write-offs/{wo['id']}/approve", json={}, headers=ik(owner))).status_code == 409
    wo = (await client.post(f"{API}/loans/{loan['id']}/write-offs", json={"reason": "Test proposal to be withdrawn"}, headers=acct)).json()["data"]
    r = await client.post(f"{API}/write-offs/{wo['id']}/cancel", json={"reason": "Borrower paid"}, headers=acct)
    assert r.status_code == 200 and r.json()["data"]["status"] == "CANCELLED"
    lst = (await client.get(f"{API}/write-offs", headers=owner)).json()["data"]
    assert any(x["id"] == wo["id"] for x in lst)


# ============================================================================ phase 6 backlog
@pytest.mark.asyncio
async def test_scheduled_end_of_day(monkeypatch):
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal
    from app.services import eod, scheduler

    s = get_settings()
    tz = ZoneInfo(s.TZ)
    assert scheduler.target_date(datetime(2026, 12, 6, 23, 31, tzinfo=tz), "23:30") == date(2026, 12, 6)
    assert scheduler.target_date(datetime(2026, 12, 6, 9, 0, tzinfo=tz), "23:30") == date(2026, 12, 5)
    async with AsyncSessionLocal() as db:
        assert await scheduler.scheduled_eod(db) is None  # disabled by default
    monkeypatch.setattr(s, "EOD_SCHEDULE_ENABLED", True)
    monkeypatch.setattr(s, "EOD_SCHEDULE_TIME", "00:00")  # any time of day is past midnight: target = today
    async with AsyncSessionLocal() as db:
        res = await scheduler.scheduled_eod(db)
        assert res is None or res["status"] == "COMPLETED", res
        assert await eod.last_completed(db) >= date.today()
        assert await scheduler.scheduled_eod(db) is None  # idempotent: nothing left to run


@pytest.mark.asyncio
async def test_retention_disposal(client: AsyncClient):
    from datetime import date

    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.models.documents import Document
    from tests.test_origination import new_borrower, upload

    lo, owner = await auth(client, "loanoff"), await auth(client, "owner")
    b = await new_borrower(client, lo)
    await upload(client, lo, b["id"], "ID")
    await upload(client, lo, b["id"], "INCOME")
    async with AsyncSessionLocal() as db:
        docs = (await db.execute(select(Document).where(Document.entity_id == uuid.UUID(b["id"])))).scalars().all()
        for d in docs:
            d.retention_until = date.today() - timedelta(days=1)
        docs[1].legal_hold = True
        await db.commit()
        due_id, held_id = str(docs[0].id), str(docs[1].id)
    assert (await client.get(f"{API}/retention/documents", headers=lo)).status_code == 403
    due = (await client.get(f"{API}/retention/documents", headers=owner)).json()["data"]
    ids = {x["id"] for x in due}
    assert due_id in ids and held_id not in ids  # legal hold stops disposal
    r = await client.post(f"{API}/retention/dispose", json={"document_ids": [due_id, held_id], "reason": "Retention period ended"},
                          headers=owner)
    assert r.status_code == 200, r.text
    out = r.json()["data"]
    assert out["disposed"] == [due_id] and out["skipped"][0]["reason"] == "NOT_DUE"
    r = await client.post(f"{API}/documents/{due_id}/link", headers=owner)
    assert r.status_code == 410 and code(r) == "DOCUMENT_DISPOSED"
    d = (await client.get(f"{API}/documents/{due_id}", headers=owner)).json()["data"]
    assert d["disposed_at"] == date.today().isoformat()


@pytest.mark.asyncio
async def test_refresh_cookie_only_and_shared_rate_limit(client: AsyncClient, monkeypatch):
    from app.core import hardening
    from app.core.config import get_settings
    from app.core.exceptions import AppException
    from tests.conftest import DEMO_PASSWORDS

    s = get_settings()
    monkeypatch.setattr(s, "REFRESH_TOKEN_IN_BODY", False)
    r = await client.post(f"{API}/auth/login", json={"username": "loanoff", "password": DEMO_PASSWORDS["loanoff"]})
    assert r.status_code == 200 and "refresh_token" not in r.json()["data"]
    cookie = r.headers.get("set-cookie", "")
    assert "refresh_token=" in cookie and "HttpOnly" in cookie and "Path=/api/v1/auth" in cookie and "samesite=strict" in cookie.lower()
    token = cookie.split("refresh_token=")[1].split(";")[0]
    r = await client.post(f"{API}/auth/refresh", cookies={"refresh_token": token})
    assert r.status_code == 200 and r.json()["data"]["access_token"] and "refresh_token" not in r.json()["data"]

    monkeypatch.setattr(s, "RATE_LIMIT_BACKEND", "database")
    key = f"test:{uuid.uuid4().hex}"
    for _ in range(3):
        await hardening.hit_async(key, 3, 60)
    with pytest.raises(AppException) as e:
        await hardening.hit_async(key, 3, 60)
    assert e.value.status_code == 429


# ============================================================================ PWN (§6.23, AT-PWN-01, AT-PWN-101..106)
async def _pawn_setup(client, enable: bool = True):
    from tests.test_servicing import cashier_session
    owner = await auth(client, "owner")
    r = await client.put(f"{API}/feature-modules", json={"features": {"pawn": enable}}, headers=owner)
    assert r.status_code == 200, r.text
    await cashier_session(client, await auth(client, "cashier"))


async def _pledger(client, id_number: str) -> dict:
    from tests.test_origination import ADDRESS
    lo = await auth(client, "loanoff")
    n = uuid.uuid4().int % 10**5
    r = await client.post(f"{API}/borrowers", headers=lo, json={
        "borrower_type": "INDIVIDUAL", "name_en": f"Pawn Customer {n}", "name_km": "អ្នកបញ្ចាំ", "phone": f"0179{n:05d}",
        "id_type": "NATIONAL_ID", "id_number": id_number, "date_of_birth": "1980-05-05", "address": ADDRESS})
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def _staff_id(client, h, username: str) -> str:
    staff = (await client.get(f"{API}/pawn/staff", headers=h)).json()["data"]
    return next(s["id"] for s in staff if s["username"] == username)


async def _valued(client, borrower_id: str, value: str = "400.00") -> dict:
    cl, bm = await auth(client, "cltoff"), await auth(client, "brmgr")
    r = await client.post(f"{API}/pawn/inspections", headers=cl, json={"borrower_id": borrower_id, "items": [
        {"category": "JEWELLERY", "description": "Gold necklace", "weight_g": "12.5", "purity": "18K", "condition": "Good, clasp worn",
         "proposed_value": "450.00"}]})
    assert r.status_code == 201, r.text
    insp = r.json()["data"]
    assert (await client.post(f"{API}/pawn/inspections/{insp['id']}/valuation", headers=cl,
                              json={"values": {insp["items"][0]["asset_id"]: value}})).status_code == 403  # inspector cannot value
    r = await client.post(f"{API}/pawn/inspections/{insp['id']}/valuation", headers=bm, json={"values": {insp["items"][0]["asset_id"]: value}})
    assert r.status_code == 200 and r.json()["data"]["status"] == "VALUED", r.text
    return r.json()["data"]


async def _ticket(client, insp_id: str, amount: str, seal: str, **kw):
    cs = await auth(client, "cashier")
    body = {"inspection_id": insp_id, "amount": amount, "term_months": 1, "seal_no": seal, "vault_location": "Vault A / shelf 2",
            "second_custodian_id": await _staff_id(client, cs, "brmgr"), "method": "CASH", **kw}
    return await client.post(f"{API}/pawn/tickets", json=body, headers=ik(cs))


@pytest.mark.asyncio
async def test_pawn_module_off_by_default_ticket_and_at_pwn_01_redemption(client: AsyncClient):
    await _pawn_setup(client, enable=False)
    cl = await auth(client, "cltoff")
    b = await _pledger(client, f"PW{uuid.uuid4().int % 10**8:08d}")
    r = await client.post(f"{API}/pawn/inspections", headers=cl, json={"borrower_id": b["id"], "items": [
        {"category": "JEWELLERY", "description": "Ring", "condition": "Good", "proposed_value": "100"}]})
    assert r.status_code == 409 and code(r) == "MODULE_DISABLED"
    await _pawn_setup(client)

    id_no = f"PX{uuid.uuid4().int % 10**8:08d}"
    b = await _pledger(client, id_no)
    insp = await _valued(client, b["id"])
    seal = f"S-{uuid.uuid4().hex[:6]}"
    r = await _ticket(client, insp["id"], "300.00", seal)  # 70 % of 400 = 280
    assert r.status_code == 422 and code(r) == "LTV_EXCEEDED"
    cs = await auth(client, "cashier")
    r = await client.post(f"{API}/pawn/tickets", headers=ik(cs), json={
        "inspection_id": insp["id"], "amount": "250.00", "term_months": 1, "seal_no": seal, "vault_location": "Vault A",
        "second_custodian_id": await _staff_id(client, cs, "brmgr") if False else (await client.get(f"{API}/auth/me", headers=cs)).json()["data"]["id"]})
    assert r.status_code == 409 and code(r) == "DUAL_CONTROL_REQUIRED"
    r = await _ticket(client, insp["id"], "250.00", seal, authorised_persons=[
        {"name": "Spouse", "relationship": "Spouse", "id_number": "AUTH-0099"}])
    assert r.status_code == 201, r.text
    t = r.json()["data"]
    assert t["status"] == "ACTIVE" and t["loan_status"] == "ACTIVE" and t["items"][0]["status"] == "IN_CUSTODY"
    assert t["seal_no"] == seal.upper() and t["owing"] == "250.00"
    insp2 = await _valued(client, b["id"])
    r = await _ticket(client, insp2["id"], "100.00", seal)
    assert r.status_code == 409 and code(r) == "SEAL_NOT_UNIQUE"
    for lang in ("en", "km"):
        pdf = await client.get(f"{API}/pawn/tickets/{t['id']}/ticket.pdf", params={"lang": lang}, headers=cs)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    mv = (await client.get(f"{API}/pawn/tickets/{t['id']}/movements", headers=cs)).json()["data"]
    assert mv[0]["movement"] == "IN" and "brmgr" in mv[0]["responsible"]

    q = (await client.get(f"{API}/pawn/tickets/{t['id']}/redemption-quote", headers=cs)).json()["data"]
    total = Decimal(q["total"])
    second = await _staff_id(client, cs, "brmgr")
    base = {"redeemer_name": "Someone", "redeemer_id_number": "WRONG-1234", "acknowledged": True, "second_custodian_id": second,
            "payment": {"amount": str(total), "method": "CASH"}}
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/redeem", json=base, headers=ik(cs))
    assert r.status_code == 403 and code(r) == "IDENTITY_MISMATCH"
    # AT-PWN-01: 5.00 still owed -> release rejected, nothing recorded
    short = {**base, "redeemer_name": "Spouse", "redeemer_id_number": "AUTH-0099", "payment": {"amount": str(total - 5), "method": "CASH"}}
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/redeem", json=short, headers=ik(cs))
    assert r.status_code == 409 and code(r) == "OUTSTANDING_BALANCE" and r.json()["error"]["details"]["owing"] == "5.00"
    assert (await client.get(f"{API}/pawn/tickets/{t['id']}", headers=cs)).json()["data"]["items"][0]["status"] == "IN_CUSTODY"
    full = {**short, "redeemer_name": b["name_en"], "redeemer_id_number": id_no, "payment": {"amount": str(total), "method": "CASH"}}
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/redeem", json=full, headers=ik(cs))
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["status"] == "REDEEMED" and d["items"][0]["status"] == "RELEASED" and d["redemption"]["as"] == "PLEDGER"
    assert d["loan_status"].startswith("CLOSED")
    await recon_ok(client)


@pytest.mark.asyncio
async def test_pawn_extension_unredeemed_process_vault_count(client: AsyncClient):
    from datetime import date

    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.models.pawn import PawnTicket
    from tests.test_servicing_p5 import set_extra

    await _pawn_setup(client)
    cs, cl, bm = await auth(client, "cashier"), await auth(client, "cltoff"), await auth(client, "brmgr")
    b = await _pledger(client, f"PE{uuid.uuid4().int % 10**8:08d}")
    insp = await _valued(client, b["id"])
    t = (await _ticket(client, insp["id"], "250.00", f"E-{uuid.uuid4().hex[:6]}")).json()["data"]

    # AT-PWN-104 extension on payment of interest to date and the extension fee (1 % of principal)
    q = (await client.get(f"{API}/pawn/tickets/{t['id']}/extension-quote", params={"months": 1}, headers=cs)).json()["data"]
    assert q["extension_fee"] == "2.50" and q["max_extensions"] == 3
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/extend", json={"months": 1, "method": "CASH", "expected_total": "1.00"}, headers=ik(cs))
    assert r.status_code == 409 and code(r) == "QUOTE_OUTDATED"
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/extend", json={"months": 1, "method": "CASH", "expected_total": q["total"]}, headers=ik(cs))
    assert r.status_code == 200, r.text
    t2 = r.json()["data"]
    assert t2["extensions"] == 1 and t2["maturity_date"] == q["new_maturity"] and t2["maturity_date"] > t["maturity_date"]
    assert t2["owing"] == "250.00"
    await recon_ok(client)

    # AT-PWN-105 unredeemed: notice only after maturity + grace; disposal needs the legal process, the holding period, approval
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/notice", json={"channel": "LETTER"}, headers=bm)
    assert r.status_code == 409 and code(r) == "GRACE_NOT_OVER"
    async with AsyncSessionLocal() as db:
        tk = (await db.execute(select(PawnTicket).where(PawnTicket.id == uuid.UUID(t["id"])))).scalar_one()
        tk.maturity_date = date.today() - timedelta(days=40)
        await db.commit()
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/notice", json={"channel": "LETTER"}, headers=bm)
    assert r.status_code == 200 and r.json()["data"]["status"] == "NOTICE_SENT", r.text
    r = await client.post(f"{API}/pawn/tickets/{t['id']}/dispose", json={"reason": "Not redeemed after notice"}, headers=cl)
    assert r.status_code == 409 and code(r) == "LEGAL_PROCESS_NOT_VERIFIED"
    await set_extra("pawn", {"legal_process_verified": True})
    try:
        r = await client.post(f"{API}/pawn/tickets/{t['id']}/dispose", json={"reason": "Not redeemed after notice"}, headers=cl)
        assert r.status_code == 409 and code(r) == "HOLDING_PERIOD"
        async with AsyncSessionLocal() as db:
            tk = (await db.execute(select(PawnTicket).where(PawnTicket.id == uuid.UUID(t["id"])))).scalar_one()
            tk.holding_until = date.today() - timedelta(days=1)
            await db.commit()
        r = await client.post(f"{API}/pawn/tickets/{t['id']}/dispose", json={"reason": "Not redeemed after notice"}, headers=cl)
        assert r.status_code == 201, r.text
        dsp = r.json()["data"]
        assert (await client.post(f"{API}/pawn/disposals/{dsp['id']}/approve", json={}, headers=cl)).status_code == 403
        r = await client.post(f"{API}/pawn/disposals/{dsp['id']}/approve", json={}, headers=bm)
        assert r.status_code == 200 and r.json()["data"]["status"] == "APPROVED"
        r = await client.post(f"{API}/pawn/disposals/{dsp['id']}/sale", headers=ik(cs), json={
            "sale_amount": "400.00", "buyer": "Gold shop", "method": "CASH", "second_custodian_id": await _staff_id(client, cs, "brmgr")})
        assert r.status_code == 200, r.text
        sold = r.json()["data"]
        assert sold["status"] == "SOLD" and Decimal(sold["surplus"]) > 0 and sold["deficit"] == "0.00"
        d = (await client.get(f"{API}/pawn/tickets/{t['id']}", headers=cs)).json()["data"]
        assert d["status"] == "DISPOSED" and d["items"][0]["status"] == "DISPOSED" and d["loan_status"].startswith("CLOSED")
        await recon_ok(client)
    finally:
        await set_extra("pawn", {"legal_process_verified": False})

    # AT-PWN-106 vault count: one open ticket's seal not found
    b2 = await _pledger(client, f"PV{uuid.uuid4().int % 10**8:08d}")
    t3 = (await _ticket(client, (await _valued(client, b2["id"]))["id"], "100.00", f"V-{uuid.uuid4().hex[:6]}")).json()["data"]
    r = await client.post(f"{API}/pawn/vault-counts", headers=bm, json={"seals_counted": ["NOT-A-SEAL"],
                                                                        "second_counter_id": await _staff_id(client, bm, "cltoff")})
    assert r.status_code == 201, r.text
    vc = r.json()["data"]
    assert vc["status"] == "DIFFERENCES" and t3["seal_no"] in vc["missing"] and vc["unexpected"] == ["NOT-A-SEAL"]
    r = await client.post(f"{API}/pawn/incidents", headers=cl, json={"asset_id": t3["items"][0]["asset_id"], "kind": "MISSING",
                                                                     "description": "Seal not found at the count"})
    assert r.status_code == 201 and r.json()["data"]["ticket"] == t3["number"]


# ============================================================================ payment gateway (phase 7, provider-neutral)
def _signed(secret: str, body: dict, ts: int | None = None) -> tuple[bytes, dict]:
    import json
    import time
    from app.services.gateway import sign
    raw = json.dumps(body).encode()
    t = str(ts if ts is not None else int(time.time()))
    return raw, {"X-LMS-Timestamp": t, "X-LMS-Signature": sign(secret, t, raw), "Content-Type": "application/json"}


def _event(ref: str, amount: str, tx: str | None = None, kind: str = "payment.succeeded") -> dict:
    from datetime import datetime, timezone
    return {"event_id": f"evt-{uuid.uuid4().hex[:12]}", "type": kind, "transaction_id": tx or f"TX{uuid.uuid4().hex[:10]}",
            "reference": ref, "amount": amount, "currency": "USD", "paid_at": datetime.now(timezone.utc).isoformat(), "payer_name": "Sok Dara"}


@pytest.mark.asyncio
async def test_gateway_auto_match_unmatched_queue_signature_and_replay(client: AsyncClient):
    acct, cashier = await auth(client, "acct"), await auth(client, "cashier")
    loan = await loan_due(client, 1, TODAY + timedelta(days=10))
    lid, acc = loan["id"], loan["account_no"]
    test = next(p for p in (await client.get(f"{API}/gateway/providers", headers=acct)).json()["data"] if p["code"] == "TEST")
    assert test["is_test"] and test["enabled"] and test["method"] == "WALLET" and "secret" not in test

    # simulator: signed event through the same intake; the account number matches -> posted as a wallet repayment
    assert (await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": acc, "amount": "50.00"}, headers=cashier)).status_code == 403
    r = await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": f" {acc.lower()} ", "amount": "50.00"}, headers=acct)
    assert r.status_code == 200, r.text
    out = r.json()["data"]
    assert out["status"] == "POSTED" and out["receipt_no"]
    reps = (await client.get(f"{API}/loans/{lid}/repayments", headers=acct)).json()["data"]
    assert any(x["receipt_no"] == out["receipt_no"] and x["method"] == "WALLET" and x["amount"] == "50.00" for x in reps)
    await recon_ok(client)

    # wrong reference -> unmatched queue; staff match it to the loan (Idempotency-Key, gateway.process)
    out = (await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": "NOPE-123", "amount": "20.00"}, headers=acct)).json()["data"]
    assert out["status"] == "UNMATCHED" and out["unmatched_reason"] == "NO_LOAN"
    q = (await client.get(f"{API}/gateway/payments", params={"status": "UNMATCHED", "q": out["event"]["transaction_id"]}, headers=acct)).json()["data"]
    gp = q[0]
    assert gp["actions"] == ["match", "return"]
    assert (await client.post(f"{API}/gateway/payments/{gp['id']}/match", json={"loan_id": lid}, headers=ik(cashier))).status_code == 403
    r = await client.post(f"{API}/gateway/payments/{gp['id']}/match", json={"loan_id": lid}, headers=acct)
    assert r.status_code == 422 and code(r) == "IDEMPOTENCY_KEY_REQUIRED"
    r = await client.post(f"{API}/gateway/payments/{gp['id']}/match", json={"loan_id": lid, "note": "Payer used the phone number"}, headers=ik(acct))
    assert r.status_code == 200, r.text
    m = r.json()["data"]
    assert m["status"] == "POSTED" and m["match_method"] == "MANUAL" and m["account_no"] == acc and m["receipt_no"]
    r = await client.post(f"{API}/gateway/payments/{gp['id']}/match", json={"loan_id": lid}, headers=ik(acct))
    assert r.status_code == 409

    # another unmatched payment is returned to the payer
    out = (await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": "", "amount": "5.00"}, headers=acct))
    assert out.status_code == 422  # reference is required by the simulator
    out = (await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": "ZZZ", "amount": "5.00"}, headers=acct)).json()["data"]
    gid = (await client.get(f"{API}/gateway/payments", params={"q": out["event"]["transaction_id"]}, headers=acct)).json()["data"][0]["id"]
    r = await client.post(f"{API}/gateway/payments/{gid}/return", json={"reason": "Unknown payer, refunded by the wallet"}, headers=acct)
    assert r.status_code == 200 and r.json()["data"]["status"] == "REFUNDED"

    # the real webhook: rotate the secret, then sign events like a provider would
    secret = (await client.post(f"{API}/gateway/providers/{test['id']}/rotate-secret", headers=acct)).json()["data"]["secret"]
    ev = _event(acc, "30.00")
    raw, h = _signed(secret, ev)
    r = await client.post(f"{API}/gateway/webhooks/test", content=raw, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "POSTED"
    r = await client.post(f"{API}/gateway/webhooks/TEST", content=raw, headers=h)  # provider retry: same event
    assert r.status_code == 200 and r.json()["data"]["duplicate"] is True
    ev2 = {**ev, "event_id": "evt-other"}  # new event id, same transaction -> still once
    raw2, h2 = _signed(secret, ev2)
    assert (await client.post(f"{API}/gateway/webhooks/TEST", content=raw2, headers=h2)).json()["data"]["duplicate"] is True
    reps = (await client.get(f"{API}/loans/{lid}/repayments", headers=acct)).json()["data"]
    assert len([x for x in reps if x.get("external_reference") == ev["transaction_id"]]) == 1

    bad = dict(h, **{"X-LMS-Signature": "sha256=" + "0" * 64})
    r = await client.post(f"{API}/gateway/webhooks/TEST", content=_signed(secret, _event(acc, "1.00"))[0], headers=bad)
    assert r.status_code == 401 and code(r) == "INVALID_SIGNATURE"
    raw3, h3 = _signed(secret, _event(acc, "1.00"), ts=1_000_000)
    r = await client.post(f"{API}/gateway/webhooks/TEST", content=raw3, headers=h3)
    assert r.status_code == 401 and code(r) == "STALE_EVENT"
    raw4, h4 = _signed(secret, {"event_id": "x"})
    r = await client.post(f"{API}/gateway/webhooks/TEST", content=raw4, headers=h4)
    assert r.status_code == 422 and code(r) == "INVALID_PAYLOAD"
    assert (await client.post(f"{API}/gateway/webhooks/NOSUCH", content=raw, headers=h)).status_code == 404

    # provider reversal of a posted payment -> flagged for the FR-PAY-010 reversal
    rv = _event(acc, "30.00", tx=ev["transaction_id"], kind="payment.reversed")
    raw5, h5 = _signed(secret, rv)
    r = await client.post(f"{API}/gateway/webhooks/TEST", content=raw5, headers=h5)
    assert r.status_code == 200 and r.json()["data"]["original"] == "PROVIDER_REVERSED"
    await recon_ok(client)

    # settlement reconciliation: two known transactions, one the system never received, one missing from the statement
    posted = (await client.get(f"{API}/gateway/payments", params={"provider": "TEST"}, headers=acct)).json()["data"]
    today_tx = [p for p in posted if p["value_date"] == TODAY.isoformat() and p["status"] != "REVERSAL"]
    lines = [{"transaction_id": p["transaction_id"], "amount": p["amount"]} for p in today_tx[1:]] + [{"transaction_id": "GHOST-1", "amount": "9.00"}]
    r = await client.post(f"{API}/gateway/settlements", headers=acct, json={
        "provider_id": test["id"], "settlement_date": TODAY.isoformat(), "statement_reference": "STMT-001", "fees": "0.75", "lines": lines})
    assert r.status_code == 201, r.text
    st = r.json()["data"]
    assert st["status"] == "DIFFERENCES" and st["matched"] == len(today_tx) - 1
    assert [x["transaction_id"] for x in st["missing_in_system"]] == ["GHOST-1"]
    assert [x["transaction_id"] for x in st["missing_in_statement"]] == [today_tx[0]["transaction_id"]]
    assert Decimal(st["net"]) == Decimal(st["gross"]) - Decimal("0.75")

    # auto-post off -> everything queues
    assert (await client.patch(f"{API}/gateway/providers/{test['id']}", json={"auto_post": False}, headers=acct)).status_code == 200
    out = (await client.post(f"{API}/gateway/providers/{test['id']}/simulate", json={"reference": acc, "amount": "5.00"}, headers=acct)).json()["data"]
    assert out["status"] == "UNMATCHED" and out["unmatched_reason"] == "AUTO_POST_OFF"
    await client.patch(f"{API}/gateway/providers/{test['id']}", json={"auto_post": True, "enabled": False}, headers=acct)
    assert (await client.post(f"{API}/gateway/webhooks/TEST", content=raw, headers=h)).status_code == 404
    await client.patch(f"{API}/gateway/providers/{test['id']}", json={"enabled": True}, headers=acct)


# ============================================================================ borrower self-service portal (phone + one-time code)
async def _portal_login(client, phone: str) -> dict:
    r = await client.post(f"{API}/portal/auth/request-otp", json={"phone": phone})
    assert r.status_code == 200, r.text
    code_ = r.json()["data"]["dev_code"]
    r = await client.post(f"{API}/portal/auth/verify", json={"phone": phone, "code": code_})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_portal_enrol_otp_sign_in_read_only_views_and_revoke(client: AsyncClient):
    lo, bm, cashier = await auth(client, "loanoff"), await auth(client, "brmgr"), await auth(client, "cashier")
    loan = await loan_due(client, 1, TODAY + timedelta(days=10))
    other = await loan_due(client, 1, TODAY + timedelta(days=10))
    lid = loan["id"]
    b = (await client.get(f"{API}/borrowers/{loan['borrower_id']}", headers=lo)).json()["data"]
    r = await pay(client, lid, "40.00")
    assert r.status_code == 201, r.text
    rid = r.json()["data"]["id"]

    # enrolment by staff (portal.create); cashiers cannot
    assert (await client.post(f"{API}/portal/accounts", json={"borrower_id": b["id"]}, headers=cashier)).status_code == 403
    r = await client.post(f"{API}/portal/accounts", json={"borrower_id": b["id"]}, headers=lo)
    assert r.status_code == 201, r.text
    acc = r.json()["data"]
    assert acc["status"] == "ACTIVE" and acc["phone"].startswith("0")
    r = await client.post(f"{API}/portal/accounts", json={"borrower_id": b["id"]}, headers=lo)
    assert r.status_code == 409 and code(r) == "ALREADY_ENROLLED"

    # unknown phones get the same answer and no code
    r = await client.post(f"{API}/portal/auth/request-otp", json={"phone": "099 000 111"})
    assert r.status_code == 200 and "dev_code" not in r.json()["data"]
    # +855 form of the same number works; wrong code is refused; the newest code only
    intl = "+855 " + acc["phone"][1:]
    first = (await client.post(f"{API}/portal/auth/request-otp", json={"phone": intl})).json()["data"]["dev_code"]
    r = await client.post(f"{API}/portal/auth/request-otp", json={"phone": acc["phone"]})
    second = r.json()["data"]["dev_code"]
    if first != second:
        r = await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": first})
        assert r.status_code == 401 and code(r) == "INVALID_CODE"
    wrong = "000000" if second != "000000" else "111111"
    assert code(await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": wrong})) == "INVALID_CODE"
    r = await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": second})
    assert r.status_code == 200, r.text
    ph = {"Authorization": f"Bearer {r.json()['data']['access_token']}"}
    assert (await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": second})).status_code == 401  # used

    # the SMS record never keeps the code
    comms = (await client.get(f"{API}/communications", params={"q": acc["phone"]}, headers=bm))
    if comms.status_code == 200:
        body = comms.json()
        rows = body["data"] if isinstance(body.get("data"), list) else []
        assert all(second not in (x.get("body") or "") for x in rows)

    # read-only views of the borrower's own loans
    me = (await client.get(f"{API}/portal/me", headers=ph)).json()["data"]
    assert me["customer_code"] == b["customer_code"] and [x["id"] for x in me["loans"]] == [lid]
    assert me["loans"][0]["next_due_date"] and "*" in me["phone"]
    d = (await client.get(f"{API}/portal/loans/{lid}", headers=ph)).json()["data"]
    assert len(d["installments"]) == 12 and d["repayments"][0]["id"] == rid and "principal_paid" not in d["installments"][0]
    st = (await client.get(f"{API}/portal/loans/{lid}/statement", headers=ph)).json()["data"]
    assert st["account_no"] == loan["account_no"] and st["rows"]
    pdf = await client.get(f"{API}/portal/loans/{lid}/statement", params={"format": "pdf"}, headers=ph)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    rc = await client.get(f"{API}/portal/repayments/{rid}/receipt", headers=ph)
    assert rc.status_code == 200 and rc.content[:4] == b"%PDF" and "COPY" in rc.headers["content-disposition"]

    # someone else's loan does not exist for this borrower; tokens do not cross between portal and staff
    assert (await client.get(f"{API}/portal/loans/{other['id']}", headers=ph)).status_code == 404
    assert (await client.get(f"{API}/portal/me", headers=lo)).status_code == 401
    assert (await client.get(f"{API}/loans/{lid}", headers=ph)).status_code == 401
    assert (await client.post(f"{API}/loans/{lid}/repayments", headers=ik(ph), json={"amount": "1.00", "method": "CASH", "value_date": TODAY.isoformat()})).status_code == 401

    # sign-out ends the session; staff revoke blocks new codes and old tokens
    ph2 = await _portal_login(client, acc["phone"])
    assert (await client.post(f"{API}/portal/auth/logout", headers=ph)).status_code == 200
    assert (await client.get(f"{API}/portal/me", headers=ph2)).status_code == 401  # all sessions end
    ph3 = await _portal_login(client, acc["phone"])
    assert (await client.post(f"{API}/portal/accounts/{acc['id']}/revoke", json={"reason": "Phone lost"}, headers=lo)).status_code == 403
    r = await client.post(f"{API}/portal/accounts/{acc['id']}/revoke", json={"reason": "Phone lost"}, headers=bm)
    assert r.status_code == 200 and r.json()["data"]["status"] == "REVOKED"
    assert (await client.get(f"{API}/portal/me", headers=ph3)).status_code == 401
    r = await client.post(f"{API}/portal/auth/request-otp", json={"phone": acc["phone"]})
    assert r.status_code == 200 and "dev_code" not in r.json()["data"]
    r = await client.post(f"{API}/portal/accounts/{acc['id']}/reactivate", headers=bm)
    assert r.status_code == 200 and r.json()["data"]["status"] == "ACTIVE"
    await _portal_login(client, acc["phone"])

    # ten wrong codes lock the account; staff can unlock
    await client.post(f"{API}/portal/auth/request-otp", json={"phone": acc["phone"]})
    for _ in range(10):
        r = await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": "999999"})
    assert code(await client.post(f"{API}/portal/auth/verify", json={"phone": acc["phone"], "code": "999999"})) == "PORTAL_LOCKED"
    rows = (await client.get(f"{API}/portal/accounts", params={"q": b["customer_code"]}, headers=bm)).json()["data"]
    assert rows[0]["locked"] and "unlock" in rows[0]["actions"]
    assert (await client.post(f"{API}/portal/accounts/{acc['id']}/unlock", headers=bm)).json()["data"]["locked"] is False
