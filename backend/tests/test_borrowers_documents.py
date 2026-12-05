"""Acceptance tests — BOR (§24.2.4), FIL (§24.2.21), AUTH-01 branch scope."""
import io

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.borrowers import Borrower
from tests.conftest import auth

ADDRESS = {"village": "Phum 1", "commune": "Boeung Keng Kang 1", "district": "Boeng Keng Kang", "province": "Phnom Penh"}
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def person(**kw):
    body = {"borrower_type": "INDIVIDUAL", "name_en": "Test Person", "name_km": "តេស្ត", "phone": "015000111",
            "id_type": "NATIONAL_ID", "id_number": "099888777", "date_of_birth": "1990-01-01", "address": ADDRESS}
    body.update(kw)
    return body


async def _by_code(client, h, code):
    rows = (await client.get("/api/v1/borrowers", params={"q": code}, headers=h)).json()["data"]
    return next(r for r in rows if r["customer_code"] == code)


@pytest.mark.asyncio
async def test_fr_bor_001_003_register_individual_and_code(client: AsyncClient):
    h = await auth(client, "loanoff")
    r = await client.post("/api/v1/borrowers", json=person(phone="+855 15 222 333", id_number="011122233"), headers=h)
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    assert d["customer_code"].startswith("C-") and d["status"] == "PROSPECT"
    assert d["phone"] == "015222333"
    assert d["id_masked"] == "•••• 2233" and "id_number" not in d


@pytest.mark.asyncio
async def test_br_bor_001_mandatory_fields(client: AsyncClient):
    h = await auth(client, "loanoff")
    r = await client.post("/api/v1/borrowers", json=person(id_number=None, address={"province": "Phnom Penh"}, phone="016123123"),
                          headers=h)
    assert r.status_code == 422
    fields = {e["field"] for e in r.json()["error"]["details"]}
    assert {"id_number", "address"} <= fields
    biz = await client.post("/api/v1/borrowers", json={"borrower_type": "BUSINESS", "name_en": "No Rep Ltd", "phone": "023111222",
                                                      "registration_no": "R-1", "business_activity": "Retail",
                                                      "address": ADDRESS}, headers=h)
    assert biz.status_code == 422 and any(e["field"] == "contacts" for e in biz.json()["error"]["details"])


@pytest.mark.asyncio
async def test_at_bor_01_duplicate_not_merged(client: AsyncClient):
    """AT-BOR-01: same phone as C-00001 → warning lists it; needs Branch Manager; C-00001 unchanged."""
    h = await auth(client, "loanoff")
    existing = await _by_code(client, h, "C-00001")
    r = await client.post("/api/v1/borrowers", json=person(name_en="Another Person", phone="012 345 678", id_number="055544433"),
                          headers=h)
    assert r.status_code == 409 and r.json()["error"]["code"] == "POSSIBLE_DUPLICATE"
    matches = r.json()["error"]["details"]["matches"]
    assert any(m["customer_code"] == "C-00001" and "PHONE" in m["rules"] for m in matches)

    # The officer cannot confirm it themselves.
    bad = await client.post("/api/v1/borrowers", json=person(name_en="Another Person", phone="012345678", id_number="055544433",
                                                             duplicate_action="CONFIRM_DISTINCT", duplicate_reason="x"), headers=h)
    assert bad.status_code == 403
    sent = await client.post("/api/v1/borrowers", json=person(name_en="Another Person", phone="012345678", id_number="055544433",
                                                              duplicate_action="REQUEST_REVIEW"), headers=h)
    assert sent.status_code == 201 and sent.json()["data"]["duplicate_review"] == "PENDING"
    new_id = sent.json()["data"]["id"]

    hm = await auth(client, "brmgr")
    queue = (await client.get("/api/v1/borrowers", params={"duplicate_review": "PENDING"}, headers=hm)).json()["data"]
    assert any(x["id"] == new_id for x in queue)
    ok = await client.post(f"/api/v1/borrowers/{new_id}/duplicate-review",
                           json={"decision": "CONFIRM_DISTINCT", "reason": "Shared family phone"}, headers=hm)
    assert ok.status_code == 200 and ok.json()["data"]["duplicate_review"] == "CONFIRMED"

    after = (await client.get(f"/api/v1/borrowers/{existing['id']}", headers=h)).json()["data"]
    assert after["name_en"] == existing["name_en"] and after["phone"] == "012345678" and after["status"] == existing["status"]


@pytest.mark.asyncio
async def test_at_bor_02_cashier_sees_masked_id_and_no_documents(client: AsyncClient):
    h = await auth(client, "cashier")
    b = await _by_code(client, h, "C-00001")
    d = (await client.get(f"/api/v1/borrowers/{b['id']}", headers=h)).json()["data"]
    assert d["id_masked"].startswith("••••") and "documents" not in d and "notes" not in d
    assert d["can_view_full_id"] is False
    assert (await client.get(f"/api/v1/borrowers/{b['id']}/identification", headers=h)).status_code == 403
    assert (await client.get("/api/v1/borrowers", params={"id_number": "010203040"}, headers=h)).status_code == 403
    assert (await client.get("/api/v1/documents", headers=h)).status_code == 403


@pytest.mark.asyncio
async def test_fr_bor_013_full_id_view_is_logged(client: AsyncClient):
    h = await auth(client, "loanoff")
    b = await _by_code(client, h, "C-00001")
    r = await client.get(f"/api/v1/borrowers/{b['id']}/identification", headers=h)
    assert r.status_code == 200 and r.json()["data"]["id_number"] == "010203040"
    found = (await client.get("/api/v1/borrowers", params={"id_number": "0102-03040"}, headers=h)).json()["data"]
    assert [x["customer_code"] for x in found] == ["C-00001"]
    logs = (await client.get("/api/v1/audit-logs", params={"action": "VIEW_SENSITIVE", "entity_id": b["id"]},
                             headers=await auth(client, "auditor"))).json()["data"]
    assert logs and "010203040" not in str(logs)  # FR-AUD-004
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(Borrower).where(Borrower.customer_code == "C-00001"))).scalar_one()
        assert "010203040" not in (row.id_number_enc or "")


@pytest.mark.asyncio
async def test_at_auth_01_branch_scope_returns_404(client: AsyncClient):
    """AT-AUTH-01: a PP1 Loan Officer asking for an SRP borrower by ID gets 404; SRP officer sees it."""
    h_srp = await auth(client, "loanoff2")
    srp_rows = (await client.get("/api/v1/borrowers", headers=h_srp)).json()["data"]
    assert srp_rows and all(r["branch_code"] == "SRP" for r in srp_rows)
    h_pp1 = await auth(client, "loanoff")
    assert (await client.get(f"/api/v1/borrowers/{srp_rows[0]['id']}", headers=h_pp1)).status_code == 404
    pp1_codes = {r["branch_code"] for r in (await client.get("/api/v1/borrowers", params={"page_size": 100}, headers=h_pp1)).json()["data"]}
    assert pp1_codes == {"PP1"}
    # Credit Analyst is head office: all branches.
    all_codes = {r["branch_code"] for r in (await client.get("/api/v1/borrowers", params={"page_size": 100},
                                                             headers=await auth(client, "cranalyst"))).json()["data"]}
    assert {"PP1", "SRP", "BTB"} <= all_codes


@pytest.mark.asyncio
async def test_at_auth_03_sysadmin_has_no_borrower_access(client: AsyncClient):
    assert (await client.get("/api/v1/borrowers", headers=await auth(client, "sysadmin"))).status_code == 403


@pytest.mark.asyncio
async def test_name_change_needs_branch_manager_and_stale_version(client: AsyncClient):
    h = await auth(client, "loanoff")
    b = await _by_code(client, h, "C-00002")
    d = (await client.get(f"/api/v1/borrowers/{b['id']}", headers=h)).json()["data"]
    r = await client.patch(f"/api/v1/borrowers/{b['id']}", json={"row_version": d["row_version"], "name_en": "Changed"}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "CHANGE_REQUIRES_APPROVAL"
    r = await client.patch(f"/api/v1/borrowers/{b['id']}", json={"row_version": d["row_version"], "occupation": "Driver"}, headers=h)
    assert r.status_code == 200
    stale = await client.patch(f"/api/v1/borrowers/{b['id']}", json={"row_version": d["row_version"], "occupation": "X"}, headers=h)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "STALE_VERSION"


@pytest.mark.asyncio
async def test_fr_bor_010_status_blacklist(client: AsyncClient):
    h = await auth(client, "brmgr")
    b = await _by_code(client, h, "C-00003")
    assert (await client.post(f"/api/v1/borrowers/{b['id']}/status", json={"status": "BLACKLISTED", "reason": "Fraud"},
                              headers=await auth(client, "loanoff"))).status_code == 403
    r = await client.post(f"/api/v1/borrowers/{b['id']}/status", json={"status": "BLACKLISTED", "reason": "Forged documents"}, headers=h)
    assert r.status_code == 200 and r.json()["data"]["status"] == "BLACKLISTED"
    bad = await client.post(f"/api/v1/borrowers/{b['id']}/status", json={"status": "PROSPECT", "reason": "undo"}, headers=h)
    assert bad.status_code == 409


@pytest.mark.asyncio
async def test_fil_upload_validation_versions_and_signed_link(client: AsyncClient):
    """FR-FIL-002..005 and AT-FIL-01."""
    h = await auth(client, "loanoff")
    b = await _by_code(client, h, "C-00001")
    bad = await client.post("/api/v1/documents", headers=h,
                            data={"entity_id": b["id"], "category_code": "INCOME"},
                            files={"file": ("payslip.pdf", io.BytesIO(b"MZ\x90\x00not a pdf"), "application/pdf")})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    big = await client.post("/api/v1/documents", headers=h, data={"entity_id": b["id"], "category_code": "INCOME"},
                            files={"file": ("big.pdf", io.BytesIO(b"%PDF-" + b"0" * (10 * 1024 * 1024)), "application/pdf")})
    assert big.status_code == 422 and big.json()["error"]["code"] == "FILE_TOO_LARGE"

    up = await client.post("/api/v1/documents", headers=h, data={"entity_id": b["id"], "category_code": "ID", "title": "National ID"},
                           files={"file": ("id.pdf", io.BytesIO(PDF), "application/pdf")})
    assert up.status_code == 201, up.text
    doc = up.json()["data"]
    v2 = await client.post(f"/api/v1/documents/{doc['id']}/versions", headers=h, data={"note": "Clearer scan"},
                           files={"file": ("id2.pdf", io.BytesIO(PDF + b"%v2"), "application/pdf")})
    assert v2.json()["data"]["current_version"] == 2 and len(v2.json()["data"]["versions"]) == 2

    link = (await client.post(f"/api/v1/documents/{doc['id']}/link", headers=h)).json()["data"]["url"]
    got = await client.get(link)
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    # AT-FIL-01: tampered or missing token is refused.
    assert (await client.get(link[:-4] + "0000")).status_code == 403
    assert (await client.get("/api/v1/documents/files/nothing")).status_code == 403

    log = (await client.get(f"/api/v1/documents/{doc['id']}/access-log", headers=h)).json()["data"]
    assert {"UPLOAD", "LINK", "DOWNLOAD"} <= {x["action"] for x in log}

    # Collateral Officer may view documents but not the RESTRICTED identity category.
    hc = await auth(client, "cltoff")
    assert (await client.post(f"/api/v1/documents/{doc['id']}/link", headers=hc)).status_code == 404
