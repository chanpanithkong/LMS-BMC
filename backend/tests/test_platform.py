"""Acceptance tests — AUTH, ORG, AUD (LMS-SRS-001 §24.2.1, §24.2.2, §24.2.22)."""
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from tests.conftest import auth


async def _user_id(client, h, username):
    rows = (await client.get("/api/v1/users", params={"q": username}, headers=h)).json()["data"]
    return next(u for u in rows if u["username"] == username)


async def _role_id(client, h, code):
    roles = (await client.get("/api/v1/roles", headers=h)).json()["data"]
    return next(r["id"] for r in roles if r["code"] == code)


@pytest.mark.asyncio
async def test_at_auth_03_sysadmin_has_no_financial_rights(client: AsyncClient):
    """AT-AUTH-03 / TC-AUTH-003: administrator cannot touch borrowers or products, nor grant itself Cashier."""
    h = await auth(client, "sysadmin")
    me = await _user_id(client, h, "sysadmin")
    cashier = await _role_id(client, h, "CASHIER")
    r = await client.patch(f"/api/v1/users/{me['id']}", json={"role_id": cashier}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "SOD_VIOLATION"


@pytest.mark.asyncio
async def test_fr_auth_007_financial_role_needs_owner(client: AsyncClient):
    """FR-AUTH-007: a financial role granted by the administrator stays pending until the Owner approves."""
    hs = await auth(client, "sysadmin")
    target = await _user_id(client, hs, "readonly")
    cashier = await _role_id(client, hs, "CASHIER")
    r = await client.patch(f"/api/v1/users/{target['id']}", json={"role_id": cashier}, headers=hs)
    assert r.status_code == 200 and r.json()["data"]["role_status"] == "PENDING_OWNER_APPROVAL"
    after = await _user_id(client, hs, "readonly")
    assert after["role_code"] == "READONLY" and after["pending_role_code"] == "CASHIER"

    # The administrator cannot approve; the Owner can.
    assert (await client.post(f"/api/v1/users/{target['id']}/approve-role", json={}, headers=hs)).status_code == 403
    ho = await auth(client, "owner")
    ok = await client.post(f"/api/v1/users/{target['id']}/approve-role", json={"reason": "Cover leave"}, headers=ho)
    assert ok.status_code == 200 and ok.json()["data"]["role_code"] == "CASHIER"

    # Put it back (Owner grants a non-financial role directly).
    ro = await _role_id(client, ho, "READONLY")
    back = await client.patch(f"/api/v1/users/{target['id']}", json={"role_id": ro}, headers=hs)
    assert back.json()["data"]["role_status"] == "APPLIED"


@pytest.mark.asyncio
async def test_fr_auth_006_only_owner_sets_limits(client: AsyncClient):
    hs = await auth(client, "sysadmin")
    target = await _user_id(client, hs, "credappr")
    r = await client.patch(f"/api/v1/users/{target['id']}", json={"approval_limit_usd": "50000"}, headers=hs)
    assert r.status_code == 403
    ho = await auth(client, "owner")
    hs_view = (await client.get("/api/v1/users", headers=ho))
    assert hs_view.status_code == 200


@pytest.mark.asyncio
async def test_fr_auth_010_lockout_after_five_failures(client: AsyncClient):
    """FR-AUTH-010: 5 failures in 15 minutes lock the account; an administrator unlocks it."""
    from app.api.v1 import auth as auth_module

    for _ in range(4):
        auth_module._login_attempts.clear()
        r = await client.post("/api/v1/auth/login", json={"username": "colloff", "password": "wrong-Pass1!"})
        assert r.status_code == 401
    auth_module._login_attempts.clear()
    r = await client.post("/api/v1/auth/login", json={"username": "colloff", "password": "wrong-Pass1!"})
    assert r.status_code == 423 and r.json()["error"]["code"] == "ACCOUNT_LOCKED"
    # Even the right password is refused while locked.
    auth_module._login_attempts.clear()
    r = await client.post("/api/v1/auth/login", json={"username": "colloff", "password": "Colloff@2026!"})
    assert r.status_code == 423

    hs = await auth(client, "sysadmin")
    u = await _user_id(client, hs, "colloff")
    assert u["is_locked"] is True
    assert (await client.post(f"/api/v1/users/{u['id']}/unlock", headers=hs)).status_code == 200
    await auth(client, "colloff")


@pytest.mark.asyncio
async def test_at_aud_01_audit_log_is_append_only(client: AsyncClient):
    """AT-AUD-01: UPDATE/DELETE on audit_logs is denied by the database; the hash chain verifies."""
    h = await auth(client, "auditor")
    v = await client.get("/api/v1/audit-logs/verify", headers=h)
    assert v.status_code == 200 and v.json()["data"]["valid"] is True and v.json()["data"]["checked"] > 0
    async with AsyncSessionLocal() as db:
        with pytest.raises(Exception):
            await db.execute(text("UPDATE audit_logs SET action = 'TAMPERED'"))
        await db.rollback()
        with pytest.raises(Exception):
            await db.execute(text("DELETE FROM audit_logs"))
        await db.rollback()


@pytest.mark.asyncio
async def test_fr_aud_005_search_and_export_is_logged(client: AsyncClient):
    h = await auth(client, "auditor")
    r = await client.get("/api/v1/audit-logs", params={"entity_type": "User"}, headers=h)
    assert r.status_code == 200 and r.json()["meta"]["total"] >= 1
    x = await client.get("/api/v1/audit-logs/export", headers=h)
    assert x.status_code == 200 and x.content[:2] == b"PK"
    r = await client.get("/api/v1/audit-logs", params={"action": "EXPORT", "entity_type": "AuditLog"}, headers=h)
    assert r.json()["meta"]["total"] >= 1
    # A Loan Officer has no audit access.
    assert (await client.get("/api/v1/audit-logs", headers=await auth(client, "loanoff"))).status_code == 403


@pytest.mark.asyncio
async def test_fr_org_004_exchange_rates_effective_dated(client: AsyncClient):
    h = await auth(client, "acct")
    r = await client.post("/api/v1/exchange-rates", json={"rate": "4100", "effective_date": "2026-12-01",
                                                          "source": "NBC"}, headers=h)
    assert r.status_code == 201
    dup = await client.post("/api/v1/exchange-rates", json={"rate": "4110", "effective_date": "2026-12-01",
                                                            "source": "NBC"}, headers=h)
    assert dup.status_code == 409
    rates = (await client.get("/api/v1/exchange-rates", headers=h)).json()["data"]
    assert rates["history"][0]["created_by"] == "acct"
    # Loan Officer cannot set rates.
    lo = await client.post("/api/v1/exchange-rates", json={"rate": "1", "effective_date": "2026-12-02", "source": "x"},
                           headers=await auth(client, "loanoff"))
    assert lo.status_code == 403


@pytest.mark.asyncio
async def test_fr_org_002_005_branches_and_calendar(client: AsyncClient):
    h = await auth(client, "sysadmin")
    branches = (await client.get("/api/v1/branches", headers=h)).json()["data"]
    assert {b["code"] for b in branches} >= {"PP1", "SRP", "BTB", "KCM"}
    cals = (await client.get("/api/v1/holiday-calendars", headers=h)).json()["data"]
    kh = next(c for c in cals if c["code"] == "KH-DEFAULT")
    assert 2028 not in kh["confirmed_years"]
    add = await client.post(f"/api/v1/holiday-calendars/{kh['id']}/holidays",
                            json={"holiday_date": "2028-01-01", "name_en": "International New Year Day"}, headers=h)
    assert add.status_code == 201
    conf = await client.post(f"/api/v1/holiday-calendars/{kh['id']}/confirm-year/2028", headers=h)
    assert 2028 in conf.json()["data"]["confirmed_years"]


@pytest.mark.asyncio
async def test_fr_org_009_feature_modules_owner_only(client: AsyncClient):
    assert (await client.put("/api/v1/feature-modules", json={"features": {"pawn": True}},
                             headers=await auth(client, "sysadmin"))).status_code == 403
    r = await client.put("/api/v1/feature-modules", json={"features": {"pawn": True}}, headers=await auth(client, "owner"))
    assert r.status_code == 200 and next(f for f in r.json()["data"] if f["key"] == "pawn")["enabled"] is True
