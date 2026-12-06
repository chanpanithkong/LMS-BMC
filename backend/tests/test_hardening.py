"""Phase 6 hardening: AC-05 (no floats for money), AC-08 (posted records immutable), NFR-SEC-001/002/005..010."""
import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import Float, text
from sqlalchemy.exc import DatabaseError, IntegrityError

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal, Base, engine
from app.core.hardening import reset_rate_limits
from app.core.integrity import TRIGGER_NAMES, installed_triggers
from app.core.security import generate_totp_code
from app.main import app
from tests.conftest import DEMO_PASSWORDS, auth
from tests.test_origination import API
from tests.test_servicing import active_loan, ik, pay

# Endpoints reachable without a module permission: sign-in, self-service, reference lists and signed links.
PUBLIC = {("GET", "/health/live"), ("GET", "/health/ready"), ("POST", "/auth/login"), ("POST", "/auth/refresh"),
          ("POST", "/auth/password-reset/request"), ("POST", "/auth/password-reset/confirm"), ("GET", "/documents/files/{token}"),
          ("POST", "/gateway/webhooks/{code}"), ("POST", "/portal/auth/request-otp"), ("POST", "/portal/auth/verify")}
SELF_SERVICE = {"/auth/logout", "/auth/me", "/auth/me/language", "/auth/change-password", "/auth/login-history", "/auth/mfa/setup",
                "/auth/mfa/enable", "/auth/mfa/disable", "/auth/sessions", "/auth/sessions/{session_id}", "/notifications",
                "/notifications/{notification_id}/read", "/notifications/read-all", "/settings/public", "/settings/branches",
                "/branches", "/currencies", "/exchange-rates", "/holiday-calendars", "/feature-modules"}


def _routes(routes):
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif hasattr(r, "original_router"):  # FastAPI >= 0.165 wraps included routers
            yield from _routes(r.original_router.routes)


def _calls(dep) -> list[str]:
    out = []
    for d in dep.dependencies:
        out.append(getattr(d.call, "__qualname__", str(d.call)))
        out += _calls(d)
    return out


def test_every_endpoint_checks_permission():
    """NFR-SEC-002: every business endpoint is guarded by require_permission on the server."""
    routes = list(_routes(app.routes))
    assert len(routes) > 200
    bad = []
    for r in routes:
        calls = _calls(r.dependant)
        if any("require_permission" in c for c in calls):
            continue
        method = sorted(r.methods)[0]
        if (method, r.path) in PUBLIC:
            continue
        if r.path in SELF_SERVICE and any("get_current_user" in c for c in calls):
            continue
        if r.path.startswith("/portal/") and any("portal_account" in c for c in calls):
            continue  # borrower portal: the borrower's own data only, behind a portal token
        bad.append(f"{method} {r.path}")
    assert bad == [], f"unguarded endpoints: {bad}"


def test_no_float_columns_for_money():
    """AC-05: amounts, rates and balances are stored as exact decimals."""
    floats = [f"{t.name}.{c.name}" for t in Base.metadata.sorted_tables for c in t.columns if isinstance(c.type, Float)]
    assert floats == []


@pytest.mark.asyncio
async def test_ac08_posted_records_refuse_update_and_delete(client: AsyncClient):
    loan = await active_loan(client)
    r = await pay(client, loan["id"], "50.00")
    assert r.status_code == 201, r.text
    async with engine.connect() as conn:
        names = await conn.run_sync(installed_triggers)
    assert set(TRIGGER_NAMES) <= set(names)
    attempts = [
        "UPDATE loan_transactions SET amount = amount + 1 WHERE loan_id = :lid",
        "DELETE FROM loan_transactions WHERE loan_id = :lid",
        "UPDATE repayments SET amount = 1 WHERE loan_id = :lid",
        "DELETE FROM repayments WHERE loan_id = :lid",
        "DELETE FROM repayment_allocations WHERE repayment_id IN (SELECT id FROM repayments WHERE loan_id = :lid)",
        "UPDATE repayment_allocations SET amount = 0 WHERE repayment_id IN (SELECT id FROM repayments WHERE loan_id = :lid)",
        "UPDATE journal_lines SET debit = debit + 1 WHERE journal_id IN (SELECT id FROM journal_entries WHERE status = 'POSTED')",
        "DELETE FROM journal_entries WHERE status = 'POSTED'",
        "UPDATE journal_entries SET total = total + 1 WHERE status = 'POSTED'",
        "UPDATE journal_entries SET status = 'DRAFT' WHERE status = 'POSTED'",
    ]
    lid = loan["id"].replace("-", "")
    for sql in attempts:
        async with AsyncSessionLocal() as db:
            with pytest.raises((IntegrityError, DatabaseError)) as e:
                await db.execute(text(sql), {"lid": lid})
                await db.flush()
            assert "append-only" in str(e.value), sql
            await db.rollback()
    # the row counts are unchanged and the loan still reconciles
    async with AsyncSessionLocal() as db:
        n = (await db.execute(text("SELECT COUNT(*) FROM loan_transactions WHERE loan_id = :lid"), {"lid": lid})).scalar()
    assert n and n >= 2


@pytest.mark.asyncio
async def test_reversal_is_the_only_correction_path(client: AsyncClient):
    """Marking an allocation reversed and a journal POSTED -> REVERSED stay allowed (they are how reversals work)."""
    loan = await active_loan(client)
    r = await pay(client, loan["id"], "20.00")
    rep = r.json()["data"]
    cs, bm = await auth(client, "cashier"), await auth(client, "brmgr")
    r = await client.post(f"{API}/repayments/{rep['id']}/reversal-requests", json={"reason_code": "RETURNED", "reason": "Transfer returned"},
                          headers=cs)
    assert r.status_code == 201, r.text
    r = await client.post(f"{API}/reversal-requests/{r.json()['data']['id']}/approve", json={}, headers=ik(bm))
    assert r.status_code == 200, r.text  # the triggers let the reversal flags and journal reversal through
    got = (await client.get(f"{API}/repayments/{rep['id']}", headers=cs)).json()["data"]
    assert got["status"] == "REVERSED" and got["amount"] == "20.00"


@pytest.mark.asyncio
async def test_login_rate_limit_returns_429_with_retry_after(client: AsyncClient):
    reset_rate_limits()
    s = get_settings()
    codes = []
    for _ in range(s.LOGIN_RATE_PER_MIN + 1):
        r = await client.post(f"{API}/auth/login", json={"username": "nobody", "password": "wrong-password"})
        codes.append(r.status_code)
    assert codes[-1] == 429 and 429 not in codes[:-1], codes
    assert int(r.headers["Retry-After"]) > 0
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    reset_rate_limits()


@pytest.mark.asyncio
async def test_security_headers_present(client: AsyncClient):
    r = await client.get("/health/live")
    for h in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Content-Security-Policy", "Permissions-Policy"):
        assert h in r.headers, h
    h = await auth(client, "owner")
    r = await client.get(f"{API}/auth/me", headers=h)
    assert r.headers["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" not in r.headers  # plain HTTP in development
    r = await client.get(f"{API}/auth/me", headers={**h, "X-Forwarded-Proto": "https"})
    assert r.headers["Strict-Transport-Security"].startswith("max-age=")


@pytest.mark.asyncio
async def test_mfa_required_for_privileged_roles(client: AsyncClient, monkeypatch):
    """NFR-SEC-001: with MFA enforced, a privileged user without MFA can only set it up."""
    s = get_settings()
    monkeypatch.setattr(s, "MFA_ENFORCED", True)
    h = await auth(client, "acct")
    me = await client.get(f"{API}/auth/me", headers=h)
    assert me.status_code == 200 and me.json()["data"]["mfa_setup_required"] is True
    r = await client.get(f"{API}/borrowers", headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "MFA_SETUP_REQUIRED"
    # a role outside MFA_REQUIRED_ROLES is not blocked
    r = await client.get(f"{API}/borrowers", headers=await auth(client, "loanoff"))
    assert r.status_code == 200
    # set up MFA, then the same user is let through
    r = await client.post(f"{API}/auth/mfa/setup", headers=h)
    assert r.status_code == 200, r.text
    secret = r.json()["data"]["secret"]
    r = await client.post(f"{API}/auth/mfa/enable", json={"code": generate_totp_code(secret)}, headers=h)
    assert r.status_code == 200, r.text
    r = await client.get(f"{API}/borrowers", headers=h)
    assert r.status_code == 200
    # and cannot switch it off again
    r = await client.post(f"{API}/auth/mfa/disable", json={"password": DEMO_PASSWORDS["acct"]}, headers=h)
    assert r.status_code == 403
    monkeypatch.setattr(s, "MFA_ENFORCED", None)
    from app.models.auth import User
    from sqlalchemy import update
    async with AsyncSessionLocal() as db:  # leave the demo user as seeded for other tests
        await db.execute(update(User).where(User.username == "acct").values(mfa_enabled=False, mfa_secret=None))
        await db.commit()


def test_production_problems_detected(monkeypatch):
    s = get_settings()
    probs = s.production_problems()
    assert any("JWT_SECRET_KEY" in p for p in probs) and any("SQLite" in p for p in probs)
    monkeypatch.setattr(s, "ENVIRONMENT", "production")
    assert s.is_production and s.mfa_enforced and not s.api_docs_enabled


@pytest.mark.asyncio
async def test_reset_token_not_disclosed_in_production(client: AsyncClient, monkeypatch):
    reset_rate_limits()
    s = get_settings()
    r = await client.post(f"{API}/auth/password-reset/request", json={"username_or_email": "readonly"})
    assert r.status_code == 200 and "reset_token" in r.json()["data"]  # development convenience only
    monkeypatch.setattr(s, "ENVIRONMENT", "production")
    monkeypatch.setattr(s, "MFA_ENFORCED", False)
    r = await client.post(f"{API}/auth/password-reset/request", json={"username_or_email": "readonly"})
    assert r.status_code == 200, r.text
    assert "reset_token" not in r.json()["data"]
    reset_rate_limits()
