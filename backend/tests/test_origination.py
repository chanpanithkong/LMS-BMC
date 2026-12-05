"""Acceptance tests — APP, CRA, AGR, CLT (§24.2 phase 3)."""
import io
import itertools
import uuid
import json
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.auth import User
from app.models.origination import GeneratedDocument
from tests.conftest import auth

ADDRESS = {"village": "Phum 2", "commune": "Tonle Basak", "district": "Chamkar Mon", "province": "Phnom Penh"}
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
_seq = itertools.count(1)
API = "/api/v1"


def code(r):
    return r.json()["error"]["code"]


async def new_borrower(client, h) -> dict:
    n = next(_seq)
    body = {"borrower_type": "INDIVIDUAL", "name_en": f"Origination Person {n}", "name_km": "អ្នកខ្ចី", "phone": f"0156{n:05d}",
            "id_type": "NATIONAL_ID", "id_number": f"7{n:08d}", "date_of_birth": "1987-03-0%d" % (n % 9 + 1), "address": ADDRESS}
    r = await client.post(f"{API}/borrowers", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def upload(client, h, borrower_id, category):
    r = await client.post(f"{API}/documents", headers=h, data={"entity_id": borrower_id, "category_code": category},
                          files={"file": (f"{category.lower()}.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 201, r.text


async def product(client, h, code_="PL") -> dict:
    rows = (await client.get(f"{API}/loan-products", headers=h)).json()["data"]
    return next(p for p in rows if p["code"] == code_)


async def draft(client, h, amount="1200", term=12, docs=("ID", "INCOME"), **kw) -> dict:
    b = await new_borrower(client, h)
    for c in docs:
        await upload(client, h, b["id"], c)
    p = await product(client, h)
    body = {"borrower_id": b["id"], "product_id": p["id"], "amount": amount, "term": term, "purpose": "Buy stock for the shop",
            "monthly_income": "800", "monthly_expenses": "300", "existing_installments": "150"}
    body.update(kw)
    r = await client.post(f"{API}/loan-applications", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def to_assessment(client, app_id):
    lo, bm = await auth(client, "loanoff"), await auth(client, "brmgr")
    r = await client.post(f"{API}/loan-applications/{app_id}/submit", headers=lo)
    assert r.status_code == 200, r.text
    assert (await client.post(f"{API}/loan-applications/{app_id}/start-review", headers=bm)).status_code == 200
    r = await client.post(f"{API}/loan-applications/{app_id}/complete-review", headers=bm)
    assert r.status_code == 200, r.text
    return r.json()["data"]


ASSESS = {"monthly_income": "800", "monthly_expenses": "300", "existing_installments": "150", "risk_grade": "B",
          "recommendation": "APPROVE", "rationale": "Stable income from the shop; DSR within policy",
          "checklist": [{"item": "Visited the business", "done": True}]}


async def to_approval(client, app_id, analyst="cranalyst"):
    h = await auth(client, analyst)
    r = await client.put(f"{API}/loan-applications/{app_id}/assessment", json=ASSESS, headers=h)
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/loan-applications/{app_id}/assessment/submit", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def approved_loan(client, **kw) -> tuple[dict, dict]:
    lo = await auth(client, "loanoff")
    a = await draft(client, lo, **kw)
    await to_assessment(client, a["id"])
    await to_approval(client, a["id"])
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE", "reason": "OK"},
                          headers=await auth(client, "credappr"))
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["status"] == "APPROVED" and d["loan_id"]
    loan = (await client.get(f"{API}/loans/{d['loan_id']}", headers=lo)).json()["data"]
    return d, loan


# ----------------------------------------------------------------------------- APP
@pytest.mark.asyncio
async def test_at_app_01_amount_out_of_range(client: AsyncClient):
    h = await auth(client, "loanoff")
    a = await draft(client, h, amount="6000")
    r = await client.post(f"{API}/loan-applications/{a['id']}/submit", headers=h)
    assert r.status_code == 422 and code(r) == "AMOUNT_OUT_OF_RANGE"
    assert (await client.get(f"{API}/loan-applications/{a['id']}", headers=h)).json()["data"]["status"] == "DRAFT"


@pytest.mark.asyncio
async def test_at_app_02_missing_income_document(client: AsyncClient):
    h = await auth(client, "loanoff")
    a = await draft(client, h, docs=("ID",))
    assert (await client.post(f"{API}/loan-applications/{a['id']}/submit", headers=h)).status_code == 200
    bm = await auth(client, "brmgr")
    await client.post(f"{API}/loan-applications/{a['id']}/start-review", headers=bm)
    r = await client.post(f"{API}/loan-applications/{a['id']}/complete-review", headers=bm)
    assert r.status_code == 409 and code(r) == "MISSING_REQUIRED_DOCUMENTS"
    assert r.json()["error"]["details"]["missing"] == ["INCOME"]
    # A waiver with a reason by a different user unblocks it (BR-APP-002).
    r = await client.post(f"{API}/loan-applications/{a['id']}/waive-document", json={"code": "INCOME", "reason": "Pension letter seen"},
                          headers=bm)
    assert r.status_code == 200, r.text
    assert (await client.post(f"{API}/loan-applications/{a['id']}/complete-review", headers=bm)).status_code == 200


@pytest.mark.asyncio
async def test_at_app_03_versions_preserved_after_resubmission(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo, amount="1200", term=12)
    await to_assessment(client, a["id"])
    await to_approval(client, a["id"])
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "REJECT", "reason": "Reduce the amount"},
                          headers=await auth(client, "credappr"))
    assert r.status_code == 200 and r.json()["data"]["status"] == "REJECTED"
    assert (await client.post(f"{API}/loan-applications/{a['id']}/resubmit", headers=lo)).json()["data"]["status"] == "DRAFT"
    d = (await client.get(f"{API}/loan-applications/{a['id']}", headers=lo)).json()["data"]
    r = await client.patch(f"{API}/loan-applications/{a['id']}", json={"row_version": d["row_version"], "amount": "1000"}, headers=lo)
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/loan-applications/{a['id']}/submit", headers=lo)
    assert r.status_code == 200, r.text
    versions = sorted(r.json()["data"]["versions"], key=lambda v: v["version_no"])
    assert [(v["version_no"], Decimal(v["snapshot"]["amount"]), v["snapshot"]["term"]) for v in versions] == \
        [(1, Decimal("1200"), 12), (2, Decimal("1000"), 12)]
    assert r.json()["data"]["reference"] == d["reference"]


@pytest.mark.asyncio
async def test_draft_edit_only_in_draft_and_stale_record(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo)
    r = await client.patch(f"{API}/loan-applications/{a['id']}", json={"row_version": a["row_version"] + 5, "amount": "900"}, headers=lo)
    assert r.status_code == 409 and code(r) == "STALE_RECORD"
    await client.post(f"{API}/loan-applications/{a['id']}/submit", headers=lo)
    r = await client.patch(f"{API}/loan-applications/{a['id']}", json={"row_version": a["row_version"] + 1, "amount": "900"}, headers=lo)
    assert r.status_code == 409 and code(r) == "APPLICATION_NOT_EDITABLE"


# ----------------------------------------------------------------------------- CRA
@pytest.mark.asyncio
async def test_at_cra_03_dsr(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo)
    await to_assessment(client, a["id"])
    h = await auth(client, "cranalyst")
    r = await client.put(f"{API}/loan-applications/{a['id']}/assessment", json=ASSESS, headers=h)
    assert r.status_code == 200, r.text
    s = r.json()["data"]["assessments"][-1]
    assert Decimal(s["proposed_installment"]) == Decimal("110.02")
    assert Decimal(s["dsr_pct"]) == Decimal("32.50")


@pytest.mark.asyncio
async def test_at_cra_01_escalation_above_limit(client: AsyncClient):
    async with AsyncSessionLocal() as db:
        u = (await db.execute(select(User).where(User.username == "credappr"))).scalar_one()
        u.approval_limit_usd = Decimal("2000")
        await db.commit()
    try:
        lo = await auth(client, "loanoff")
        a = await draft(client, lo, amount="3000", monthly_income="2500")
        await to_assessment(client, a["id"])
        h = await auth(client, "cranalyst")
        body = dict(ASSESS, monthly_income="2500")
        assert (await client.put(f"{API}/loan-applications/{a['id']}/assessment", json=body, headers=h)).status_code == 200
        assert (await client.post(f"{API}/loan-applications/{a['id']}/assessment/submit", headers=h)).status_code == 200
        r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"},
                              headers=await auth(client, "credappr"))
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["status"] == "PENDING_APPROVAL" and d["loan_id"] is None
        assert d["decisions"][-1]["level_no"] == 1 and d["decisions"][-1]["outcome"] == "ESCALATED"
        # The same approver cannot decide the next level.
        r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"},
                              headers=await auth(client, "credappr"))
        assert r.status_code == 403 and code(r) == "SOD_VIOLATION"
        r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"},
                              headers=await auth(client, "owner"))
        assert r.status_code == 200 and r.json()["data"]["status"] == "APPROVED"
        assert r.json()["data"]["decisions"][-1]["level_no"] == 2
    finally:
        async with AsyncSessionLocal() as db:
            u = (await db.execute(select(User).where(User.username == "credappr"))).scalar_one()
            u.approval_limit_usd = Decimal("10000")
            await db.commit()


@pytest.mark.asyncio
async def test_at_cra_02_analyst_cannot_approve(client: AsyncClient):
    """The analyst also holds approval rights (admin): approving their own assessment is refused."""
    lo = await auth(client, "loanoff")
    a = await draft(client, lo)
    await to_assessment(client, a["id"])
    await to_approval(client, a["id"], analyst="admin")
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"},
                          headers=await auth(client, "admin"))
    assert r.status_code == 403 and code(r) == "SOD_VIOLATION"
    # Creator is refused too.
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"}, headers=lo)
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_policy_exception_blocks_final_approval(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo, rate="26")  # PL range 12–24 %
    await to_assessment(client, a["id"])
    d = await to_approval(client, a["id"])
    exc = next(e for e in d["exceptions"] if e["code"] == "RATE_OUT_OF_RANGE")
    ca = await auth(client, "credappr")
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"}, headers=ca)
    assert r.status_code == 409 and code(r) == "EXCEPTION_NOT_APPROVED"
    ow = await auth(client, "owner")
    r = await client.post(f"{API}/loan-applications/{a['id']}/exceptions/{exc['id']}/decide",
                          json={"approve": True, "reason": "Long-standing customer"}, headers=ow)
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"}, headers=ca)
    assert r.status_code == 200 and r.json()["data"]["status"] == "APPROVED"


# ----------------------------------------------------------------------------- AGR
@pytest.mark.asyncio
async def test_at_agr_02_agreement_data_equals_terms_and_at_agr_01_immutable(client: AsyncClient):
    _, loan = await approved_loan(client, amount="1200", term=12)
    lo = await auth(client, "loanoff")
    assert loan["status"] == "PENDING_ACCEPTANCE"
    r = await client.post(f"{API}/loans/{loan['id']}/accept-terms", headers=lo)
    assert r.status_code == 409 and code(r) == "AGREEMENT_NOT_EXECUTED"
    r = await client.post(f"{API}/loans/{loan['id']}/documents", json={"doc_type": "LOAN_AGREEMENT", "language": "BILINGUAL"},
                          headers=lo)
    assert r.status_code == 201, r.text
    doc = r.json()["data"]
    async with AsyncSessionLocal() as db:
        snap = (await db.execute(select(GeneratedDocument).where(GeneratedDocument.id == uuid.UUID(doc["id"])))).scalar_one().data_snapshot
    assert snap["principal"] == "1,200.00" and snap["rate"] == "18" and snap["interest_method"].lower().startswith("reducing")
    assert snap["installment_count"] == 12 and snap["installment"] == "110.02" and snap["last_installment"] == "109.98"
    f = await client.get(f"{API}/loans/{loan['id']}/documents/{doc['id']}/file", headers=lo)
    assert f.status_code == 200 and f.content.startswith(b"%PDF")

    signers = json.dumps([{"name": "Borrower", "role": "BORROWER"}])
    r = await client.post(f"{API}/loans/{loan['id']}/documents/{doc['id']}/execute", headers=lo,
                          data={"method": "WET", "signed_on": date.today().isoformat(), "signatories": signers},
                          files={"file": ("signed.pdf", io.BytesIO(PDF + b"signed"), "application/pdf")})
    assert r.status_code == 200, r.text
    h1 = next(d for d in r.json()["data"]["documents"] if d["id"] == doc["id"])["executed_sha256"]
    r = await client.post(f"{API}/loans/{loan['id']}/documents/{doc['id']}/execute", headers=lo,
                          data={"method": "WET", "signed_on": date.today().isoformat(), "signatories": signers},
                          files={"file": ("other.pdf", io.BytesIO(PDF + b"different"), "application/pdf")})
    assert r.status_code == 409 and code(r) == "DOCUMENT_ALREADY_EXECUTED"
    after = (await client.get(f"{API}/loans/{loan['id']}", headers=lo)).json()["data"]
    assert next(d for d in after["documents"] if d["id"] == doc["id"])["executed_sha256"] == h1
    r = await client.post(f"{API}/loans/{loan['id']}/accept-terms", headers=lo)
    assert r.status_code == 200 and r.json()["data"]["status"] == "ACCEPTED"
    r = await client.post(f"{API}/loans/{loan['id']}/documents", json={"doc_type": "LOAN_AGREEMENT", "language": "EN"}, headers=lo)
    assert r.status_code == 409 and code(r) == "AGREEMENT_LOCKED"


@pytest.mark.asyncio
async def test_template_maker_checker(client: AsyncClient):
    bm, ow = await auth(client, "brmgr"), await auth(client, "owner")
    r = await client.post(f"{API}/document-templates", headers=bm, json={
        "doc_type": "REPAYMENT_SCHEDULE", "language": "EN", "title_en": "Repayment Schedule",
        "body_en": "Schedule for {{account_no}}", "body_km": ""})
    assert r.status_code == 201, r.text
    t = r.json()["data"]
    assert t["version_no"] == 2 and t["status"] == "DRAFT"
    assert (await client.post(f"{API}/document-templates/{t['id']}/submit", headers=bm)).status_code == 200
    r = await client.post(f"{API}/document-templates/{t['id']}/approve", headers=bm, json={})
    assert r.status_code == 403 and code(r) == "SOD_VIOLATION"
    r = await client.post(f"{API}/document-templates/{t['id']}/approve", headers=ow, json={"reason": "Checked"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "APPROVED"
    r = await client.put(f"{API}/document-templates/{t['id']}", headers=bm, json={
        "doc_type": "REPAYMENT_SCHEDULE", "language": "EN", "title_en": "Changed", "body_en": "x", "body_km": ""})
    assert r.status_code == 409 and code(r) == "VERSION_IMMUTABLE"


# ----------------------------------------------------------------------------- CLT
async def register_asset(client, h, ctype, ident, value="3000") -> dict:
    r = await client.post(f"{API}/collateral", headers=h, json={
        "collateral_type": ctype, "identifier": ident, "description": f"{ctype} {ident}", "owner_name": "Owner Name"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]
    r = await client.post(f"{API}/collateral/{a['id']}/valuations", headers=h, json={
        "value": value, "currency": "USD", "valuation_date": date.today().isoformat(), "method": "MARKET_COMPARISON",
        "valuer": "Branch valuer"})
    assert r.status_code == 201, r.text
    return r.json()["data"]


@pytest.mark.asyncio
async def test_collateral_register_unique_and_valuation_date(client: AsyncClient):
    h = await auth(client, "loanoff")
    a = await register_asset(client, h, "VEHICLE", "2A-1234")
    assert a["code"].startswith("CL-") and a["current_value"] == "3000.00"
    r = await client.post(f"{API}/collateral", headers=h, json={
        "collateral_type": "VEHICLE", "identifier": "2a-1234", "description": "Same car", "owner_name": "X Y"})
    assert r.status_code == 409 and code(r) == "COLLATERAL_IDENTIFIER_EXISTS"
    r = await client.post(f"{API}/collateral/{a['id']}/valuations", headers=h, json={
        "value": "100", "currency": "USD", "valuation_date": "2099-01-01", "method": "MARKET_COMPARISON", "valuer": "Valuer X"})
    assert r.status_code == 422 and code(r) == "VALUATION_DATE_IN_FUTURE"


@pytest.mark.asyncio
async def test_at_clt_01_release_blocked_while_obligations_outstanding(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo, amount="1200")
    asset = await register_asset(client, lo, "MOTORCYCLE", "PP-1B-0101", "900")
    r = await client.post(f"{API}/loan-applications/{a['id']}/collateral", headers=lo,
                          json={"asset_id": asset["id"], "pledged_value": "900"})
    assert r.status_code == 201, r.text
    await to_assessment(client, a["id"])
    await to_approval(client, a["id"])
    r = await client.post(f"{API}/loan-applications/{a['id']}/decision", json={"decision": "APPROVE"},
                          headers=await auth(client, "credappr"))
    assert r.status_code == 200, r.text
    ct = await auth(client, "cltoff")
    got = (await client.get(f"{API}/collateral/{asset['id']}", headers=ct)).json()["data"]
    assert got["status"] == "PLEDGED" and got["open_obligations"]
    r = await client.post(f"{API}/collateral/{asset['id']}/release-request", headers=ct, json={"reason": "Borrower asks"})
    assert r.status_code == 409 and code(r) == "OBLIGATIONS_OUTSTANDING"
    r = await client.post(f"{API}/collateral/{asset['id']}/release", headers=ct, json={"received_by": "Borrower"})
    assert r.status_code == 409
    # Exceptional release: requested, then authorised by someone else with authority.
    r = await client.post(f"{API}/collateral/{asset['id']}/release-request", headers=ct,
                          json={"reason": "Replaced by a deposit", "exception": True})
    assert r.status_code == 200 and r.json()["data"]["release_exception"] is True
    r = await client.post(f"{API}/collateral/{asset['id']}/release-authorise", headers=await auth(client, "brmgr"),
                          json={"reason": "Deposit received"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "RELEASE_AUTHORISED"
    r = await client.post(f"{API}/collateral/{asset['id']}/release", headers=ct, json={"received_by": "Borrower"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "RELEASED"


@pytest.mark.asyncio
async def test_at_clt_02_double_pledge_prevented(client: AsyncClient):
    lo = await auth(client, "loanoff")
    first = await draft(client, lo)
    asset = await register_asset(client, lo, "LAND_TITLE", "T-555", "20000")
    assert (await client.post(f"{API}/loan-applications/{first['id']}/collateral", headers=lo,
                              json={"asset_id": asset["id"], "pledged_value": "5000"})).status_code == 201
    second = await draft(client, lo)
    r = await client.post(f"{API}/loan-applications/{second['id']}/collateral", headers=lo,
                          json={"asset_id": asset["id"], "pledged_value": "5000"})
    assert r.status_code == 409 and code(r) == "COLLATERAL_ALREADY_PLEDGED"
    r = await client.post(f"{API}/collateral/{asset['id']}/cross-collateral", headers=await auth(client, "brmgr"),
                          json={"reason": "Value covers both loans"})
    assert r.status_code == 200
    r = await client.post(f"{API}/loan-applications/{second['id']}/collateral", headers=lo,
                          json={"asset_id": asset["id"], "pledged_value": "5000"})
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_guarantor_linked_with_masked_id(client: AsyncClient):
    lo = await auth(client, "loanoff")
    a = await draft(client, lo)
    r = await client.post(f"{API}/loan-applications/{a['id']}/guarantors", headers=lo, json={
        "relationship": "Sibling", "scope": "FULL",
        "guarantor": {"name_en": "Guarantor One", "phone": "012777888", "id_type": "NATIONAL_ID", "id_number": "123456789"}})
    assert r.status_code == 201, r.text
    g = r.json()["data"]["guarantor"]
    assert g["id_masked"].endswith("6789") and "id_number" not in g
    d = (await client.get(f"{API}/loan-applications/{a['id']}", headers=lo)).json()["data"]
    assert len(d["guarantors"]) == 1


@pytest.mark.asyncio
async def test_submit_uses_version_in_force_when_next_version_is_future_dated(client: AsyncClient):
    """A version approved for a future date marks v1 superseded, but v1 stays in force until then."""
    from app.models.products import LoanProduct, LoanProductVersion

    async with AsyncSessionLocal() as db:
        pl = (await db.execute(select(LoanProduct).where(LoanProduct.code == "PL"))).scalar_one()
        v1 = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.product_id == pl.id,
                                                                 LoanProductVersion.version_no == 1))).scalar_one()
        v1.status = "SUPERSEDED"
        await db.commit()
    try:
        h = await auth(client, "loanoff")
        a = await draft(client, h)
        r = await client.post(f"{API}/loan-applications/{a['id']}/submit", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["data"]["versions"][-1]["snapshot"]["product_version_no"] == 1
    finally:
        async with AsyncSessionLocal() as db:
            v1 = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == v1.id))).scalar_one()
            v1.status = "ACTIVE"
            await db.commit()


@pytest.mark.asyncio
async def test_comments_withdraw_and_expiry(client: AsyncClient):
    """FR-APP-009 credit-only comments, FR-APP-010 withdrawal, FR-APP-011 expiry of idle Pending Documents files."""
    from datetime import datetime, timedelta, timezone
    from app.models.origination import LoanApplication

    lo, bm, ca = await auth(client, "loanoff"), await auth(client, "brmgr"), await auth(client, "cranalyst")
    a = await draft(client, lo)
    r = await client.post(f"{API}/loan-applications/{a['id']}/comments", headers=lo, json={"body": "Internal", "visibility": "CREDIT"})
    assert r.status_code == 422
    assert (await client.post(f"{API}/loan-applications/{a['id']}/comments", headers=lo, json={"body": "Called borrower"})).status_code == 201
    assert (await client.post(f"{API}/loan-applications/{a['id']}/comments", headers=ca,
                              json={"body": "Check bank statement", "visibility": "CREDIT"})).status_code == 201
    seen = [c["body"] for c in (await client.get(f"{API}/loan-applications/{a['id']}", headers=lo)).json()["data"]["comments"]]
    assert seen == ["Called borrower"]

    r = await client.post(f"{API}/loan-applications/{a['id']}/withdraw", headers=lo, json={"reason": "Borrower changed plans"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "WITHDRAWN"

    b = await draft(client, lo)
    r = await client.post(f"{API}/loan-applications/{b['id']}/submit", headers=lo)
    assert r.status_code == 200
    ref = r.json()["data"]["reference"]
    assert (await client.post(f"{API}/loan-applications/{b['id']}/start-review", headers=bm)).status_code == 200
    r = await client.post(f"{API}/loan-applications/{b['id']}/request-documents", headers=bm, json={"reason": "Need land title copy"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "PENDING_DOCUMENTS"
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(LoanApplication).where(LoanApplication.id == uuid.UUID(b["id"])))).scalar_one()
        row.last_activity_at = datetime.now(timezone.utc) - timedelta(days=45)
        await db.commit()
    r = await client.post(f"{API}/loan-applications/run-expiry", headers=bm)
    assert r.status_code == 200 and ref in r.json()["data"]["expired"]
    got = (await client.get(f"{API}/loan-applications/{b['id']}", headers=lo)).json()["data"]
    assert got["status"] == "EXPIRED"


@pytest.mark.asyncio
async def test_collateral_verify_movement_substitute_and_guarantee_release(client: AsyncClient):
    """FR-CLT-002 verification, FR-CLT-005 custody movements, FR-CLT-007 substitution, FR-CLT-010 guarantee release."""
    lo, ct, bm = await auth(client, "loanoff"), await auth(client, "cltoff"), await auth(client, "brmgr")
    old = await register_asset(client, lo, "VEHICLE", f"V-{uuid.uuid4().hex[:6]}")
    new = await register_asset(client, lo, "VEHICLE", f"V-{uuid.uuid4().hex[:6]}")
    r = await client.post(f"{API}/collateral/{old['id']}/verify", headers=ct, json={"result": "VERIFIED", "evidence": "Card checked at cadastral office"})
    assert r.status_code == 200, r.text
    r = await client.post(f"{API}/collateral/{old['id']}/movements", headers=ct,
                          json={"movement": "IN", "to_location": "Branch safe", "responsible": "Custodian"})
    assert r.status_code == 201, r.text
    a = await draft(client, lo)
    assert (await client.post(f"{API}/loan-applications/{a['id']}/collateral", headers=lo,
                              json={"asset_id": old["id"], "pledged_value": "2000"})).status_code == 201
    r = await client.post(f"{API}/collateral/{old['id']}/substitute", headers=bm,
                          json={"new_asset_id": new["id"], "reason": "Borrower sold the first vehicle"})
    assert r.status_code == 200, r.text
    assert (await client.get(f"{API}/collateral/{old['id']}", headers=lo)).json()["data"]["status"] == "SUBSTITUTED"
    d = (await client.get(f"{API}/loan-applications/{a['id']}", headers=lo)).json()["data"]
    assert [c["asset_id"] for c in d["collateral"] if c["status"] != "SUBSTITUTED"] == [new["id"]]

    r = await client.post(f"{API}/loan-applications/{a['id']}/guarantors", headers=lo, json={
        "relationship": "Parent", "scope": "FULL", "guarantor": {"name_en": "Guarantor Two", "phone": "012999000"}})
    assert r.status_code == 201, r.text
    link_id = r.json()["data"]["link_id"]
    r = await client.post(f"{API}/guarantee-links/{link_id}/release", headers=lo, json={"reason": "Amendment"})
    assert r.status_code == 403
    r = await client.post(f"{API}/guarantee-links/{link_id}/release", headers=bm, json={"reason": "Approved amendment"})
    assert r.status_code == 200 and r.json()["data"]["basis"] == "AMENDMENT"
