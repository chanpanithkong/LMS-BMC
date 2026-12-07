"""Demo data: python scripts/seed_demo.py [--from pipeline|approved|active|restructured|closed|writeoff|pawn]

Creates about 30 demo borrowers and walks their loans through every stage, using the real API so schedules, journals,
audit entries and balances are all consistent:
  pipeline  - draft, submitted, under review, credit assessment, pending approval, rejected
  approved  - offer awaiting acceptance, terms accepted, disbursement requested
  active    - just disbursed, repaying on time, overdue (10 / 35 / 70 / 120 days), restructured
  closed    - paid in full, settled early, written off
Past dates are produced by moving the approval date back and paying installments on their due dates; the repayment
backdate window is widened while the script runs and restored afterwards. Refuses to run in production.
Run it with the API stopped (SQLite allows one writer).
"""
import asyncio
import io
import json
import os
import random
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

os.environ.setdefault("LOGIN_RATE_PER_MIN", "1000")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

API = "/api/v1"
TODAY = date.today()
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PASSWORDS = {"owner": "Owner@2026!", "brmgr": "Brmgr@2026!", "loanoff": "Loanoff@2026!", "cranalyst": "Cranalyst@2026!",
             "credappr": "Credappr@2026!", "cashier": "Cashier@2026!", "acct": "Acct@2026!",
             "cltoff": "Cltoff@2026!"}

PEOPLE = [  # (English name, Khmer name, gender, occupation, province, district, commune)
    ("Sokha Chan", "ចាន់ សុខា", "FEMALE", "Grocery shop owner", "Phnom Penh", "Chamkar Mon", "Tonle Basak"),
    ("Dara Sok", "សុខ ដារ៉ា", "MALE", "Tuk-tuk driver", "Phnom Penh", "Daun Penh", "Phsar Thmei"),
    ("Srey Mom Keo", "កែវ ស្រីមុំ", "FEMALE", "Tailor", "Phnom Penh", "Toul Kork", "Boeung Kak"),
    ("Vuthy Lim", "លឹម វុធី", "MALE", "Mechanic", "Kandal", "Ta Khmau", "Takhmao"),
    ("Chantha Heng", "ហេង ចន្ធា", "FEMALE", "Market vendor (vegetables)", "Phnom Penh", "Meanchey", "Steung Meanchey"),
    ("Rithy Phan", "ផាន់ រិទ្ធី", "MALE", "Garment factory supervisor", "Phnom Penh", "Por Sen Chey", "Chaom Chau"),
    ("Bopha Meas", "មាស បុប្ផា", "FEMALE", "Beauty salon owner", "Siem Reap", "Siem Reap", "Svay Dangkum"),
    ("Kosal Nhem", "ញ៉ែម កុសល", "MALE", "Rice farmer", "Battambang", "Sangkae", "Ou Dambang"),
    ("Sreyneang Ouk", "អ៊ុក ស្រីនាង", "FEMALE", "Teacher", "Kampong Cham", "Kampong Cham", "Veal Vong"),
    ("Pisey Tep", "ទេព ពិសី", "FEMALE", "Coffee stall owner", "Phnom Penh", "Sen Sok", "Phnom Penh Thmei"),
    ("Samnang Yim", "យឹម សំណាង", "MALE", "Motorbike repair shop", "Kandal", "Kien Svay", "Kokir"),
    ("Malis Prak", "ប្រាក់ ម្លិះ", "FEMALE", "Fish seller", "Kampot", "Kampot", "Kampong Kandal"),
    ("Visal Chea", "ជា វិសាល", "MALE", "Construction worker", "Phnom Penh", "Dangkao", "Prey Sa"),
    ("Thida Seng", "សេង ធីតា", "FEMALE", "Online clothes seller", "Phnom Penh", "Chbar Ampov", "Nirouth"),
    ("Makara Kim", "គឹម មករា", "MALE", "Pig farmer", "Takeo", "Doun Kaev", "Roka Knong"),
    ("Sophal Nuon", "នួន សុផល", "MALE", "Taxi driver", "Siem Reap", "Siem Reap", "Sala Kamraeuk"),
    ("Leakhena Sun", "ស៊ុន លក្ខិណា", "FEMALE", "Nurse", "Phnom Penh", "Toul Kork", "Toek L'ak"),
    ("Chenda Ros", "រស់ ចិន្តា", "FEMALE", "Bakery owner", "Battambang", "Battambang", "Svay Por"),
    ("Vannak Hong", "ហុង វណ្ណៈ", "MALE", "Electrician", "Phnom Penh", "Mean Chey", "Boeng Tumpun"),
    ("Sreypov Long", "ឡុង ស្រីពៅ", "FEMALE", "Noodle shop owner", "Kampong Cham", "Kampong Cham", "Boeung Kok"),
    ("Kimsan Pov", "ពៅ គឹមសាន", "MALE", "Phone repair stall", "Phnom Penh", "Daun Penh", "Wat Phnom"),
    ("Raksmey Chhay", "ឆាយ រស្មី", "FEMALE", "Rice wholesaler", "Battambang", "Sangkae", "Kampong Preah"),
    ("Bunthoeun So", "សូ ប៊ុនធឿន", "MALE", "Fruit orchard farmer", "Kampot", "Tuek Chhou", "Kaoh Touch"),
    ("Navy Khun", "ឃុន ណាវី", "FEMALE", "Pharmacy assistant", "Siem Reap", "Siem Reap", "Slor Kram"),
    ("Sambo Ly", "លី សម្បូរ", "MALE", "Delivery rider", "Phnom Penh", "Sen Sok", "Toek Thla"),
    ("Kanha Chhim", "ឈឹម កញ្ញា", "FEMALE", "Cosmetics seller", "Phnom Penh", "Chamkar Mon", "Boeng Keng Kang"),
    ("Piseth Mao", "ម៉ៅ ពិសិដ្ឋ", "MALE", "Carpenter", "Kandal", "Ta Khmau", "Prek Ho"),
    ("Sothea Vong", "វង្ស សុធា", "FEMALE", "Laundry service", "Phnom Penh", "Toul Kork", "Phsar Depou"),
    ("Ratana Pich", "ពេជ្រ រតនា", "FEMALE", "Souvenir shop", "Siem Reap", "Siem Reap", "Svay Dangkum"),
    ("Heng Sarun", "សារុន ហេង", "MALE", "Water delivery business", "Takeo", "Doun Kaev", "Baray"),
    ("Sovann Keat", "កេត សុវណ្ណ", "MALE", "Hardware store owner", "Kampong Cham", "Kampong Cham", "Sambuor Meas"),
    ("Mealea Hun", "ហ៊ុន មាលា", "FEMALE", "Restaurant cook", "Phnom Penh", "Daun Penh", "Chey Chumneah"),
]
PURPOSES = ["Buy stock for the shop", "Repair the motorbike for work", "Buy a sewing machine", "Expand the market stall",
            "School fees for children", "Buy a second-hand tuk-tuk", "Renovate the house roof", "Buy fertiliser and seed",
            "Buy a refrigerator for the shop", "Working capital for the salon", "Buy piglets and feed", "Medical expenses"]


class Demo:
    def __init__(self, c: AsyncClient, rng: random.Random):
        self.c, self.rng, self.tokens, self.people = c, rng, {}, list(PEOPLE)
        self.tag = uuid.uuid4().hex[:4].upper()
        self.n = 0
        self.summary: list[tuple[str, str, str]] = []

    async def skip_existing(self):
        """Re-runs and resumed runs use people who are not in the database yet."""
        from app.core.database import AsyncSessionLocal
        from app.models.borrowers import Borrower
        async with AsyncSessionLocal() as db:
            have = set((await db.execute(select(Borrower.name_en))).scalars().all())
        self.people = [p for p in self.people if p[0] not in have]

    async def h(self, user: str) -> dict:
        if user not in self.tokens:
            from app.core.hardening import reset_rate_limits
            reset_rate_limits()
            r = await self.c.post(f"{API}/auth/login", json={"username": user, "password": PASSWORDS[user]})
            r.raise_for_status()
            self.tokens[user] = r.json()["data"]["access_token"]
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    async def ik(self, user: str) -> dict:
        return {**await self.h(user), "Idempotency-Key": str(uuid.uuid4())}

    @staticmethod
    def ok(r, what: str):
        if r.status_code >= 300:
            raise RuntimeError(f"{what}: {r.status_code} {r.text[:400]}")
        return r.json()["data"]

    async def post(self, user, url, what, ik=False, **kw):
        return self.ok(await self.c.post(f"{API}{url}", headers=await (self.ik(user) if ik else self.h(user)), **kw), what)

    async def get(self, user, url, what, **kw):
        return self.ok(await self.c.get(f"{API}{url}", headers=await self.h(user), **kw), what)

    # ------------------------------------------------------------------ origination
    async def borrower(self) -> dict:
        if not self.people:
            raise RuntimeError("All demo names are already in the database; add more to PEOPLE")
        en, km, gender, job, prov, dist, comm = self.people.pop(0)
        self.n += 1
        yob = self.rng.randint(1970, 2000)
        body = {"borrower_type": "INDIVIDUAL", "name_en": en, "name_km": km, "gender": gender, "occupation": job,
                "phone": f"0{self.rng.choice([12, 15, 16, 17, 69, 77, 78, 89, 92, 96, 97])}{self.rng.randint(100000, 999999)}",
                "id_type": "NATIONAL_ID", "id_number": f"{self.rng.randint(100000000, 999999999)}",
                "date_of_birth": f"{yob}-{self.rng.randint(1, 12):02d}-{self.rng.randint(1, 28):02d}",
                "address": {"village": f"Phum {self.rng.randint(1, 9)}", "commune": comm, "district": dist, "province": prov}}
        r = await self.c.post(f"{API}/borrowers", json=body, headers=await self.h("loanoff"))
        if r.status_code == 409:  # possible duplicate review: confirm it is a different person
            body["confirm_not_duplicate"] = True
            r = await self.c.post(f"{API}/borrowers", json=body, headers=await self.h("loanoff"))
        b = self.ok(r, f"borrower {en}")
        b["_id_number"] = body["id_number"]
        for cat in ("ID", "INCOME"):
            r = await self.c.post(f"{API}/documents", headers=await self.h("loanoff"), data={"entity_id": b["id"], "category_code": cat},
                                  files={"file": (f"{cat.lower()}.pdf", io.BytesIO(PDF), "application/pdf")})
            self.ok(r, f"upload {cat}")
        return b

    async def application(self, amount: int, term: int) -> tuple[dict, dict]:
        b = await self.borrower()
        products = await self.get("loanoff", "/loan-products", "products")
        pl = next(p for p in products if p["code"] == "PL")
        income = max(400, int(amount / term * 3.2) // 10 * 10 + self.rng.randint(0, 200))
        body = {"borrower_id": b["id"], "product_id": pl["id"], "amount": str(amount), "term": term, "purpose": self.rng.choice(PURPOSES),
                "monthly_income": str(income), "monthly_expenses": str(int(income * 0.35)), "existing_installments": "0"}
        a = await self.post("loanoff", "/loan-applications", "application", json=body)
        return b, a

    async def to_assessment(self, a):
        await self.post("loanoff", f"/loan-applications/{a['id']}/submit", "submit")
        await self.post("brmgr", f"/loan-applications/{a['id']}/start-review", "start review")
        await self.post("brmgr", f"/loan-applications/{a['id']}/complete-review", "complete review")

    async def to_approval(self, a, b):
        income = a.get("monthly_income") or "800"
        await self.c.put(f"{API}/loan-applications/{a['id']}/assessment", headers=await self.h("cranalyst"), json={
            "monthly_income": str(income), "monthly_expenses": str(int(Decimal(str(income)) * Decimal("0.35"))), "existing_installments": "0",
            "risk_grade": self.rng.choice(["A", "B", "B", "C"]), "recommendation": "APPROVE",
            "rationale": "Stable income confirmed on the visit; repayment capacity within policy",
            "checklist": [{"item": "Visited the home and business", "done": True}, {"item": "Checked references", "done": True}]})
        await self.post("cranalyst", f"/loan-applications/{a['id']}/assessment/submit", "assessment submit")

    async def approved(self, amount, term, approved_on: date | None = None) -> tuple[dict, dict, str]:
        b, a = await self.application(amount, term)
        await self.to_assessment(a)
        await self.to_approval(a, b)
        d = await self.post("credappr", f"/loan-applications/{a['id']}/decision", "approve",
                            json={"decision": "APPROVE", "reason": "Meets policy; good repayment capacity"})
        if approved_on:
            from app.core.database import AsyncSessionLocal
            from app.models.origination import LoanApplication
            async with AsyncSessionLocal() as db:
                x = (await db.execute(select(LoanApplication).where(LoanApplication.id == uuid.UUID(a["id"])))).scalar_one()
                x.decided_at = datetime(approved_on.year, approved_on.month, approved_on.day, 9, tzinfo=timezone.utc)
                await db.commit()
        return b, a, d["loan_id"]

    async def accept(self, loan_id: str):
        doc = await self.post("loanoff", f"/loans/{loan_id}/documents", "agreement", json={"doc_type": "LOAN_AGREEMENT", "language": "BILINGUAL"})
        await self.post("loanoff", f"/loans/{loan_id}/documents/{doc['id']}/execute", "execute agreement",
                        data={"method": "ELECTRONIC", "signed_on": TODAY.isoformat(),
                              "signatories": json.dumps([{"name": "Borrower", "role": "BORROWER"}])})
        await self.post("loanoff", f"/loans/{loan_id}/accept-terms", "accept terms")

    async def disburse(self, loan_id: str, amount: int, vd: date, confirm=True) -> dict:
        d = await self.post("loanoff", f"/loans/{loan_id}/disbursements", "disbursement request", ik=True,
                            json={"amount": f"{amount}.00", "method": "BANK_TRANSFER", "value_date": vd.isoformat(),
                                  "recipient_account": f"ABA 00{self.rng.randint(1000000, 9999999)}", "recipient_bank": "ABA Bank"})
        await self.post("brmgr", f"/disbursements/{d['id']}/authorise", "authorise", json={})
        if not confirm:
            return d
        await self.post("acct", f"/disbursements/{d['id']}/execute", "execute transfer", json={"external_reference": f"TRF-{d['reference']}"})
        return await self.post("acct", f"/disbursements/{d['id']}/confirm", "confirm disbursement", ik=True, json={})

    async def active(self, amount, term, vd: date, penalty=False) -> tuple[dict, str]:
        b, a, lid = await self.approved(amount, term, approved_on=vd - timedelta(days=2))
        await self.accept(lid)
        if not penalty:
            from app.core.database import AsyncSessionLocal
            from app.models.origination import Loan
            async with AsyncSessionLocal() as db:
                l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(lid)))).scalar_one()
                l.terms_snapshot = {**l.terms_snapshot, "penalty": {"daily_rate_pct": "0"}}
                await db.commit()
        await self.disburse(lid, amount, vd)
        return b, lid

    async def penalty_on(self, lid: str):
        """Back to the product's penalty rule after history is replayed (penalties then run from today on overdue amounts)."""
        from app.core.database import AsyncSessionLocal
        from app.models.origination import Loan
        from app.models.products import LoanProductVersion
        async with AsyncSessionLocal() as db:
            l = (await db.execute(select(Loan).where(Loan.id == uuid.UUID(lid)))).scalar_one()
            v = (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id == l.product_version_id))).scalar_one()
            l.terms_snapshot = {**l.terms_snapshot, "penalty": v.penalty}
            await db.commit()

    async def servicing(self, lid: str) -> dict:
        return await self.get("loanoff", f"/loans/{lid}/servicing", "servicing")

    async def pay_installments(self, lid: str, upto: date, skip_from: int | None = None):
        """Pay each installment on its due date (cash at the branch or a bank transfer), until `upto` or installment skip_from."""
        s = await self.servicing(lid)
        for i in s["installments"]:
            due = date.fromisoformat(i["due_date"])
            if due > upto or (skip_from and i["no"] >= skip_from):
                break
            amt = Decimal(i["total"])
            vd = due  # on the due date (an earlier payment would be held as unapplied credit until then)
            body = {"amount": str(amt), "method": "BANK_TRANSFER", "value_date": vd.isoformat(),
                    "external_reference": f"ABA-{uuid.uuid4().hex[:10].upper()}", "payer_name": "Borrower"}
            await self.post("cashier", f"/loans/{lid}/repayments", f"pay #{i['no']}", ik=True, json=body)

    def done(self, b, stage, detail=""):
        self.summary.append((b["name_en"] if isinstance(b, dict) and "name_en" in b else str(b), stage, detail))
        print(f"  {stage:<32} {self.summary[-1][0]:<18} {detail}", flush=True)


def due_for(k: int, due: date) -> date:
    from app.services.engine import add_months_anchored
    for back in range(25 * k, 33 * k + 5):
        vd = due - timedelta(days=back)
        if add_months_anchored(vd, k, vd.day) == due:
            return vd
    raise RuntimeError("no disbursement date")


async def set_extra(section: str, values: dict) -> dict:
    from app.core.database import AsyncSessionLocal
    from app.models.auth import SystemSetting
    async with AsyncSessionLocal() as db:
        s = (await db.execute(select(SystemSetting))).scalars().first()
        extra = dict(s.extra or {})
        old = dict(extra.get(section) or {})
        extra[section] = {**old, **values}
        s.extra = extra
        await db.commit()
        return old


async def restore_extra(section: str, old: dict):
    from app.core.database import AsyncSessionLocal
    from app.models.auth import SystemSetting
    async with AsyncSessionLocal() as db:
        s = (await db.execute(select(SystemSetting))).scalars().first()
        extra = dict(s.extra or {})
        extra[section] = old
        s.extra = extra
        await db.commit()


SECTIONS = ("pipeline", "approved", "active", "restructured", "closed", "writeoff", "pawn")


async def run(d: Demo, start: str = "pipeline"):
    rng = d.rng
    want = SECTIONS[SECTIONS.index(start):]
    # ---------------------------------------------------------------- pipeline (no loan yet)
    if "pipeline" in want:
        await pipeline(d, rng)
    if "approved" in want:
        await approved_stage(d)
    if "active" in want:
        await active_stage(d, rng)
    if "restructured" in want:
        await restructured_stage(d)
    if "closed" in want:
        await closed_stage(d, rng)
    if "writeoff" in want:
        await writeoff_stage(d)
    if "pawn" in want:
        await pawn_stage(d)


async def pipeline(d: Demo, rng):
    print("Pipeline", flush=True)
    for _ in range(2):
        b, a = await d.application(rng.choice([1500, 2000, 2500]), rng.choice([12, 18]))
        d.done(b, "Application: draft", a.get("reference") or "")
    b, a = await d.application(3000, 18)
    await d.post("loanoff", f"/loan-applications/{a['id']}/submit", "submit")
    d.done(b, "Application: submitted")
    b, a = await d.application(1800, 12)
    await d.post("loanoff", f"/loan-applications/{a['id']}/submit", "submit")
    await d.post("brmgr", f"/loan-applications/{a['id']}/start-review", "start review")
    d.done(b, "Application: under review")
    for _ in range(2):
        b, a = await d.application(rng.choice([2200, 3500]), 24)
        await d.to_assessment(a)
        d.done(b, "Application: credit assessment")
    for _ in range(2):
        b, a = await d.application(rng.choice([2800, 4000]), rng.choice([12, 24]))
        await d.to_assessment(a)
        await d.to_approval(a, b)
        d.done(b, "Application: pending approval")
    b, a = await d.application(4500, 12)
    await d.to_assessment(a)
    await d.to_approval(a, b)
    await d.post("credappr", f"/loan-applications/{a['id']}/decision", "reject",
                 json={"decision": "REJECT", "reason": "Repayment capacity too low after household expenses"})
    d.done(b, "Application: rejected")


async def approved_stage(d: Demo):
    print("Approved", flush=True)
    b, a, lid = await d.approved(2500, 12)
    d.done(b, "Loan: approved, offer pending")
    b, a, lid = await d.approved(1600, 12)
    await d.accept(lid)
    d.done(b, "Loan: terms accepted")
    b, a, lid = await d.approved(3200, 18)
    await d.accept(lid)
    await d.disburse(lid, 3200, TODAY, confirm=False)
    d.done(b, "Loan: disbursement authorised")


async def active_stage(d: Demo, rng):
    print("Active", flush=True)
    b, lid = await d.active(2000, 12, TODAY)
    await d.penalty_on(lid)
    d.done(b, "Active: disbursed today")
    for amount, term, months in ((1500, 12, 2), (2400, 12, 4), (3000, 18, 6), (1200, 6, 3), (5000, 24, 9), (2000, 12, 7)):
        vd = TODAY - timedelta(days=months * 30 + rng.randint(3, 20))
        b, lid = await d.active(amount, term, vd)
        await d.pay_installments(lid, TODAY)
        await d.penalty_on(lid)
        d.done(b, "Active: paying on time", f"{amount} USD, {term} months, since {vd.isoformat()}")
    for dpd, paid, amount, term in ((10, 3, 1800, 12), (35, 2, 2500, 12), (35, 4, 1500, 12), (70, 3, 3000, 18), (120, 2, 2200, 12)):
        due = TODAY - timedelta(days=dpd)
        vd = due_for(paid + 1, due)
        b, lid = await d.active(amount, term, vd)
        await d.pay_installments(lid, TODAY, skip_from=paid + 1)
        await d.penalty_on(lid)
        d.done(b, f"Active: overdue {dpd} days", f"{amount} USD, {paid} installments paid")

async def restructured_stage(d: Demo):
    print("Restructured", flush=True)
    due = TODAY - timedelta(days=50)
    vd = due_for(4, due)
    b, lid = await d.active(2600, 12, vd)
    await d.pay_installments(lid, TODAY, skip_from=4)
    m = await d.post("loanoff", f"/loans/{lid}/modifications", "restructure request", json={
        "mod_type": "RESCHEDULE", "reason": "Shop closed for two months after a fire", "effective_date": TODAY.isoformat(),
        "new_installments": 12, "overdue_treatment": "SPREAD"})
    await d.post("owner", f"/modifications/{m['id']}/approve", "approve restructure", json={"comment": "Temporary hardship, good history"})
    await d.post("loanoff", f"/modifications/{m['id']}/accept", "accept restructure", json={"accepted_on": TODAY.isoformat(), "method": "WET_SIGNATURE"})
    d.done(b, "Active: rescheduled", "3 paid, then rescheduled over 12 months")


async def closed_stage(d: Demo, rng):
    print("Closed", flush=True)
    for amount in (1200, 1800):
        vd = TODAY - timedelta(days=200 + rng.randint(0, 40))
        b, lid = await d.active(amount, 6, vd)
        await d.pay_installments(lid, TODAY)
        s = await d.servicing(lid)
        d.done(b, "Closed: paid in full", s.get("loan", {}).get("status", "") if isinstance(s.get("loan"), dict) else "")
    vd = TODAY - timedelta(days=130)
    b, lid = await d.active(2400, 12, vd)
    await d.pay_installments(lid, TODAY)
    sq = await d.post("cashier", f"/loans/{lid}/settlement-quotes", "settlement quote", json={"quote_date": TODAY.isoformat()})
    r = await d.c.post(f"{API}/cashier-sessions", json={"currency": "USD", "opening_float": "5000"}, headers=await d.h("cashier"))
    if r.status_code not in (201, 409):
        raise RuntimeError(r.text)
    await d.post("cashier", f"/settlement-quotes/{sq['id']}/settle", "settle", ik=True, json={"method": "CASH"})
    d.done(b, "Closed: settled early", "4 installments paid, then paid off")


async def writeoff_stage(d: Demo):
    due = TODAY - timedelta(days=150)
    vd = due_for(2, due)
    b, lid = await d.active(1500, 12, vd)
    await d.pay_installments(lid, TODAY, skip_from=2)
    wo = await d.post("acct", f"/loans/{lid}/write-offs", "write-off proposal",
                      json={"reason": "Borrower moved abroad; no assets; collection attempts failed"})
    await d.post("owner", f"/write-offs/{wo['id']}/approve", "approve write-off", ik=True, json={"comment": "Approved per policy"})
    d.done(b, "Closed: written off", "150 days overdue")


PAWN_PEOPLE = [
    ("Sokunthea Ham", "ហាម សុគន្ធា", "FEMALE", "Jewellery reseller", "Phnom Penh", "Daun Penh", "Phsar Kandal"),
    ("Chanthy Yorn", "យ៉ន ចន្ធី", "FEMALE", "Street food seller", "Phnom Penh", "Meanchey", "Chak Angrae Leu"),
    ("Sopheak Em", "អឹម សុភ័ក្រ", "MALE", "Moto-taxi driver", "Phnom Penh", "Sen Sok", "Khmuonh"),
    ("Sreymao Touch", "ទូច ស្រីម៉ៅ", "FEMALE", "Garment worker", "Kandal", "Ta Khmau", "Kampong Samnanh"),
    ("Dalin Ngin", "ងិន ដាលីន", "FEMALE", "Hair dresser", "Phnom Penh", "Toul Kork", "Boeung Salang"),
    ("Panha Sim", "ស៊ឹម បញ្ញា", "MALE", "University student", "Phnom Penh", "Chamkar Mon", "Toul Svay Prey"),
    ("Chamroeun Nob", "ណុប ចំរើន", "MALE", "Builder", "Kandal", "Kien Svay", "Banteay Daek"),
    ("Kunthea Sorn", "សន គន្ធា", "FEMALE", "Shopkeeper", "Phnom Penh", "Por Sen Chey", "Kakab"),
    ("Mony Pheap", "ភាព មុនី", "MALE", "Security guard", "Phnom Penh", "Dangkao", "Cheung Aek"),
    ("Sreyleak Chum", "ជុំ ស្រីលក្ខណ៍", "FEMALE", "Cleaner", "Phnom Penh", "Chbar Ampov", "Prek Pra"),
    ("Rotha Kong", "គង់ រដ្ឋា", "MALE", "Mini-mart owner", "Phnom Penh", "Daun Penh", "Srah Chak"),
    ("Theary Hok", "ហុក ធារី", "FEMALE", "Seamstress", "Phnom Penh", "Toul Kork", "Phsar Daeum Kor"),
    ("Vichea Sem", "សែម វិជ្ជា", "MALE", "Fisherman", "Kandal", "Ta Khmau", "Svay Rolum"),
    ("Sreyroth Pen", "ប៉ែន ស្រីរ័ត្ន", "FEMALE", "Fruit seller", "Phnom Penh", "Meanchey", "Stueng Mean Chey"),
]
ITEMS = {  # (category, description, serial, weight, purity, condition, value)
    "necklace": ("JEWELLERY", "Gold necklace with pendant", None, "12.5", "18K", "Good, clasp slightly worn", "420.00"),
    "bracelet": ("JEWELLERY", "Pair of gold bracelets", None, "18.0", "24K", "Very good", "1100.00"),
    "ring": ("JEWELLERY", "Gold ring with small stone", None, "4.2", "18K", "Good", "150.00"),
    "earrings": ("JEWELLERY", "Gold earrings", None, "3.1", "18K", "Good", "110.00"),
    "moto": ("MOTORCYCLE", "Honda Dream 125 motorbike, 2019, with card", "HD125-19-55821", None, None, "Runs well, scratches on body", "900.00"),
    "iphone": ("ELECTRONICS", "iPhone 14, 128 GB, black, with charger", "IMEI 35392811047721", None, None, "Screen perfect, battery 89 %", "430.00"),
    "laptop": ("ELECTRONICS", "Dell Inspiron 15 laptop with bag", "DL-5JQ8K73", None, None, "Works, small dent on lid", "380.00"),
    "tv": ("ELECTRONICS", "Samsung 55-inch smart TV", "SS55-0021984", None, None, "Like new, in box", "350.00"),
    "fake": ("JEWELLERY", "Yellow-metal chain said to be gold", None, "9.0", "unknown", "Plating worn through at clasp", "300.00"),
}


async def pawn_stage(d: Demo):
    """Pawn tickets at every step: inspection, valuation, active, extended, matured, notice, redeemed, sold, vault count."""
    print("Pawn", flush=True)
    from app.core.database import AsyncSessionLocal
    from app.models.borrowers import Borrower
    from app.models.pawn import PawnTicket
    async with AsyncSessionLocal() as db:
        have = set((await db.execute(select(Borrower.name_en))).scalars().all())
    people = [p for p in PAWN_PEOPLE if p[0] not in have]
    r = await d.c.put(f"{API}/feature-modules", json={"features": {"pawn": True}}, headers=await d.h("owner"))
    d.ok(r, "switch on pawn")
    r = await d.c.post(f"{API}/cashier-sessions", json={"currency": "USD", "opening_float": "20000"}, headers=await d.h("cashier"))
    if r.status_code not in (201, 409):
        raise RuntimeError(r.text)
    staff = await d.get("cashier", "/pawn/staff", "pawn staff")
    brmgr_id = next(x["id"] for x in staff if x["username"] == "brmgr")
    cltoff_id = next(x["id"] for x in staff if x["username"] == "cltoff")

    async def pledger():
        d.people = [people.pop(0)]
        b = await d.borrower()
        return b

    async def inspect(b, keys, value=True):
        items = [{"category": ITEMS[k][0], "description": ITEMS[k][1], "serial": ITEMS[k][2], "weight_g": ITEMS[k][3], "purity": ITEMS[k][4],
                  "condition": ITEMS[k][5], "proposed_value": ITEMS[k][6]} for k in keys]
        insp = await d.post("cltoff", "/pawn/inspections", "inspection", json={"borrower_id": b["id"], "items": items})
        if value:
            vals = {it["asset_id"]: str((Decimal(ITEMS[k][6]) * Decimal("0.95")).quantize(Decimal("1"))) for it, k in zip(insp["items"], keys)}
            insp = await d.post("brmgr", f"/pawn/inspections/{insp['id']}/valuation", "valuation", json={"values": vals})
        return insp

    async def ticket(insp, pct="0.65", auth=None):
        amount = (Decimal(insp["approved_total"]) * Decimal(pct)).quantize(Decimal("1"))
        body = {"inspection_id": insp["id"], "amount": f"{amount}.00", "term_months": 1, "seal_no": f"PP1-{uuid.uuid4().hex[:6].upper()}",
                "vault_location": d.rng.choice(["Vault A / shelf 1", "Vault A / shelf 2", "Vault B / drawer 3", "Vehicle bay 1"]),
                "second_custodian_id": brmgr_id, "method": "CASH"}
        if auth:
            body["authorised_persons"] = [auth]
        return await d.post("cashier", "/pawn/tickets", "pawn ticket", ik=True, json=body)

    async def backdate(t, issued_days_ago: int, matured_days_ago: int | None = None):
        """Show an older ticket: the dates on the ticket move back (the loan and its journals keep today's date)."""
        async with AsyncSessionLocal() as db:
            tk = (await db.execute(select(PawnTicket).where(PawnTicket.id == uuid.UUID(t["id"])))).scalar_one()
            tk.issue_date = TODAY - timedelta(days=issued_days_ago)
            if matured_days_ago is not None:
                tk.maturity_date = TODAY - timedelta(days=matured_days_ago)
            await db.commit()

    b = await pledger()
    await inspect(b, ["bracelet"], value=False)
    d.done(b, "Pawn: waiting for valuation", "gold bracelets")
    b = await pledger()
    await inspect(b, ["tv"])
    d.done(b, "Pawn: valued, no ticket yet", "smart TV")
    b = await pledger()
    insp = await inspect(b, ["fake"], value=False)
    await d.post("brmgr", f"/pawn/inspections/{insp['id']}/reject", "reject inspection", json={"reason": "Acid test: plated, not gold"})
    d.done(b, "Pawn: inspection rejected", "plated chain")
    for keys, what in ((["necklace"], "gold necklace"), (["moto"], "Honda Dream motorbike"), (["iphone"], "iPhone 14"),
                       (["ring", "earrings"], "gold ring and earrings")):
        b = await pledger()
        t = await ticket(await inspect(b, keys), auth={"name": "Spouse", "relationship": "Spouse", "id_number": f"AP{d.rng.randint(10**6, 10**7)}"}
                         if what == "Honda Dream motorbike" else None)
        await backdate(t, d.rng.randint(3, 20))
        d.done(b, "Pawn: active ticket", f"{t['number']} {what}, {t['principal']} USD")
    b = await pledger()
    t = await ticket(await inspect(b, ["laptop"]))
    q = await d.get("cashier", f"/pawn/tickets/{t['id']}/extension-quote", "extension quote", params={"months": 1})
    await d.post("cashier", f"/pawn/tickets/{t['id']}/extend", "extend", ik=True, json={"months": 1, "method": "CASH", "expected_total": q["total"]})
    d.done(b, "Pawn: extended 1 month", f"{t['number']} laptop")
    b = await pledger()
    t = await ticket(await inspect(b, ["earrings"]))
    await backdate(t, 40, 10)
    d.done(b, "Pawn: matured, in grace period", f"{t['number']} matured 10 days ago")
    for who in ("pledger", "authorised"):
        b = await pledger()
        auth = {"name": "Sister", "relationship": "Sister", "id_number": f"AP{d.rng.randint(10**6, 10**7)}"}
        t = await ticket(await inspect(b, ["ring"]), auth=auth)
        q = await d.get("cashier", f"/pawn/tickets/{t['id']}/redemption-quote", "redemption quote")
        name, idn = (b["name_en"], b["_id_number"]) if who == "pledger" else (auth["name"], auth["id_number"])
        await d.post("cashier", f"/pawn/tickets/{t['id']}/redeem", "redeem", ik=True, json={
            "redeemer_name": name, "redeemer_id_number": idn, "acknowledged": True, "second_custodian_id": brmgr_id,
            "payment": {"amount": q["total"], "method": "CASH"}})
        d.done(b, "Pawn: redeemed", f"{t['number']} collected by the {'customer' if who == 'pledger' else 'authorised sister'}")
    b = await pledger()
    t = await ticket(await inspect(b, ["necklace"]))
    await backdate(t, 75, 45)
    await d.post("brmgr", f"/pawn/tickets/{t['id']}/notice", "notice", json={"channel": "LETTER"})
    d.done(b, "Pawn: unredeemed, notice sent", f"{t['number']} matured 45 days ago")
    b = await pledger()
    t = await ticket(await inspect(b, ["bracelet"]))
    await backdate(t, 110, 80)
    await d.post("brmgr", f"/pawn/tickets/{t['id']}/notice", "notice", json={"channel": "LETTER"})
    old = await set_extra("pawn", {"legal_process_verified": True})
    try:
        async with AsyncSessionLocal() as db:
            tk = (await db.execute(select(PawnTicket).where(PawnTicket.id == uuid.UUID(t["id"])))).scalar_one()
            tk.holding_until = TODAY - timedelta(days=1)
            await db.commit()
        dsp = await d.post("cltoff", f"/pawn/tickets/{t['id']}/dispose", "disposal", json={"reason": "Not redeemed after notice and holding period"})
        await d.post("brmgr", f"/pawn/disposals/{dsp['id']}/approve", "approve disposal", json={})
        sold = await d.post("cashier", f"/pawn/disposals/{dsp['id']}/sale", "sale", ik=True, json={
            "sale_amount": "1050.00", "buyer": "Heng Ly Gold Shop", "method": "CASH", "second_custodian_id": brmgr_id})
    finally:
        await restore_extra("pawn", old)
    d.done(b, "Pawn: sold after default", f"{t['number']} sold for 1050.00, surplus {sold.get('surplus')}")
    tickets = await d.get("brmgr", "/pawn/tickets", "tickets", params={"page_size": 200})
    from app.api.v1.pawn import OPEN_TICKET
    seals = [x["seal_no"] for x in tickets if x["status"] in OPEN_TICKET]
    vc = await d.post("brmgr", "/pawn/vault-counts", "vault count", json={"seals_counted": seals, "second_counter_id": cltoff_id})
    print(f"  Vault count: {vc['status']} ({len(seals)} seals)", flush=True)


async def main() -> int:
    from app.core.config import get_settings
    if get_settings().is_production:
        print("Refusing to create demo data in production.")
        return 2
    from app.main import app
    old = await set_extra("repayments", {"backdate_days": 1000})
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://demo") as c:
            d = Demo(c, random.Random())  # fresh numbers each run (phone and ID numbers must not repeat)
            await d.skip_existing()
            await run(d, sys.argv[sys.argv.index("--from") + 1] if "--from" in sys.argv else "pipeline")
    finally:
        await restore_extra("repayments", old)
    print(f"\nDone: {len(d.summary)} borrowers created.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
