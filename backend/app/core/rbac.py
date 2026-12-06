"""Role & permission catalogue — LMS-SRS-001 §5.1 roles and §5.2 proposed default permission matrix.

Written by hand: the SRS matrix uses ●/○ marks that the generator cannot parse. "○ limited" cells are
given the narrowest flags that let the role do its stated job; record scope (own branch) is enforced by
`branch_scope()` in app/core/deps.py, not by these flags.

Module keys must match:
  - require_permission("<module>", "<action>") in app/api/v1/*.py
  - `module` in frontend/src/lib/nav.ts
Flags: V=view C=create U=update D=delete A=approve J=reject P=process(post/issue/start/deliver)
       R=reverse X=cancel/void/retire E=export/print M=manage(activate/import/configure)
"""
import re
from typing import Dict, List, Tuple

# Platform modules that every app has (do not remove).
CORE_MODULES: List[str] = ["dashboard", "users", "roles", "settings", "notifications", "reports"]

# Business modules for the delivered phases (SRS module codes in brackets).
BUSINESS_MODULES: List[str] = [
    "audit",       # AUD — audit log, login history
    "borrowers",   # BOR — borrower register; update implies full identification data (BR-SEC-004)
    "documents",   # FIL — document library, versions, access log
    "products",    # PRD — loan product versions and approval
    "calculator",  # CALC — stateless schedule preview
    "applications",  # APP — loan applications; approve = waive documents, run expiry
    "assessments",   # CRA — analyst assessment and recommendation
    "approvals",     # CRA — credit decisions within personal limits (FR-CRA-007)
    "exceptions",    # CRA — policy exception authority (FR-CRA-010)
    "loans",         # LOAN/AGR — loan accounts, agreements, acceptance
    "collateral",    # CLT — collateral and guarantors
    "templates",     # AGR — document templates (maker-checker)
    "disbursements",  # DISB — request (C), authorise (A), confirm / fail (P), reversal request (R) and approval (A)
    "repayments",     # PAY/LOAN — record (C), reversal request (R) and approval (A), backdating approval (A), receipts (E)
    "cashier",        # PAY §12.6 — cashier sessions: open/close own (C,P), review variances (A)
    "accounting",     # ACC — chart, mappings, journals (C), approval (A), periods, end of day (P), reconciliation
    "collections",    # COLL — cases, contacts (C), promises (C/U), assignment and hours override (A)
    "charges",        # PEN — penalties/fees view, waiver request (C), approval within limits (A), recalculation (A)
    "settlements",    # CLS / FR-PAY-011 — quotes and settlement (C), closure (P), refund request (C), approval (A), pay-out (P)
    "modifications",  # RST — request (C), approve/reject (A), borrower acceptance (U), cancel (X)
    "communications",  # NTF — message log (V), consent (U), dispatch/retry (P), templates (M)
    "migration",      # §20.7 — legacy import (C), post opening balances (P), finance sign-off (A), reconciliation export (E)
    "golive",         # §21.7 — go-live readiness checks, backups and restore evidence (view)
    "writeoffs",      # WF-15 — write-off proposal (C), Owner approval (A/J), withdraw (X), recoveries on written-off loans (P)
    "pawn",           # PWN §6.23 — inspection/custody (C,U), tickets, redemption, extension (P), valuations and disposals (A/J), enable (M)
    "gateway",        # phase 7 — payment gateway: provider set-up (M), unmatched payment queue (V), match/refund (P), approve (A)
    "portal",         # phase 7 — borrower self-service portal: enrol borrowers (C), reset (U), revoke (X), settings (M)
    # __BUSINESS_MODULES__
]

MODULES: List[str] = CORE_MODULES + [m for m in BUSINESS_MODULES if m not in CORE_MODULES]

# Roles whose data scope is every branch (SRS §5.1 head-office roles, FR-AUTH-005). Others see their own branch.
ALL_BRANCH_ROLES = {"SUPER_ADMIN", "SYSADMIN", "OWNER", "CRANALYST", "CREDAPPR", "ACCT", "AUDITOR"}

# Roles carrying financial permissions: granting them needs Business Owner approval (BR-SEC-002, FR-AUTH-007).
FINANCIAL_ROLES = {"OWNER", "BRMGR", "CREDAPPR", "CASHIER", "ACCT"}

# Role code -> (Name EN, Name KM, Description). SUPER_ADMIN is the installation bootstrap account only.
ROLE_DEFINITIONS: Dict[str, Tuple[str, str, str]] = {
    "SUPER_ADMIN": ("Super Administrator", "អ្នកគ្រប់គ្រងប្រព័ន្ធជាន់ខ្ពស់", "Installation bootstrap account; not an SRS role. Disable after go-live."),
    "SYSADMIN": ("System Administrator", "អ្នកគ្រប់គ្រងប្រព័ន្ធ", "Users, roles, configuration. No financial permissions by default."),
    "OWNER": ("Business Owner", "ម្ចាស់អាជីវកម្ម", "Oversight; highest approvals; exception and financial permission approval"),
    "BRMGR": ("Branch Manager", "ប្រធានសាខា", "Branch operations; reviews; approvals within limits; duplicate review"),
    "LOANOFF": ("Loan Officer", "មន្ត្រីឥណទាន", "Borrowers, applications, documents, disbursement requests"),
    "CRANALYST": ("Credit Analyst", "អ្នកវិភាគឥណទាន", "Credit assessment and recommendation"),
    "CREDAPPR": ("Credit Approver", "អ្នកអនុម័តឥណទាន", "Approve, reject, escalate within limits"),
    "CASHIER": ("Cashier", "បេឡាករ", "Cash disbursements, repayments, receipts"),
    "ACCT": ("Accountant", "គណនេយ្យករ", "Journals, reconciliation, currencies and exchange rates"),
    "COLLOFF": ("Collection Officer", "មន្ត្រីប្រមូលប្រាក់", "Assigned overdue accounts, contacts, promises"),
    "CLTOFF": ("Collateral Officer", "មន្ត្រីទ្រព្យធានា", "Collateral registration, valuation, custody, release"),
    "AUDITOR": ("Auditor", "សវនករ", "Read-only access including audit logs"),
    "READONLY": ("Read-only User", "អ្នកប្រើអានតែប៉ុណ្ណោះ", "View permitted non-sensitive data"),
}

_V = "V"
DEFAULT_RBAC_MATRIX: Dict[str, Dict[str, str]] = {
    "SUPER_ADMIN": {m: "V,C,U,D,A,J,P,R,X,E,M" for m in MODULES},
    # Manage users and roles ●; reports/audit "technical" only; no borrower or product rights (BR-SEC-002).
    "SYSADMIN": {"gateway": "V,M", "portal": "V,M", "golive": "V,E", "communications": "V,M", "dashboard": _V, "users": "V,C,U,D", "roles": "V,U", "settings": "V,U", "notifications": "V,U",
                 "reports": _V, "audit": "V,E"},
    # Users ○ approve (financial grants); products ● approve; borrowers ●; reports/audit ●.
    "OWNER": {"writeoffs": "V,A,J,X,E", "pawn": "V,A,J,E,M", "gateway": "V,A,E,M", "portal": "V,X", "migration": "V,A,E", "golive": "V,E", "collections": "V,A,E", "charges": "V,A,J", "settlements": "V,A,E", "modifications": "V,A,J", "communications": "V,U,M", "disbursements": "V,A,E", "repayments": "V,A,E", "cashier": "V,A", "accounting": "V,A,J,E", "applications": "V,E", "assessments": "V", "approvals": "V,A,J", "exceptions": "V,A,J", "loans": "V,X,E", "collateral": "V,A,E", "templates": "V,C,U,A", "dashboard": "V,E", "users": "V,A", "roles": "V,A", "settings": "V,U,A", "notifications": "V,U",
              "reports": "V,E", "audit": "V,E", "borrowers": "V,C,U,A,E", "documents": "V,C,U,D,E",
              "products": "V,C,U,A,J,X,E", "calculator": _V},
    # Products ○ propose; borrowers ● incl. duplicate confirmation (FR-BOR-008); audit ○ branch.
    "BRMGR": {"writeoffs": "V", "pawn": "V,A,J,E", "gateway": "V", "portal": "V,C,U,X", "collections": "V,C,U,A,E", "charges": "V,C,A,J", "settlements": "V,C,A,P,E", "modifications": "V,C,A,J,X", "communications": "V,U,P", "disbursements": "V,A,X,E", "repayments": "V,A,E", "cashier": "V,A", "applications": "V,U,P,A,E", "assessments": "V", "approvals": "V,A,J", "loans": "V,U,X,E", "collateral": "V,A", "templates": "V,C,U,A", "dashboard": _V, "settings": _V, "notifications": "V,U", "reports": "V,E", "audit": _V,
              "borrowers": "V,C,U,A,E", "documents": "V,C,U", "products": "V,C,U", "calculator": _V},
    "LOANOFF": {"pawn": "V", "portal": "V,C,U", "collections": "V,C,U", "charges": "V,C", "settlements": "V,C", "modifications": "V,C,U,X", "communications": "V,U", "disbursements": "V,C,X", "repayments": "V", "applications": "V,C,U,X", "loans": "V,U", "collateral": "V,C,U", "templates": "V", "dashboard": _V, "notifications": "V,U", "reports": _V, "borrowers": "V,C,U",
                "documents": "V,C,U", "products": _V, "calculator": _V},
    # Borrowers ○ view (no full ID); products ○ propose.
    "CRANALYST": {"modifications": "V", "applications": "V,P", "assessments": "V,C,U,P", "loans": "V", "collateral": "V", "dashboard": _V, "notifications": "V,U", "reports": "V,E", "borrowers": _V, "documents": _V,
                  "products": "V,C,U", "calculator": _V},
    # Products ○ approve within limit.
    "CREDAPPR": {"modifications": "V,A,J", "charges": "V", "disbursements": "V,A", "applications": "V", "assessments": "V", "approvals": "V,A,J", "loans": "V", "collateral": "V,A", "dashboard": _V, "notifications": "V,U", "reports": "V,E", "borrowers": _V, "documents": _V,
                 "products": "V,A,J", "calculator": _V},
    # Borrowers ○ basic: no documents, no full identification (AT-BOR-02).
    "CASHIER": {"writeoffs": "V,P", "pawn": "V,C,P", "gateway": "V", "settlements": "V,C,P", "charges": "V", "collections": "V", "disbursements": "V,P", "repayments": "V,C,R,E", "cashier": "V,C,P", "loans": "V", "dashboard": _V, "notifications": "V,U", "reports": _V, "borrowers": _V, "calculator": _V},
    # Currencies and exchange rates (FR-ORG-003/004); products ○ accounting view.
    "ACCT": {"writeoffs": "V,C,P,E", "pawn": "V,E", "gateway": "V,C,U,P,E,M", "migration": "V,C,P,X,E", "golive": "V", "settlements": "V,A,P,E", "charges": "V", "collections": "V", "modifications": "V", "disbursements": "V,P,R,E", "repayments": "V,R,E", "cashier": "V,A", "accounting": "V,C,U,P,E", "loans": "V", "dashboard": _V, "settings": "V,U", "notifications": "V,U", "reports": "V,E", "borrowers": _V,
             "products": _V, "calculator": _V},
    "COLLOFF": {"writeoffs": "V", "collections": "V,C,U", "charges": "V,C", "settlements": "V", "communications": "V", "repayments": "V", "loans": "V", "collateral": "V", "dashboard": _V, "notifications": "V,U", "reports": _V, "borrowers": _V},
    "CLTOFF": {"pawn": "V,C,U,P", "applications": "V", "loans": "V", "collateral": "V,C,U,P", "dashboard": _V, "notifications": "V,U", "reports": _V, "borrowers": _V, "documents": "V,C"},
    "AUDITOR": {"writeoffs": "V,E", "pawn": "V,E", "gateway": "V,E", "portal": "V", "migration": "V,E", "golive": "V,E", "collections": "V,E", "charges": "V", "settlements": "V", "modifications": "V", "communications": "V", "disbursements": "V,E", "repayments": "V,E", "cashier": "V", "accounting": "V,E", "applications": "V", "assessments": "V", "approvals": "V", "exceptions": "V", "loans": "V", "collateral": "V", "templates": "V", "dashboard": _V, "users": _V, "roles": _V, "settings": _V, "notifications": "V,U",
                "reports": "V,E", "audit": "V,E", "borrowers": _V, "documents": _V, "products": _V, "calculator": _V},
    "READONLY": {"repayments": "V", "applications": "V", "loans": "V", "dashboard": _V, "notifications": "V,U", "reports": _V, "borrowers": _V, "products": _V},
}


def parse_flags(flag_str: str) -> dict[str, bool]:
    """Accepts "V,C,U" or compact SRS form "VCUDAJPXE"; dashes/blank mean no access."""
    flags = set(re.sub(r"[^VCUDAJPRXEM]", "", (flag_str or "").upper()))
    return {
        "can_view": "V" in flags,
        "can_create": "C" in flags,
        "can_update": "U" in flags,
        "can_delete": "D" in flags,
        "can_approve": "A" in flags,
        "can_reject": "J" in flags,
        "can_process": "P" in flags,
        "can_reverse": "R" in flags,
        "can_cancel": "X" in flags,
        "can_export": "E" in flags,
        "can_manage": "M" in flags,
    }
