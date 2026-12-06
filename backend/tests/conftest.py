import asyncio
import os
import tempfile
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp_db.name}"

from app.core.database import AsyncSessionLocal, Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.seed import seed_initial_data  # noqa: E402


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
        from app.core.integrity import install_integrity_triggers
        await conn.run_sync(install_integrity_triggers)
    async with AsyncSessionLocal() as db:
        await seed_initial_data(db)
    yield
    await engine.dispose()
    try:
        os.unlink(_tmp_db.name)
    except OSError:
        pass


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


DEMO_PASSWORDS = {
    "admin": "Admin@2026!", "sysadmin": "Sysadmin@2026!", "owner": "Owner@2026!", "brmgr": "Brmgr@2026!",
    "loanoff": "Loanoff@2026!", "loanoff2": "Loanoff@2026!", "cranalyst": "Cranalyst@2026!",
    "credappr": "Credappr@2026!", "cashier": "Cashier@2026!", "acct": "Acct@2026!", "colloff": "Colloff@2026!",
    "cltoff": "Cltoff@2026!", "auditor": "Auditor@2026!", "readonly": "Readonly@2026!",
}


async def login_as(client: AsyncClient, username: str, password: str) -> str:
    from app.api.v1 import auth as auth_module

    auth_module._login_attempts.clear()
    from app.core.hardening import reset_rate_limits
    reset_rate_limits()  # the per-IP and per-user rate limiters would otherwise trip across many tests
    resp = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["access_token"]


async def auth(client: AsyncClient, username: str) -> dict:
    """Bearer header for a seeded demo user."""
    return {"Authorization": f"Bearer {await login_as(client, username, DEMO_PASSWORDS[username])}"}
