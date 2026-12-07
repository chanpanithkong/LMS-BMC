"""Import every model module here so Base.metadata sees all tables (used by create_all and Alembic)."""
from app.models.auth import (
    Attachment,
    AuditLog,
    BackgroundJobRun,
    Branch,
    DocumentSequence,
    LoginHistory,
    Notification,
    RateLimitCounter,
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
from app.models.accounting import AccountingPeriod, AccountMapping, GLAccount, JournalEntry, JournalLine
from app.models.ledger import (
    BackdateApproval, CashierSession, Disbursement, EodRun, IdempotencyRecord, LoanBalance, LoanBalanceSnapshot,
    LoanInstallment, LoanTransaction, Repayment, RepaymentAllocation, ReversalRequest,
)
from app.models.servicing import (  # noqa: F401
    BorrowerConsent, ChargeWaiver, CollectionCase, CollectionContact, Communication, LoanModification, MessageTemplate,
    PenaltyCharge, PromiseToPay, Refund, SettlementQuote, WriteOff,
)
from app.models.migration import MigrationBatch  # noqa: F401
from app.models.gateway import GatewayPayment, GatewaySettlement, PaymentProvider  # noqa: F401
from app.models.portal import PortalAccount, PortalOtp  # noqa: F401
from app.models.finance import (  # noqa: F401
    ApprovalDelegation, BankMatch, BankStatement, BankStatementLine, ProvisionLine, ProvisionPolicy, ProvisionRun, RateIndex,
    RateIndexValue,
)
from app.models.pawn import PawnDisposal, PawnIncident, PawnInspection, PawnTicket, PawnVaultCount  # noqa: F401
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
