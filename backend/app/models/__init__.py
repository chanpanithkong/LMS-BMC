"""Import every model module here so Base.metadata sees all tables (used by create_all and Alembic)."""
from app.models.auth import (
    Attachment,
    AuditLog,
    BackgroundJobRun,
    Branch,
    DocumentSequence,
    LoginHistory,
    Notification,
    RefreshToken,
    Role,
    RolePermission,
    SystemSetting,
    TaxCode,
    Tenant,
    User,
)

from app.models.org import Currency, ExchangeRate, Holiday, HolidayCalendar
from app.models.borrowers import Borrower, BorrowerContact, BorrowerIncome, BorrowerLiability, BorrowerNote
from app.models.documents import Document, DocumentAccessLog, DocumentCategory, DocumentVersion
from app.models.products import LoanProduct, LoanProductVersion
from app.models.origination import (
    ApplicationComment, ApplicationCondition, ApplicationStatusHistory, ApplicationVersion, ApprovalDecision,
    CreditAssessment, DocumentTemplate, GeneratedDocument, Loan, LoanApplication, LoanStatusHistory, PolicyException,
)
from app.models.collateral import (
    CollateralAsset, CollateralLink, CollateralMovement, CollateralValuation, GuaranteeLink, Guarantor,
)
# __MODULE_MODEL_IMPORTS__  (add: from app.models.<module> import ...)

__all__ = [
    "Attachment",
    "AuditLog",
    "BackgroundJobRun",
    "Branch",
    "DocumentSequence",
    "LoginHistory",
    "Notification",
    "RefreshToken",
    "Role",
    "RolePermission",
    "SystemSetting",
    "TaxCode",
    "Tenant",
    "User",
    "Currency",
    "ExchangeRate",
    "Holiday",
    "HolidayCalendar",
]
