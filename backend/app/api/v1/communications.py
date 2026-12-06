"""NTF (§6.20, PG-22): message templates, borrower consent and preferences, message log, dispatch and retry."""
from datetime import date, datetime, timezone
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import conflict, not_found
from app.models.borrowers import Borrower
from app.models.origination import Loan
from app.models.servicing import BorrowerConsent, Communication, MessageTemplate
from app.schemas.common import ok
from app.services import comms
from app.services.common import record_audit_log

router = APIRouter(tags=["Communications"])


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


def _tpl(t: MessageTemplate) -> dict:
    return {"id": str(t.id), "code": t.code, "channel": t.channel, "language": t.language, "subject": t.subject, "body": t.body,
            "mandatory": t.mandatory, "is_active": t.is_active, "version_no": t.version_no, "updated_at": t.updated_at.isoformat()}


@router.get("/message-templates")
async def list_templates(current_user: CurrentUser = Depends(require_permission("communications", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MessageTemplate).order_by(MessageTemplate.code, MessageTemplate.channel, MessageTemplate.language))).scalars().all()
    return ok([_tpl(t) for t in rows])


class TemplateIn(BaseModel):
    subject: Optional[str] = Field(default=None, max_length=200)
    body: str = Field(min_length=3, max_length=2000)
    mandatory: Optional[bool] = None
    is_active: Optional[bool] = None


@router.put("/message-templates/{tid}")
async def update_template(tid: uuid.UUID, payload: TemplateIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("communications", "manage")), db: AsyncSession = Depends(get_db)):
    t = (await db.execute(select(MessageTemplate).where(MessageTemplate.id == tid))).scalar_one_or_none()
    if not t:
        raise not_found("Template")
    old = _tpl(t)
    t.subject, t.body = payload.subject if t.channel == "EMAIL" else None, payload.body
    if payload.mandatory is not None:
        t.mandatory = payload.mandatory
    if payload.is_active is not None:
        t.is_active = payload.is_active
    t.version_no += 1
    await _audit(db, request, current_user, "UPDATE", "MessageTemplate", t.id, {"body": old["body"], "version": old["version_no"]},
                 {"body": t.body, "version": t.version_no})
    await db.commit()
    return ok(_tpl(t))


# ============================================================================ consent (FR-NTF-005, FR-COLL-009)
class ConsentIn(BaseModel):
    language: Literal["EN", "KM"] = "KM"
    sms_opt_in: bool = False
    email_opt_in: bool = False
    reminders_opt_out: bool = False
    references_consent: bool = False
    consent_on: Optional[date] = None
    evidence: Optional[str] = Field(default=None, max_length=200)


def _consent(c: Optional[BorrowerConsent]) -> dict:
    if not c:
        return {"recorded": False, "language": "KM", "sms_opt_in": False, "email_opt_in": False, "reminders_opt_out": False,
                "references_consent": False, "consent_on": None, "evidence": None}
    return {"recorded": True, "language": c.language, "sms_opt_in": c.sms_opt_in, "email_opt_in": c.email_opt_in,
            "reminders_opt_out": c.reminders_opt_out, "references_consent": c.references_consent,
            "consent_on": c.consent_on.isoformat() if c.consent_on else None, "evidence": c.evidence, "updated_at": c.updated_at.isoformat()}


async def _borrower(db, bid, user) -> Borrower:
    b = (await db.execute(select(Borrower).where(Borrower.id == bid))).scalar_one_or_none()
    if not b:
        raise not_found("Borrower")
    ensure_in_scope(user, b.branch_id, "Borrower")
    return b


@router.get("/borrowers/{borrower_id}/consent")
async def get_consent(borrower_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("borrowers", "view")),
                      db: AsyncSession = Depends(get_db)):
    b = await _borrower(db, borrower_id, current_user)
    return ok(_consent(await comms.consent_of(db, b.id)))


@router.put("/borrowers/{borrower_id}/consent")
async def put_consent(borrower_id: uuid.UUID, payload: ConsentIn, request: Request,
                      current_user: CurrentUser = Depends(require_permission("communications", "update")), db: AsyncSession = Depends(get_db)):
    b = await _borrower(db, borrower_id, current_user)
    c = await comms.consent_of(db, b.id)
    old = _consent(c)
    if c is None:
        c = BorrowerConsent(borrower_id=b.id, created_by=current_user.id)
        db.add(c)
    for k, v in payload.model_dump().items():
        setattr(c, k, v)
    c.consent_on = payload.consent_on or date.today()
    await db.flush()
    await _audit(db, request, current_user, "UPDATE_CONSENT", "Borrower", b.id, old, _consent(c))
    await db.commit()
    return ok(_consent(c))


# ============================================================================ message log
def _msg(c: Communication, loan: Optional[Loan] = None) -> dict:
    return {"id": str(c.id), "loan_id": str(c.loan_id) if c.loan_id else None, "account_no": loan.account_no if loan else None,
            "borrower_id": str(c.borrower_id) if c.borrower_id else None, "template_code": c.template_code, "channel": c.channel,
            "language": c.language, "recipient": c.recipient, "subject": c.subject, "body": "Portal sign-in code (hidden)" if c.template_code == "PORTAL_OTP" else c.body, "status": c.status,
            "attempts": c.attempts, "last_error": c.last_error, "created_at": c.created_at.isoformat(),
            "sent_at": c.sent_at.isoformat() if c.sent_at else None,
            "next_attempt_at": c.next_attempt_at.isoformat() if c.next_attempt_at and c.status == "QUEUED" else None}


@router.get("/communications")
async def list_messages(status: Optional[str] = None, loan_id: Optional[uuid.UUID] = None, borrower_id: Optional[uuid.UUID] = None,
                        current_user: CurrentUser = Depends(require_permission("communications", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(Communication, Loan).outerjoin(Loan, Loan.id == Communication.loan_id).order_by(Communication.created_at.desc()).limit(300)
    if status:
        stmt = stmt.where(Communication.status == status)
    if loan_id:
        stmt = stmt.where(Communication.loan_id == loan_id)
    if borrower_id:
        stmt = stmt.where(Communication.borrower_id == borrower_id)
    if (s := branch_scope(current_user)) is not None:
        stmt = stmt.where(Loan.branch_id == s)
    return ok([_msg(c, l) for c, l in (await db.execute(stmt)).all()])


@router.post("/communications/dispatch")
async def dispatch(request: Request, current_user: CurrentUser = Depends(require_permission("communications", "process")),
                   db: AsyncSession = Depends(get_db)):
    stats = await comms.dispatch(db)
    await _audit(db, request, current_user, "DISPATCH", "Communication", "-", None, stats)
    await db.commit()
    return ok(stats)


@router.post("/communications/{mid}/retry")
async def retry(mid: uuid.UUID, request: Request, current_user: CurrentUser = Depends(require_permission("communications", "process")),
                db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(Communication).where(Communication.id == mid))).scalar_one_or_none()
    if not c:
        raise not_found("Message")
    if c.status not in ("FAILED", "BLOCKED") or (c.status == "BLOCKED" and "provider" not in (c.last_error or "")):
        raise conflict("INVALID_STATE", f"Message is {c.status}: {c.last_error or ''}".strip(), "សារនេះមិនអាចផ្ញើម្តងទៀត")
    old = c.status
    c.status, c.attempts, c.next_attempt_at = "QUEUED", 0, datetime.now(timezone.utc)
    await _audit(db, request, current_user, "RETRY", "Communication", c.id, {"status": old}, {"status": "QUEUED"})
    await db.commit()
    return ok(_msg(c))
