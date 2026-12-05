"""Acceptance tests — PRD (§24.2.5) and CALC preview (FR-PRD-011, AT-ORG-01)."""
import pytest
from httpx import AsyncClient

from tests.conftest import auth


async def _product(client, h, code):
    rows = (await client.get("/api/v1/loan-products", headers=h)).json()["data"]
    p = next(r for r in rows if r["code"] == code)
    return (await client.get(f"/api/v1/loan-products/{p['id']}", headers=h)).json()["data"]


def version_body(**kw):
    body = {"effective_from": "2027-06-01", "limits": {"USD": {"min": "100", "max": "3000"}}, "min_term": 3, "max_term": 24,
            "interest_method": "REDUCING", "default_rate": "18", "min_rate": "12", "max_rate": "24", "day_count": "30/360",
            "frequencies": ["MONTHLY"], "amortisations": ["EQUAL_INSTALLMENT"]}
    body.update(kw)
    return body


@pytest.mark.asyncio
async def test_at_prd_02_invalid_combination(client: AsyncClient):
    h = await auth(client, "cranalyst")
    r = await client.post("/api/v1/loan-products", headers=h, json={
        "code": "BAD", "name_en": "Bad combo", "product_type": "PERSONAL",
        "version": version_body(interest_method="FLAT", amortisations=["EQUAL_PRINCIPAL"])})
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNSUPPORTED_METHOD_COMBINATION"
    r = await client.post("/api/v1/loan-products", headers=h, json={
        "code": "BAD2", "name_en": "Bad limits", "product_type": "PERSONAL",
        "version": version_body(min_term=24, max_term=3)})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_fr_prd_009_maker_checker_and_immutability(client: AsyncClient):
    """FR-PRD-009 / BR-PRD-002: second-user approval; active versions are immutable; v1 superseded by v2."""
    hm = await auth(client, "cranalyst")
    r = await client.post("/api/v1/loan-products", headers=hm, json={
        "code": "EMP", "name_en": "Employee Loan", "product_type": "EMPLOYEE", "version": version_body()})
    assert r.status_code == 201, r.text
    p = r.json()["data"]
    v1 = p["versions"][0]
    assert v1["status"] == "DRAFT"
    sub = await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v1['id']}/submit", headers=hm)
    assert sub.status_code == 200 and sub.json()["data"]["status"] == "PENDING_APPROVAL"

    # Maker cannot approve (no permission), and an approver who drafted it cannot either.
    assert (await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v1['id']}/approve", json={}, headers=hm)).status_code == 403
    ha = await auth(client, "credappr")
    ok = await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v1['id']}/approve", json={"reason": "OK"}, headers=ha)
    assert ok.status_code == 200 and ok.json()["data"]["status"] == "ACTIVE"

    # Editing the ACTIVE version is rejected.
    edit = await client.put(f"/api/v1/loan-products/{p['id']}/versions/{v1['id']}", headers=hm,
                            json={**version_body(default_rate="20"), "row_version": ok.json()["data"]["row_version"]})
    assert edit.status_code == 409 and edit.json()["error"]["code"] == "VERSION_IMMUTABLE"

    # A2: new version for future applications; approving it supersedes v1, whose terms are unchanged.
    v2 = (await client.post(f"/api/v1/loan-products/{p['id']}/versions", headers=hm)).json()["data"]
    assert v2["version_no"] == 2 and v2["status"] == "DRAFT"
    upd = await client.put(f"/api/v1/loan-products/{p['id']}/versions/{v2['id']}", headers=hm,
                           json={**version_body(default_rate="20"), "row_version": v2["row_version"]})
    assert upd.status_code == 200
    await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v2['id']}/submit", headers=hm)
    await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v2['id']}/approve", json={}, headers=ha)
    full = (await client.get(f"/api/v1/loan-products/{p['id']}", headers=hm)).json()["data"]
    by_no = {v["version_no"]: v for v in full["versions"]}
    assert by_no[1]["status"] == "SUPERSEDED" and by_no[1]["default_rate"] == "18.0000"
    assert by_no[2]["status"] == "ACTIVE" and by_no[2]["default_rate"] == "20.0000"


@pytest.mark.asyncio
async def test_owner_who_drafted_cannot_approve(client: AsyncClient):
    ho = await auth(client, "owner")
    r = await client.post("/api/v1/loan-products", headers=ho, json={
        "code": "OWN", "name_en": "Owner Draft", "product_type": "PERSONAL", "version": version_body()})
    p = r.json()["data"]
    v = p["versions"][0]
    await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v['id']}/submit", headers=ho)
    r = await client.post(f"/api/v1/loan-products/{p['id']}/versions/{v['id']}/approve", json={}, headers=ho)
    assert r.status_code == 403 and r.json()["error"]["code"] == "SOD_VIOLATION"


@pytest.mark.asyncio
async def test_seeded_pending_version_and_retire(client: AsyncClient):
    h = await auth(client, "credappr")
    pl = await _product(client, h, "PL")
    assert pl["current_version"]["version_no"] == 1 and pl["open_version"]["status"] == "PENDING_APPROVAL"
    agr = await _product(client, await auth(client, "owner"), "AGR")
    assert (await client.post(f"/api/v1/loan-products/{agr['id']}/retire", json={"reason": "Season over"},
                              headers=await auth(client, "cranalyst"))).status_code == 403
    r = await client.post(f"/api/v1/loan-products/{agr['id']}/retire", json={"reason": "Season over"},
                          headers=await auth(client, "owner"))
    assert r.json()["data"]["status"] == "RETIRED"


@pytest.mark.asyncio
async def test_calculator_preview_and_policy(client: AsyncClient):
    h = await auth(client, "loanoff")
    r = await client.post("/api/v1/calculations/schedule-preview", headers=h, json={
        "principal": "1200", "term": 12, "annual_rate": "18", "interest_method": "REDUCING",
        "amortisation": "EQUAL_INSTALLMENT", "day_count": "30/360", "frequency": "MONTHLY", "disbursement_date": "2027-01-05"})
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["regular_installment"] == "110.02" and d["total_interest"] == "120.20"
    assert d["warnings"] == []

    pl = await _product(client, h, "PL")
    r = await client.post("/api/v1/calculations/schedule-preview", headers=h, json={
        "principal": "9000", "term": 12, "disbursement_date": "2027-01-05",
        "product_version_id": pl["current_version"]["id"]})
    codes = {x["code"] for x in r.json()["data"]["policy_exceptions"]}
    assert "PRINCIPAL_OUT_OF_RANGE" in codes

    bad = await client.post("/api/v1/calculations/schedule-preview", headers=h, json={
        "principal": "1000", "term": 6, "annual_rate": "24", "interest_method": "FLAT", "amortisation": "EQUAL_PRINCIPAL",
        "day_count": "30/360", "frequency": "MONTHLY", "disbursement_date": "2027-01-05"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "UNSUPPORTED_METHOD_COMBINATION"


@pytest.mark.asyncio
async def test_at_org_01_holiday_calendar_missing(client: AsyncClient):
    """AT-ORG-01: a schedule running into an unconfirmed year carries HOLIDAY_CALENDAR_MISSING."""
    h = await auth(client, "loanoff")
    r = await client.post("/api/v1/calculations/schedule-preview", headers=h, json={
        "principal": "1200", "term": 12, "annual_rate": "18", "interest_method": "REDUCING", "calendar_code": "KH-DEFAULT",
        "amortisation": "EQUAL_INSTALLMENT", "day_count": "30/360", "frequency": "MONTHLY", "disbursement_date": "2029-03-05"})
    d = r.json()["data"]
    assert "HOLIDAY_CALENDAR_MISSING" in d["warnings"] and 2029 in d["holiday_calendar"]["missing_years"]
    # A KH-DEFAULT holiday moves the payment date: 14 Apr 2027 (Khmer New Year) → 19 Apr 2027 (Mon) after 14-16 Apr + weekend.
    r = await client.post("/api/v1/calculations/schedule-preview", headers=h, json={
        "principal": "1200", "term": 3, "annual_rate": "18", "interest_method": "REDUCING", "calendar_code": "KH-DEFAULT",
        "amortisation": "EQUAL_INSTALLMENT", "day_count": "30/360", "frequency": "MONTHLY", "disbursement_date": "2027-03-14"})
    first = r.json()["data"]["installments"][0]
    assert first["due_date"] == "2027-04-14" and first["payment_due_date"] == "2027-04-19"
