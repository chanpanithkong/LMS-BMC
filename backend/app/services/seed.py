"""Idempotent seed: roles, permissions, branch, settings, demo users.

Extend with the SRS "Sample dataset" appendix (master data + a few transactions) so that
the demo and the acceptance tests have realistic records. Every function must be safe
to run on every start-up (check before insert).
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rbac import DEFAULT_RBAC_MATRIX, MODULES, ROLE_DEFINITIONS, parse_flags
from app.core.security import hash_password
from datetime import date
from decimal import Decimal

from app.models.auth import Branch, Role, RolePermission, SystemSetting, User
from app.models.org import Currency, ExchangeRate, Holiday, HolidayCalendar

# Users placed in a non-head-office branch (others sit in PP1). loanoff2 tests branch scope (AT-AUTH-01).
USER_BRANCH = {"loanoff2": "SRP"}
# FR-AUTH-006: demo approval limits (USD, KHR)
USER_LIMITS = {"owner": ("1000000", "4000000000"), "credappr": ("10000", "40000000"), "brmgr": ("3000", "12000000")}

BRANCHES = [
    ("PP1", "Phnom Penh Head Office", "ការិយាល័យកណ្តាលភ្នំពេញ", "No. 12, St. 271, Sangkat Tuol Tumpung 2, Khan Chamkar Mon, Phnom Penh", "Dara Sok", 3),
    ("SRP", "Siem Reap Branch", "សាខាសៀមរាប", "Sivatha Blvd, Sangkat Svay Dangkum, Siem Reap", "Chenda Kong", 2),
    ("BTB", "Battambang Branch", "សាខាបាត់ដំបង", "St. 3, Sangkat Svay Por, Battambang", "Sambath Long", 1),
    ("KCM", "Kampong Cham Branch", "សាខាកំពង់ចាម", "Preah Bat Sihanouk St., Sangkat Kampong Cham", "Rotha Seng", 1),
]

# Demonstration public holidays. In production these are entered each year from the official
# announcement (FR-ORG-005); 2028 is deliberately left unconfirmed to show HOLIDAY_CALENDAR_MISSING.
HOLIDAYS = [
    ("2026-01-01", "International New Year Day", "ទិវាចូលឆ្នាំសកល"),
    ("2026-01-07", "Victory over Genocide Day", "ទិវាជ័យជម្នះលើរបបប្រល័យពូជសាសន៍"),
    ("2026-03-08", "International Women's Day", "ទិវានារីអន្តរជាតិ"),
    ("2026-04-14", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2026-04-15", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2026-04-16", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2026-05-01", "International Labour Day", "ទិវាពលកម្មអន្តរជាតិ"),
    ("2026-05-14", "King's Birthday", "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្ម"),
    ("2026-06-18", "Queen Mother's Birthday", "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្មព្រះមហាក្សត្រី"),
    ("2026-09-24", "Constitution Day", "ទិវាប្រកាសរដ្ឋធម្មនុញ្ញ"),
    ("2026-10-10", "Pchum Ben", "ពិធីបុណ្យភ្ជុំបិណ្ឌ"),
    ("2026-10-11", "Pchum Ben", "ពិធីបុណ្យភ្ជុំបិណ្ឌ"),
    ("2026-10-12", "Pchum Ben", "ពិធីបុណ្យភ្ជុំបិណ្ឌ"),
    ("2026-10-29", "Coronation Day", "ព្រះរាជពិធីគ្រងព្រះបរមរាជសម្បត្តិ"),
    ("2026-11-09", "Independence Day", "ទិវាបុណ្យឯករាជ្យជាតិ"),
    ("2026-11-23", "Water Festival", "ព្រះរាជពិធីបុណ្យអុំទូក"),
    ("2026-11-24", "Water Festival", "ព្រះរាជពិធីបុណ្យអុំទូក"),
    ("2026-11-25", "Water Festival", "ព្រះរាជពិធីបុណ្យអុំទូក"),
    ("2027-01-01", "International New Year Day", "ទិវាចូលឆ្នាំសកល"),
    ("2027-01-07", "Victory over Genocide Day", "ទិវាជ័យជម្នះលើរបបប្រល័យពូជសាសន៍"),
    ("2027-03-08", "International Women's Day", "ទិវានារីអន្តរជាតិ"),
    ("2027-04-14", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2027-04-15", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2027-04-16", "Khmer New Year", "ពិធីបុណ្យចូលឆ្នាំខ្មែរ"),
    ("2027-05-01", "International Labour Day", "ទិវាពលកម្មអន្តរជាតិ"),
    ("2027-05-14", "King's Birthday", "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្ម"),
    ("2027-06-18", "Queen Mother's Birthday", "ព្រះរាជពិធីបុណ្យចម្រើនព្រះជន្មព្រះមហាក្សត្រី"),
    ("2027-09-24", "Constitution Day", "ទិវាប្រកាសរដ្ឋធម្មនុញ្ញ"),
    ("2027-10-29", "Coronation Day", "ព្រះរាជពិធីគ្រងព្រះបរមរាជសម្បត្តិ"),
    ("2027-11-09", "Independence Day", "ទិវាបុណ្យឯករាជ្យជាតិ"),
]


async def seed_org(db: AsyncSession) -> dict[str, Branch]:
    branches = {b.code: b for b in (await db.execute(select(Branch))).scalars().all()}
    for code, name_en, name_km, address, manager, cash_points in BRANCHES:
        if code not in branches:
            b = Branch(code=code, name_en=name_en, name_km=name_km, address=address, phone="023000000",
                       manager_name=manager, cash_points=cash_points)
            db.add(b)
            branches[code] = b
    await db.flush()
    if not (await db.execute(select(Currency).limit(1))).scalar_one_or_none():
        db.add(Currency(code="USD", name_en="US Dollar", name_km="ដុល្លារអាមេរិក", symbol="$", decimals=2))
        db.add(Currency(code="KHR", name_en="Cambodian Riel", name_km="ប្រាក់រៀល", symbol="៛", decimals=0))
    if not (await db.execute(select(ExchangeRate).limit(1))).scalar_one_or_none():
        db.add(ExchangeRate(from_currency="USD", to_currency="KHR", rate=Decimal("4050"), effective_date=date(2026, 1, 1),
                            source="National Bank of Cambodia (demo)"))
        db.add(ExchangeRate(from_currency="USD", to_currency="KHR", rate=Decimal("4020"), effective_date=date(2026, 11, 2),
                            source="National Bank of Cambodia (demo)"))
    if not (await db.execute(select(HolidayCalendar).limit(1))).scalar_one_or_none():
        cal = HolidayCalendar(code="KH-DEFAULT", name_en="Cambodia public holidays", name_km="ថ្ងៃឈប់សម្រាកសាធារណៈកម្ពុជា",
                              weekend_days=[6, 7], confirmed_years=[2026, 2027])
        db.add(cal)
        await db.flush()
        for d, en, km in HOLIDAYS:
            db.add(Holiday(calendar_id=cal.id, holiday_date=date.fromisoformat(d), name_en=en, name_km=km))
    await db.flush()
    return branches

# (username, password, role_code, full_name_en, full_name_km, email)
# Keep in sync with DEMO_ACCOUNTS in frontend/src/app/login/page.tsx and README.md.
SEED_USERS = [
    ("admin", "Admin@2026!", "SUPER_ADMIN", "Installation Administrator", "អ្នកគ្រប់គ្រងការដំឡើង", "admin@example.com"),
    ("sysadmin", "Sysadmin@2026!", "SYSADMIN", "Sokha Chan", "ចាន់ សុខា", "sysadmin@example.com"),
    ("owner", "Owner@2026!", "OWNER", "Vannak Kim", "គីម វណ្ណៈ", "owner@example.com"),
    ("brmgr", "Brmgr@2026!", "BRMGR", "Dara Sok", "សុខ ដារា", "brmgr@example.com"),
    ("loanoff", "Loanoff@2026!", "LOANOFF", "Sreymom Heng", "ហេង ស្រីមុំ", "loanoff@example.com"),
    ("cranalyst", "Cranalyst@2026!", "CRANALYST", "Pisey Lim", "លឹម ពិសី", "cranalyst@example.com"),
    ("credappr", "Credappr@2026!", "CREDAPPR", "Rithy Meas", "មាស ឫទ្ធី", "credappr@example.com"),
    ("cashier", "Cashier@2026!", "CASHIER", "Chantha Ouk", "អ៊ុក ចន្ថា", "cashier@example.com"),
    ("acct", "Acct@2026!", "ACCT", "Sophea Nhem", "ញ៉ែម សុភា", "acct@example.com"),
    ("colloff", "Colloff@2026!", "COLLOFF", "Bunthoeun Pich", "ពេជ្រ ប៊ុនធឿន", "colloff@example.com"),
    ("cltoff", "Cltoff@2026!", "CLTOFF", "Kosal Tep", "ទេព កុសល", "cltoff@example.com"),
    ("auditor", "Auditor@2026!", "AUDITOR", "Malis Ros", "រស់ ម៉ាលិស", "auditor@example.com"),
    ("readonly", "Readonly@2026!", "READONLY", "Nary Yim", "យឹម ណារី", "readonly@example.com"),
    ("loanoff2", "Loanoff@2026!", "LOANOFF", "Visal Chea", "ជា វិសាល", "loanoff2@example.com"),
    # __SEED_USERS__
]


async def sync_roles_and_permissions(db: AsyncSession) -> dict[str, Role]:
    roles: dict[str, Role] = {r.code: r for r in (await db.execute(select(Role))).scalars().all()}
    for code, (name_en, name_km, desc) in ROLE_DEFINITIONS.items():
        if code not in roles:
            role = Role(code=code, name_en=name_en, name_km=name_km, description=desc, is_system=True)
            db.add(role)
            await db.flush()
            roles[code] = role
    for code, role in roles.items():
        existing = {
            p.module for p in (await db.execute(select(RolePermission).where(RolePermission.role_id == role.id))).scalars().all()
        }
        matrix = DEFAULT_RBAC_MATRIX.get(code, {})
        for mod in MODULES:
            if mod not in existing:
                db.add(RolePermission(role_id=role.id, module=mod, **parse_flags(matrix.get(mod, ""))))
    await db.flush()
    return roles


async def seed_initial_data(db: AsyncSession) -> None:
    roles = await sync_roles_and_permissions(db)

    if (await db.execute(select(SystemSetting).limit(1))).scalar_one_or_none() is None:
        db.add(SystemSetting())

    branches = await seed_org(db)

    existing_users = {u.username for u in (await db.execute(select(User))).scalars().all()}
    for username, password, role_code, name_en, name_km, email in SEED_USERS:
        if username in existing_users or role_code not in roles:
            continue
        db.add(
            User(
                username=username,
                email=email,
                password_hash=hash_password(password),
                full_name_en=name_en,
                full_name_km=name_km,
                phone="012000000",
                role_id=roles[role_code].id,
                branch_id=branches[USER_BRANCH.get(username, "PP1")].id,
                approval_limit_usd=Decimal(USER_LIMITS.get(username, ("0", "0"))[0]),
                approval_limit_khr=Decimal(USER_LIMITS.get(username, ("0", "0"))[1]),
            )
        )

    await seed_document_categories(db)
    await seed_borrowers(db, branches, {u.username: u for u in (await db.execute(select(User))).scalars().all()})
    await seed_products(db, {u.username: u for u in (await db.execute(select(User))).scalars().all()})
    await seed_pawn_product(db, {u.username: u for u in (await db.execute(select(User))).scalars().all()})
    await seed_test_gateway(db)
    await seed_templates(db, {u.username: u for u in (await db.execute(select(User))).scalars().all()})
    await seed_accounting(db)
    from app.services.comms import seed_templates as seed_message_templates
    await seed_message_templates(db)
    # __SEED_MASTER_DATA__  (call module seed functions here, e.g. await seed_customers(db))
    await db.commit()


DOCUMENT_CATEGORIES = [
    ("ID", "Identification documents", "ឯកសារអត្តសញ្ញាណ", "RESTRICTED", 10),
    ("PHOTO", "Photographs", "រូបថត", "CONFIDENTIAL", 10),
    ("INCOME", "Income evidence", "ភស្តុតាងចំណូល", "CONFIDENTIAL", 10),
    ("BUSINESS", "Business documents", "ឯកសារអាជីវកម្ម", "CONFIDENTIAL", 10),
    ("AGREEMENT", "Agreements", "កិច្ចសន្យា", "CONFIDENTIAL", 10),
    ("COLLATERAL", "Collateral documents", "ឯកសារទ្រព្យធានា", "CONFIDENTIAL", 10),
    ("GUARANTOR", "Guarantor documents", "ឯកសារអ្នកធានា", "CONFIDENTIAL", 10),
    ("PAYMENT", "Payment evidence", "ភស្តុតាងការទូទាត់", "INTERNAL", 10),
    ("RESTRUCTURING", "Restructuring documents", "ឯកសាររៀបចំឡើងវិញ", "CONFIDENTIAL", 10),
    ("CLOSURE", "Closure documents", "ឯកសារបិទគណនី", "INTERNAL", 10),
]


async def seed_document_categories(db: AsyncSession) -> None:
    from app.models.documents import DocumentCategory

    have = {c.code for c in (await db.execute(select(DocumentCategory))).scalars().all()}
    for code, en, km, cls, years in DOCUMENT_CATEGORIES:
        if code not in have:
            db.add(DocumentCategory(code=code, name_en=en, name_km=km, classification=cls, retention_years=years))
    await db.flush()


# (type, branch, name_en, name_km, phone, id_type, id_number, dob, gender, occupation, address, extra)
SAMPLE_BORROWERS = [
    ("INDIVIDUAL", "PP1", "Sok Srey Leak", "សុខ ស្រីលក្ខណ៍", "012345678", "NATIONAL_ID", "010203040", "1988-04-12", "FEMALE",
     "Market vendor", ("12", "St. 155", "Phum 3", "Tuol Tumpung 1", "Chamkar Mon", "Phnom Penh"), {}),
    ("INDIVIDUAL", "PP1", "Chan Dara", "ចាន់ ដារ៉ា", "017888999", "NATIONAL_ID", "020304050", "1979-11-02", "MALE",
     "Tuk-tuk driver", ("45", "St. 371", "Phum Prek Ta Kong", "Chak Angrae Leu", "Mean Chey", "Phnom Penh"), {}),
    ("INDIVIDUAL", "PP1", "Keo Sophal", "កែវ សុផល", "093456123", "PASSPORT", "N01234567", "1992-07-21", "MALE",
     "Teacher", ("8A", "St. 2004", "Phum Ou Baek K'am", "Kakab", "Pou Senchey", "Phnom Penh"), {"employer": "Hun Sen Kakab High School"}),
    ("INDIVIDUAL", "SRP", "Ly Channary", "លី ចន្ណារី", "089765432", "NATIONAL_ID", "170506070", "1985-02-14", "FEMALE",
     "Rice farmer", ("", "", "Phum Kirivorn", "Sla Kram", "Siem Reap", "Siem Reap"), {}),
    ("INDIVIDUAL", "SRP", "Mao Vuthy", "ម៉ៅ វុទ្ធី", "092112233", "NATIONAL_ID", "170607080", "1990-09-30", "MALE",
     "Tour guide", ("21", "Wat Bo Rd", "Phum Wat Bo", "Sala Kamreuk", "Siem Reap", "Siem Reap"), {}),
    ("INDIVIDUAL", "BTB", "Phan Sreymao", "ផាន ស្រីម៉ៅ", "070445566", "NATIONAL_ID", "020708090", "1983-12-05", "FEMALE",
     "Tailor", ("3", "St. 1", "Phum Prek Moha Tep", "Svay Por", "Battambang", "Battambang"), {}),
    ("BUSINESS", "PP1", "Angkor Fresh Bakery Co., Ltd.", "ក្រុមហ៊ុន អង្គរ ហ្វ្រេស នំប៉័ង", "023998877", None, None, None, None,
     None, ("88", "Monivong Blvd", "Phum 5", "Srah Chak", "Doun Penh", "Phnom Penh"),
     {"registration_no": "00012345", "tax_id": "K001-901234567", "business_activity": "Bakery and café",
      "trading_name": "Angkor Fresh"}),
]


async def seed_borrowers(db: AsyncSession, branches: dict, users: dict) -> None:
    from app.core import crypto
    from app.models.borrowers import Borrower, BorrowerContact, BorrowerIncome, BorrowerLiability
    from app.services.common import next_document_number

    if (await db.execute(select(Borrower).limit(1))).scalar_one_or_none():
        return
    officer = users.get("loanoff")
    for i, (btype, br, en, km, phone, id_type, id_no, dob, gender, occ, addr, extra) in enumerate(SAMPLE_BORROWERS):
        house, street, village, commune, district, province = addr
        b = Borrower(
            customer_code=await next_document_number(db, "CUSTOMER", prefix="C", with_year=False, pad=5),
            borrower_type=btype, branch_id=branches[br].id, status="PROSPECT", name_en=en, name_km=km,
            phone=phone, preferred_lang="km", occupation=occ,
            date_of_birth=date.fromisoformat(dob) if dob else None, gender=gender,
            address={k: v for k, v in dict(house=house, street=street, village=village, commune=commune,
                                           district=district, province=province).items() if v},
            created_by=officer.id if officer else None,
            **extra,
        )
        if id_no:
            norm = crypto.normalise_id(id_no)
            b.id_type, b.id_number_enc, b.id_number_hash, b.id_last4 = id_type, crypto.encrypt(norm), crypto.search_hash(norm), norm[-4:]
            b.id_issue_date, b.id_expiry_date = date(2021, 3, 1), date(2031, 3, 1)
        if btype == "INDIVIDUAL":
            b.incomes = [BorrowerIncome(source=occ or "Wages", amount=Decimal(str(450 + 75 * i)), currency="USD",
                                        frequency="MONTHLY", evidence="Officer site visit")]
            b.contacts = [BorrowerContact(kind="EMERGENCY", name="Family member", relationship_="Sibling", phone="011223344")]
            if i % 2 == 0:
                b.liabilities = [BorrowerLiability(lender="ABC Microfinance", outstanding=Decimal("800"),
                                                   installment=Decimal("75"), currency="USD")]
        else:
            norm = crypto.normalise_id("010999888")
            b.contacts = [BorrowerContact(kind="REPRESENTATIVE", name="Heng Bunna", relationship_="Director", phone="012777666",
                                          position="Managing Director", id_last4=norm[-4:], id_number_enc=crypto.encrypt(norm))]
            b.incomes = [BorrowerIncome(source="Net business profit", amount=Decimal("3200"), currency="USD", frequency="MONTHLY",
                                        evidence="2025 financial statements")]
        db.add(b)
    await db.flush()


def _pv(**kw):
    base = dict(
        limits={"USD": {"min": "100", "max": "5000"}, "KHR": {"min": "400000", "max": "20000000"}},
        min_term=3, max_term=36, interest_method="REDUCING", rate_type="FIXED", rate_unit="ANNUAL",
        default_rate=Decimal("18"), min_rate=Decimal("12"), max_rate=Decimal("24"), day_count="30/360",
        frequencies=["MONTHLY"], amortisations=["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL"], grace_types=["NONE"],
        max_grace_periods=0, business_day_rule="FOLLOWING", khr_rounding_increment=Decimal("100"),
        fees=[{"code": "PROCESSING", "basis": "PERCENT", "value": "1.5", "currency": None, "timing": "DEDUCTED"}],
        penalty={"daily_rate_pct": "0.1", "base": "OVERDUE_INSTALLMENT", "grace_days": 3},
        collateral={"required": False, "types": [], "min_coverage_pct": "0"},
        guarantor={"required": False, "min_count": 0},
        eligibility={"min_age": 18, "max_age": 65, "borrower_types": ["INDIVIDUAL"], "min_monthly_income_usd": "200"},
        approval_matrix=[{"max_amount_usd": "1000", "level": "BRMGR"}, {"max_amount_usd": "10000", "level": "CREDAPPR"},
                         {"max_amount_usd": "1000000", "level": "OWNER"}],
        required_documents=["ID", "INCOME"],
        early_repayment={"allowed": True, "notice_days": 7, "fee_pct": "0", "interest_treatment": "ACCRUED_TO_DATE"},
        rescheduling={"allowed": True, "max_times": 1, "min_paid_installments": 3},
        delinquency={"par_buckets": [1, 30, 60, 90, 180], "write_off_days": 360},
    )
    base.update(kw)
    return base


async def seed_test_gateway(db: AsyncSession) -> None:
    """Phase 7: the built-in TEST payment provider (mobile-wallet channel). Its secret is random; staff use the
    simulator on /gateway, which signs events itself, and can rotate the secret to call the webhook from outside."""
    from app.core import crypto
    from app.models.gateway import PaymentProvider
    from app.services.gateway import new_secret

    if (await db.execute(select(PaymentProvider).where(PaymentProvider.code == "TEST"))).scalar_one_or_none():
        return
    db.add(PaymentProvider(code="TEST", name="Test wallet", method="WALLET", secret_enc=crypto.encrypt(new_secret()),
                           enabled=True, auto_post=True, is_test=True))


async def seed_pawn_product(db: AsyncSession, users: dict) -> None:
    """Phase 7: the pawn product (C5 simple-interest bullet, actual/365). Loan-to-value limit in collateral.ltv_pct;
    extension rules in rescheduling (max_times, fee_pct); unredeemed-item process in delinquency.pawn."""
    from datetime import datetime, timezone

    from app.models.products import LoanProduct, LoanProductVersion

    if (await db.execute(select(LoanProduct).where(LoanProduct.code == "PWN"))).scalar_one_or_none():
        return
    maker, checker = users.get("cranalyst"), users.get("credappr")
    now = datetime.now(timezone.utc)
    v = _pv(limits={"USD": {"min": "20", "max": "5000"}, "KHR": {"min": "80000", "max": "20000000"}}, min_term=1, max_term=6,
            interest_method="SIMPLE", rate_unit="ANNUAL", default_rate=Decimal("36"), min_rate=Decimal("24"), max_rate=Decimal("36"),
            day_count="ACT/365", frequencies=["AT_MATURITY"], amortisations=["BULLET"], fees=[],
            penalty={"daily_rate_pct": "0", "base": "OVERDUE_INSTALLMENT", "grace_days": 0},
            collateral={"required": True, "types": ["JEWELLERY", "ELECTRONICS", "MOTORCYCLE", "VEHICLE", "EQUIPMENT", "OTHER"],
                        "min_coverage_pct": "0", "ltv_pct": "70"},
            eligibility={"min_age": 18, "max_age": 80, "borrower_types": ["INDIVIDUAL"], "min_monthly_income_usd": "0"},
            approval_matrix=[{"max_amount_usd": "1000000", "level": "BRMGR"}], required_documents=["ID"],
            early_repayment={"allowed": True, "notice_days": 0, "fee_pct": "0", "interest_treatment": "ACCRUED_TO_DATE"},
            rescheduling={"allowed": True, "max_times": 3, "min_paid_installments": 0, "extension_fee_pct": "1"},
            delinquency={"par_buckets": [1, 30, 60, 90, 180], "write_off_days": 360,
                         "pawn": {"grace_days": 30, "notice_days": 7, "holding_days": 30}})
    p = LoanProduct(code="PWN", name_en="Pawn Loan", name_km="ប្រាក់កម្ចីបញ្ចាំ", description="Loans against pledged items held in the vault",
                    product_type="PAWN_BACKED", status="ACTIVE", created_by=maker.id if maker else None)
    p.versions = [LoanProductVersion(version_no=1, status="ACTIVE", effective_from=date(2026, 1, 1), change_summary="Initial version",
                                     created_by=maker.id if maker else None, submitted_by=maker.id if maker else None, submitted_at=now,
                                     decided_by=checker.id if checker else None, decided_at=now, **v)]
    db.add(p)
    await db.flush()


async def seed_products(db: AsyncSession, users: dict) -> None:
    from datetime import datetime, timezone

    from app.models.products import LoanProduct, LoanProductVersion

    if (await db.execute(select(LoanProduct).limit(1))).scalar_one_or_none():
        return
    maker, checker = users.get("cranalyst"), users.get("credappr")
    now = datetime.now(timezone.utc)
    specs = [
        ("PL", "Personal Loan", "ប្រាក់កម្ចីផ្ទាល់ខ្លួន", "PERSONAL", "Salaried and self-employed individuals", _pv()),
        ("BL", "Small Business Loan", "ប្រាក់កម្ចីអាជីវកម្មខ្នាតតូច", "BUSINESS", "Working capital for registered businesses",
         _pv(limits={"USD": {"min": "1000", "max": "50000"}}, min_term=6, max_term=60, default_rate=Decimal("16"),
             min_rate=Decimal("12"), max_rate=Decimal("22"), grace_types=["NONE", "PRINCIPAL"], max_grace_periods=3,
             eligibility={"borrower_types": ["BUSINESS", "INDIVIDUAL"], "min_monthly_income_usd": "800"},
             collateral={"required": True, "types": ["LAND_TITLE", "VEHICLE"], "min_coverage_pct": "120"},
             required_documents=["ID", "BUSINESS", "COLLATERAL"])),
        ("MKT", "Market Vendor Loan", "ប្រាក់កម្ចីអ្នកលក់ដូរនៅផ្សារ", "UNSECURED", "Short flat-rate loans repaid weekly or monthly",
         _pv(limits={"USD": {"min": "100", "max": "1500"}, "KHR": {"min": "400000", "max": "6000000"}}, min_term=4, max_term=26,
             interest_method="FLAT", rate_unit="MONTHLY", default_rate=Decimal("2"), min_rate=Decimal("1.5"),
             max_rate=Decimal("2.5"), frequencies=["WEEKLY", "MONTHLY"], amortisations=["EQUAL_INSTALLMENT"])),
        ("AGR", "Seasonal Agriculture Loan", "ប្រាក់កម្ចីកសិកម្មតាមរដូវ", "BULLET", "Interest-only or bullet repayment after harvest",
         _pv(limits={"USD": {"min": "300", "max": "8000"}}, min_term=3, max_term=12, default_rate=Decimal("15"),
             min_rate=Decimal("12"), max_rate=Decimal("20"), day_count="ACT/365", frequencies=["MONTHLY", "AT_MATURITY"],
             amortisations=["INTEREST_ONLY", "BULLET"])),
    ]
    for code, en, km, ptype, desc, v in specs:
        p = LoanProduct(code=code, name_en=en, name_km=km, description=desc, product_type=ptype, status="ACTIVE",
                        created_by=maker.id if maker else None)
        p.versions = [LoanProductVersion(version_no=1, status="ACTIVE", effective_from=date(2026, 1, 1),
                                         change_summary="Initial version", created_by=maker.id if maker else None,
                                         submitted_by=maker.id if maker else None, submitted_at=now,
                                         decided_by=checker.id if checker else None, decided_at=now, **v)]
        if code == "PL":
            p.versions.append(LoanProductVersion(version_no=2, status="PENDING_APPROVAL", effective_from=date(2027, 1, 1),
                                                 change_summary="Raise default rate to 20 % from January 2027",
                                                 created_by=maker.id if maker else None, submitted_by=maker.id if maker else None,
                                                 submitted_at=now, **_pv(default_rate=Decimal("20"))))
        db.add(p)
    await db.flush()


# FR-AGR-002: approved starting templates (maker brmgr, checker owner). Edited copies become new versions.
TEMPLATE_BODIES = {
    "LOAN_AGREEMENT": (
        "1. {{company_name}} ({{branch_name}}) lends {{borrower_name}} the principal of {{principal}} {{currency}}.\n"
        "2. Interest is {{rate}} % {{rate_unit}}, {{interest_method}}, repaid in {{installment_count}} {{frequency}} "
        "installments of {{installment}} {{currency}} (last installment {{last_installment}}), the first on {{first_due_date}} "
        "and the last on {{maturity_date}}.\n"
        "3. Total interest {{total_interest}} {{currency}}; total repayment {{total_repayment}} {{currency}}. Fees: {{fees}}.\n"
        "4. Late payment: {{penalty}}.\n5. Security: {{collateral}}. Guarantors: {{guarantors}}.\n"
        "6. Conditions: {{conditions}}.\n"
        "7. The borrower confirms the terms were explained in a language they understand and that they received a copy.",
        "១. {{company_name}} ({{branch_name}}) ផ្តល់ប្រាក់កម្ចីដល់ {{borrower_name_km}} ចំនួន {{principal}} {{currency}}។\n"
        "២. អត្រាការប្រាក់ {{rate}} % ({{interest_method_km}}) សងចំនួន {{installment_count}} ដង ({{frequency_km}}) "
        "ក្នុងមួយដង {{installment}} {{currency}} ចាប់ពី {{first_due_date}} ដល់ {{maturity_date}}។\n"
        "៣. ការប្រាក់សរុប {{total_interest}} {{currency}}; ប្រាក់ត្រូវសងសរុប {{total_repayment}} {{currency}}។\n"
        "៤. ការពិន័យយឺតយ៉ាវ៖ {{penalty}}។\n៥. ទ្រព្យធានា៖ {{collateral}}។ អ្នកធានា៖ {{guarantors}}។\n"
        "៦. លក្ខខណ្ឌ៖ {{conditions}}។\n៧. អ្នកខ្ចីបញ្ជាក់ថាបានទទួលការពន្យល់លក្ខខណ្ឌជាភាសាដែលខ្លួនយល់ និងបានទទួលច្បាប់ចម្លង។",
    ),
    "REPAYMENT_SCHEDULE": (
        "Repayment schedule for account {{account_no}}: {{installment_count}} installments, total {{total_repayment}} {{currency}}.",
        "តារាងសងប្រាក់សម្រាប់គណនី {{account_no}}៖ {{installment_count}} ដង សរុប {{total_repayment}} {{currency}}។",
    ),
    "DISBURSEMENT_AUTHORISATION": (
        "Authorise disbursement of {{principal}} {{currency}} on account {{account_no}} to {{borrower_name}} "
        "on {{disbursement_date}}, after all pre-disbursement conditions are met: {{conditions}}.",
        "អនុញ្ញាតបញ្ចេញប្រាក់ {{principal}} {{currency}} លើគណនី {{account_no}} ជូន {{borrower_name_km}} "
        "នៅថ្ងៃ {{disbursement_date}} បន្ទាប់ពីលក្ខខណ្ឌទាំងអស់បានបំពេញ៖ {{conditions}}។",
    ),
    "BORROWER_ACKNOWLEDGEMENT": (
        "I, {{borrower_name}}, acknowledge that I received and understood the loan terms, the repayment schedule "
        "and the total cost of {{total_repayment}} {{currency}}, and that I may ask {{company_name}} about any fee.",
        "ខ្ញុំ {{borrower_name_km}} ទទួលស្គាល់ថាបានទទួល និងយល់អំពីលក្ខខណ្ឌកម្ចី តារាងសងប្រាក់ "
        "និងថ្លៃសរុប {{total_repayment}} {{currency}}។",
    ),
    "COLLATERAL_RECEIPT": (
        "{{company_name}} ({{branch_name}}) received the following collateral for account {{account_no}}: {{collateral}}. "
        "It will be returned on settlement of all obligations.",
        "{{company_name}} ({{branch_name}}) បានទទួលទ្រព្យធានាសម្រាប់គណនី {{account_no}}៖ {{collateral}}។ "
        "នឹងប្រគល់វិញនៅពេលទូទាត់កាតព្វកិច្ចទាំងអស់។",
    ),
    "GUARANTOR_AGREEMENT": (
        "The guarantor(s) {{guarantors}} guarantee repayment by {{borrower_name}} of loan {{account_no}} "
        "({{principal}} {{currency}}) under the terms of the loan agreement.",
        "អ្នកធានា {{guarantors}} ធានាការសងប្រាក់របស់ {{borrower_name_km}} សម្រាប់កម្ចី {{account_no}} "
        "({{principal}} {{currency}}) តាមលក្ខខណ្ឌកិច្ចសន្យាខ្ចីប្រាក់។",
    ),
}


async def seed_templates(db: AsyncSession, users: dict) -> None:
    from datetime import datetime, timezone

    from app.models.origination import DocumentTemplate
    from app.services.agreements import TITLES

    if (await db.execute(select(DocumentTemplate).limit(1))).scalar_one_or_none():
        return
    maker, checker = users.get("brmgr"), users.get("owner")
    now = datetime.now(timezone.utc)
    for doc_type, (en, km) in TEMPLATE_BODIES.items():
        t_en, t_km = TITLES[doc_type]
        for lang in ("EN", "KM", "BILINGUAL"):
            db.add(DocumentTemplate(doc_type=doc_type, language=lang, version_no=1, title_en=t_en, title_km=t_km,
                                    body_en=en if lang != "KM" else "", body_km=km if lang != "EN" else "",
                                    status="APPROVED", created_by=maker.id if maker else None,
                                    submitted_by=maker.id if maker else None, approved_by=checker.id if checker else None,
                                    approved_at=now))
    await db.flush()


# §12.1 illustrative chart of accounts (to be confirmed by the accountant, V-10) and default posting roles.
CHART_OF_ACCOUNTS = [
    ("1000", "Cash on hand", "សាច់ប្រាក់ក្នុងដៃ", "ASSET"),
    ("1010", "Bank accounts", "គណនីធនាគារ", "ASSET"),
    ("1100", "Loans receivable - principal", "ឥណទានត្រូវទទួល - ប្រាក់ដើម", "ASSET"),
    ("1110", "Interest receivable", "ការប្រាក់ត្រូវទទួល", "ASSET"),
    ("1120", "Fees and penalties receivable", "កម្រៃ និងប្រាក់ពិន័យត្រូវទទួល", "ASSET"),
    ("1115", "Interest in suspense", "ការប្រាក់ព្យួរទុក", "CONTRA_ASSET"),
    ("1125", "Fees in suspense", "កម្រៃព្យួរទុក", "CONTRA_ASSET"),
    ("1126", "Penalties in suspense", "ប្រាក់ពិន័យព្យួរទុក", "CONTRA_ASSET"),
    ("1190", "Allowance for loan losses", "សំវិធានធនសម្រាប់ការខាតបង់ឥណទាន", "CONTRA_ASSET"),
    ("1200", "Collateral held for sale", "ទ្រព្យធានាកាន់កាប់សម្រាប់លក់", "ASSET"),
    ("2000", "Accounts payable", "គណនីត្រូវបង់", "LIABILITY"),
    ("2100", "Unapplied borrower payments", "ប្រាក់អ្នកខ្ចីមិនទាន់កាត់កង", "LIABILITY"),
    ("2110", "Deferred fee income", "ចំណូលកម្រៃពន្យារ", "LIABILITY"),
    ("2190", "Refinancing clearing", "គណនីជម្រះការរៀបចំហិរញ្ញប្បទានឡើងវិញ", "LIABILITY"),
    ("3000", "Owner's equity", "មូលធនម្ចាស់", "EQUITY"),
    ("4000", "Interest income", "ចំណូលការប្រាក់", "REVENUE"),
    ("4100", "Fee income", "ចំណូលកម្រៃ", "REVENUE"),
    ("4200", "Penalty income", "ចំណូលប្រាក់ពិន័យ", "REVENUE"),
    ("4300", "Recoveries of written-off loans", "ការប្រមូលមកវិញនៃឥណទានលុបចោល", "REVENUE"),
    ("5000", "Impairment expense", "ចំណាយលើការធ្លាក់ថ្លៃ", "EXPENSE"),
    ("5100", "Write-off expense", "ចំណាយលុបចោលឥណទាន", "EXPENSE"),
    ("5200", "Operating expenses", "ចំណាយប្រតិបត្តិការ", "EXPENSE"),
    ("5900", "Cash over / short and rounding", "សាច់ប្រាក់លើស/ខ្វះ និងការបង្គត់", "EXPENSE"),
    ("2900", "Migration suspense", "គណនីព្យួរសម្រាប់ការផ្ទេរទិន្នន័យ", "LIABILITY"),
    ("9000", "Memo: written-off loans", "កំណត់ចំណាំ៖ ឥណទានលុបចោល", "MEMO"),
    ("9010", "Memo contra: written-off loans", "កំណត់ចំណាំផ្ទុយ៖ ឥណទានលុបចោល", "MEMO"),
]
DEFAULT_MAPPINGS = {
    "CASH": "1000", "BANK_TRANSFER": "1010", "WALLET": "1010", "LOAN_PRINCIPAL": "1100", "INTEREST_RECEIVABLE": "1110",
    "FEE_RECEIVABLE": "1120", "PENALTY_RECEIVABLE": "1120", "INTEREST_INCOME": "4000", "FEE_INCOME": "4100",
    "PENALTY_INCOME": "4200", "UNAPPLIED": "2100", "CASH_OVER_SHORT": "5900",
}
# Phase 7 roles, added to existing installations when missing (write-off and recovery, §11.6 examples 7-8)
PHASE7_MAPPINGS = {"LOAN_LOSS_ALLOWANCE": "1190", "WRITE_OFF_EXPENSE": "5100", "RECOVERY_INCOME": "4300",
                   "WRITTEN_OFF_MEMO": "9000", "WRITTEN_OFF_MEMO_CONTRA": "9010"}
# Phase 8: recognition (FR-ACC-006, FR-PEN-009) and provisioning (FR-ACC-008, §12.2 row 15)
PHASE8_MAPPINGS = {"INTEREST_SUSPENSE": "1115", "FEE_SUSPENSE": "1125", "PENALTY_SUSPENSE": "1126",
                   "DEFERRED_FEE_INCOME": "2110", "IMPAIRMENT_EXPENSE": "5000"}
# Phase 9: refinancing (FR-RST-009) - the new loan's disbursement credits the clearing account, the old loan's payoff debits it
PHASE9_MAPPINGS = {"REFINANCE": "2190"}


async def seed_accounting(db: AsyncSession) -> None:
    from app.models.accounting import AccountMapping, GLAccount

    have = {a.code for a in (await db.execute(select(GLAccount))).scalars().all()}
    for code, en, km, kind in CHART_OF_ACCOUNTS:
        if code not in have:
            db.add(GLAccount(code=code, name_en=en, name_km=km, account_type=kind))
    if not (await db.execute(select(AccountMapping).limit(1))).scalar_one_or_none():
        for key, code in DEFAULT_MAPPINGS.items():
            db.add(AccountMapping(key=key, account_code=code))
    # §20.7: opening balances are posted against the migration suspense account, which must net to zero
    if not (await db.execute(select(AccountMapping).where(AccountMapping.key == "MIGRATION_SUSPENSE"))).scalars().first():
        db.add(AccountMapping(key="MIGRATION_SUSPENSE", account_code="2900"))
    for key, code in {**PHASE7_MAPPINGS, **PHASE8_MAPPINGS, **PHASE9_MAPPINGS}.items():
        if not (await db.execute(select(AccountMapping).where(AccountMapping.key == key))).scalars().first():
            db.add(AccountMapping(key=key, account_code=code))
    await db.flush()
