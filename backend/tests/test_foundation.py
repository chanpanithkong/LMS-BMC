"""Platform tests that every generated app must keep green.

Module acceptance tests go in tests/test_srs_acceptance.py — one test per SRS
acceptance criterion (AC-xxx) or test scenario (TS-/SC-xx), named test_ac001_..., etc.
"""
import pytest
from httpx import AsyncClient

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_health(client: AsyncClient):
    r = await client.get("/health/live")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_auth_required_and_login(client: AsyncClient):
    assert (await client.get("/api/v1/users")).status_code == 401
    bad = await client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"})
    assert bad.status_code in (400, 401, 422)
    token = await login_as(client, "admin", "Admin@2026!")
    me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["data"]["role_code"] == "SUPER_ADMIN"


@pytest.mark.asyncio
async def test_error_envelope_and_validation(client: AsyncClient):
    token = await login_as(client, "admin", "Admin@2026!")
    h = {"Authorization": f"Bearer {token}"}
    r = await client.patch("/api/v1/settings", headers=h, json={"default_lang": "fr"})
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False and body["error"]["code"] == "ERR_VALIDATION_FAILED"


@pytest.mark.asyncio
async def test_settings_dashboard_notifications(client: AsyncClient):
    token = await login_as(client, "admin", "Admin@2026!")
    h = {"Authorization": f"Bearer {token}"}
    s = await client.patch("/api/v1/settings", headers=h, json={"exchange_rate_khr": 4100})
    assert s.status_code == 200 and s.json()["data"]["exchange_rate_khr"] == 4100
    assert (await client.get("/api/v1/settings/public", headers=h)).status_code == 200
    d = await client.get("/api/v1/dashboard/summary", headers=h)
    assert d.status_code == 200 and d.json()["data"]["kpis"]
    n = await client.get("/api/v1/notifications", headers=h)
    assert n.status_code == 200 and "items" in n.json()["data"]


@pytest.mark.asyncio
async def test_rbac_matrix_seeded(client: AsyncClient):
    from app.core.rbac import DEFAULT_RBAC_MATRIX, MODULES

    token = await login_as(client, "admin", "Admin@2026!")
    h = {"Authorization": f"Bearer {token}"}
    roles = (await client.get("/api/v1/roles", headers=h)).json()["data"]
    codes = {r["code"] for r in roles}
    assert set(DEFAULT_RBAC_MATRIX) <= codes
    assert MODULES


def test_assert_transition_rules():
    from app.core.exceptions import AppException
    from app.services.common import assert_transition

    t = {"DRAFT": ["SUBMITTED"], "SUBMITTED": ["APPROVED", "REJECTED"]}
    assert_transition(t, "DRAFT", "SUBMITTED")
    with pytest.raises(AppException) as e:
        assert_transition(t, "DRAFT", "APPROVED")
    assert e.value.status_code == 409
