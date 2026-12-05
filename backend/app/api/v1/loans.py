"""LOAN (origination part) + AGR (§6.8): loan accounts created at approval, document templates with approval,
generated documents, executed versions and acceptance of terms."""
from datetime import date, datetime, timezone
import json
from typing import List, Literal, Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, not_found, unprocessable
from app.models.auth import Branch, User
from app.models.borrowers import Borrower
from app.models.collateral import CollateralAsset, CollateralLink, GuaranteeLink, Guarantor
from app.models.origination import (
    DOCUMENT_TYPES, GENERATED_TYPES, LOAN_TRANSITIONS, ApplicationCondition, DocumentTemplate, GeneratedDocument, Loan,
    LoanApplication, LoanStatusHistory,
)
from app.models.products import LoanProduct, LoanProductVersion
from app.schemas.common import ok
from app.services import agreements as agr
from app.services.common import assert_transition, paginate, record_audit_log
from app.services.storage_service import load_object, store_object

router = APIRouter(tags=["Loans & Agreements"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _audit(db, request, user, action, entity, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type=entity, entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db: AsyncSession) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


# ============================================================================ templates (FR-AGR-002)
class TemplateIn(BaseModel):
    doc_type: Literal["LOAN_AGREEMENT", "REPAYMENT_SCHEDULE", "DISBURSEMENT_AUTHORISATION", "BORROWER_ACKNOWLEDGEMENT",
                      "COLLATERAL_RECEIPT", "GUARANTOR_AGREEMENT", "PAYMENT_RECEIPT", "LOAN_STATEMENT",
                      "RESTRUCTURING_AGREEMENT", "CLOSURE_CONFIRMATION"]
    language: Literal["EN", "KM", "BILINGUAL"]
    title_en: str = Field(..., min_length=2, max_length=160)
    title_km: Optional[str] = Field(None, max_length=160)
    body_en: str = Field("", max_length=20000)
    body_km: str = Field("", max_length=20000)


class TemplatePatch(BaseModel):
    title_en: Optional[str] = Field(None, min_length=2, max_length=160)
    title_km: Optional[str] = Field(None, max_length=160)
    body_en: Optional[str] = Field(None, max_length=20000)
    body_km: Optional[str] = Field(None, max_length=20000)


class Reason(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000)


def _tpl(t: DocumentTemplate, names: dict) -> dict:
    return {"id": str(t.id), "doc_type": t.doc_type, "language": t.language, "version_no": t.version_no,
            "title_en": t.title_en, "title_km": t.title_km, "body_en": t.body_en, "body_km": t.body_km, "status": t.status,
            "created_by": names.get(t.created_by), "submitted_by": names.get(t.submitted_by),
            "approved_by": names.get(t.approved_by), "approved_at": t.approved_at.isoformat() if t.approved_at else None,
            "decision_reason": t.decision_reason, "created_at": t.created_at.isoformat()}


async def _template(db, tid: uuid.UUID) -> DocumentTemplate:
    t = (await db.execute(select(DocumentTemplate).where(DocumentTemplate.id == tid))).scalar_one_or_none()
    if not t:
        raise not_found("Template")
    return t


@router.get("/document-templates")
async def list_templates(doc_type: Optional[str] = None, current_user: CurrentUser = Depends(require_permission("templates", "view")),
                         db: AsyncSession = Depends(get_db)):
    stmt = select(DocumentTemplate).order_by(DocumentTemplate.doc_type, DocumentTemplate.language, DocumentTemplate.version_no.desc())
    if doc_type:
        stmt = stmt.where(DocumentTemplate.doc_type == doc_type)
    names = await _names(db)
    return ok([_tpl(t, names) for t in (await db.execute(stmt)).scalars().all()])


@router.get("/document-templates/placeholders")
async def placeholders(_: CurrentUser = Depends(require_permission("templates", "view"))):
    return ok({"placeholders": list(agr.PLACEHOLDERS), "document_types": list(DOCUMENT_TYPES), "generated_types": list(GENERATED_TYPES)})


@router.post("/document-templates", status_code=201)
async def create_template(payload: TemplateIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("templates", "create")),
                          db: AsyncSession = Depends(get_db)):
    """A new version for a document type and language, starting as a draft."""
    last = (await db.execute(select(func.max(DocumentTemplate.version_no)).where(
        DocumentTemplate.doc_type == payload.doc_type, DocumentTemplate.language == payload.language))).scalar() or 0
    t = DocumentTemplate(**payload.model_dump(), version_no=last + 1, status="DRAFT", created_by=current_user.id)
    db.add(t)
    await db.flush()
    await _audit(db, request, current_user, "CREATE", "DocumentTemplate", t.id, None,
                 {"doc_type": t.doc_type, "language": t.language, "version_no": t.version_no})
    await db.commit()
    return ok(_tpl(t, await _names(db)))


@router.put("/document-templates/{tid}")
async def edit_template(tid: uuid.UUID, payload: TemplatePatch, request: Request,
                        current_user: CurrentUser = Depends(require_permission("templates", "update")),
                        db: AsyncSession = Depends(get_db)):
    t = await _template(db, tid)
    if t.status not in ("DRAFT", "REJECTED"):
        raise conflict("VERSION_IMMUTABLE", "Only draft templates can be edited; create a new version",
                       "អាចកែបានតែគំរូសេចក្តីព្រាង; សូមបង្កើតកំណែថ្មី")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(t, k, v)
    t.status = "DRAFT"
    await _audit(db, request, current_user, "UPDATE", "DocumentTemplate", t.id, None, {"fields": list(data)})
    await db.commit()
    return ok(_tpl(t, await _names(db)))


@router.post("/document-templates/{tid}/submit")
async def submit_template(tid: uuid.UUID, request: Request,
                          current_user: CurrentUser = Depends(require_permission("templates", "update")),
                          db: AsyncSession = Depends(get_db)):
    t = await _template(db, tid)
    if t.status != "DRAFT":
        raise conflict("INVALID_STATUS_TRANSITION", f"Template is {t.status}", "គំរូមិនមែនជាសេចក្តីព្រាង")
    t.status, t.submitted_by = "PENDING_APPROVAL", current_user.id
    await _audit(db, request, current_user, "SUBMIT", "DocumentTemplate", t.id, {"status": "DRAFT"}, {"status": t.status})
    await db.commit()
    return ok(_tpl(t, await _names(db)))


@router.post("/document-templates/{tid}/approve")
async def approve_template(tid: uuid.UUID, payload: Reason, request: Request,
                           current_user: CurrentUser = Depends(require_permission("templates", "approve")),
                           db: AsyncSession = Depends(get_db)):
    t = await _template(db, tid)
    if t.status != "PENDING_APPROVAL":
        raise conflict("INVALID_STATUS_TRANSITION", f"Template is {t.status}", "គំរូមិនកំពុងរង់ចាំការអនុម័ត")
    if current_user.id in (t.created_by, t.submitted_by):
        raise AppException(403, "SOD_VIOLATION", "A template is approved by someone other than its author",
                           "គំរូត្រូវអនុម័តដោយអ្នកផ្សេងក្រៅពីអ្នកសរសេរ")
    for old in (await db.execute(select(DocumentTemplate).where(DocumentTemplate.doc_type == t.doc_type,
                                                                DocumentTemplate.language == t.language,
                                                                DocumentTemplate.status == "APPROVED"))).scalars().all():
        old.status = "RETIRED"
    t.status, t.approved_by, t.approved_at, t.decision_reason = "APPROVED", current_user.id, _now(), payload.reason
    await _audit(db, request, current_user, "APPROVE", "DocumentTemplate", t.id, {"status": "PENDING_APPROVAL"},
                 {"status": "APPROVED", "version_no": t.version_no}, payload.reason)
    await db.commit()
    return ok(_tpl(t, await _names(db)))


@router.post("/document-templates/{tid}/reject")
async def reject_template(tid: uuid.UUID, payload: Reason, request: Request,
                          current_user: CurrentUser = Depends(require_permission("templates", "approve")),
                          db: AsyncSession = Depends(get_db)):
    t = await _template(db, tid)
    if t.status != "PENDING_APPROVAL":
        raise conflict("INVALID_STATUS_TRANSITION", f"Template is {t.status}", "គំរូមិនកំពុងរង់ចាំការអនុម័ត")
    if not payload.reason:
        raise unprocessable("ERR_VALIDATION_FAILED", "A reason is required to reject", "តម្រូវឱ្យមានមូលហេតុ")
    t.status, t.decision_reason = "REJECTED", payload.reason
    await _audit(db, request, current_user, "REJECT", "DocumentTemplate", t.id, {"status": "PENDING_APPROVAL"},
                 {"status": "REJECTED"}, payload.reason)
    await db.commit()
    return ok(_tpl(t, await _names(db)))


# ============================================================================ loans
async def _loan(db, loan_id: uuid.UUID, user: CurrentUser) -> Loan:
    l = (await db.execute(select(Loan).where(Loan.id == loan_id).options(selectinload(Loan.documents),
                                                                         selectinload(Loan.status_history)))).scalar_one_or_none()
    if not l:
        raise not_found("Loan")
    ensure_in_scope(user, l.branch_id, "Loan")
    return l


def _gdoc(d: GeneratedDocument, names: dict) -> dict:
    return {"id": str(d.id), "doc_type": d.doc_type, "language": d.language, "version_no": d.version_no,
            "template_version": d.template_version, "terms_version": d.terms_version, "sha256": d.sha256, "status": d.status,
            "executed": d.executed, "signing_method": d.signing_method,
            "signed_on": d.signed_on.isoformat() if d.signed_on else None, "signatories": d.signatories,
            "executed_sha256": d.executed_sha256, "executed_file_name": d.executed_file_name,
            "executed_by": names.get(d.executed_by), "executed_at": d.executed_at.isoformat() if d.executed_at else None,
            "generated_by": names.get(d.created_by), "created_at": d.created_at.isoformat()}


async def _loan_summary(db, rows: list[Loan]) -> list[dict]:
    bids = {l.borrower_id for l in rows}
    borrowers = {b.id: b for b in (await db.execute(select(Borrower).where(Borrower.id.in_(bids)))).scalars().all()} if bids else {}
    branches = {b.id: b for b in (await db.execute(select(Branch))).scalars().all()}
    vids = {l.product_version_id for l in rows}
    versions = {v.id: v for v in (await db.execute(select(LoanProductVersion).where(LoanProductVersion.id.in_(vids)))).scalars().all()} if vids else {}
    pids = {v.product_id for v in versions.values()}
    products = {p.id: p for p in (await db.execute(select(LoanProduct).where(LoanProduct.id.in_(pids)))).scalars().all()} if pids else {}
    out = []
    for l in rows:
        b, br = borrowers.get(l.borrower_id), branches.get(l.branch_id)
        p = products.get(versions[l.product_version_id].product_id) if l.product_version_id in versions else None
        out.append({"id": str(l.id), "account_no": l.account_no, "status": l.status, "status_reason": l.status_reason,
                    "borrower_id": str(l.borrower_id), "borrower_code": b.customer_code if b else None,
                    "borrower_name_en": b.name_en if b else None, "borrower_name_km": b.name_km if b else None,
                    "branch_code": br.code if br else None, "product_code": p.code if p else None,
                    "product_name_en": p.name_en if p else None, "product_name_km": p.name_km if p else None,
                    "principal": str(l.principal), "currency": l.currency, "term": l.term, "frequency": l.frequency,
                    "rate": str(l.rate), "rate_unit": l.rate_unit, "interest_method": l.interest_method,
                    "regular_installment": l.schedule.get("regular_installment"), "maturity_date": l.schedule.get("maturity_date"),
                    "application_id": str(l.application_id), "created_at": l.created_at.isoformat()})
    return out


@router.get("/loans")
async def list_loans(q: Optional[str] = None, status: Optional[str] = None, borrower_id: Optional[uuid.UUID] = None,
                     page: int = 1, page_size: int = 25,
                     current_user: CurrentUser = Depends(require_permission("loans", "view")), db: AsyncSession = Depends(get_db)):
    stmt = select(Loan)
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Loan.branch_id == scope)
    if status:
        stmt = stmt.where(Loan.status.in_(status.split(",")))
    if borrower_id:
        stmt = stmt.where(Loan.borrower_id == borrower_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.join(Borrower, Borrower.id == Loan.borrower_id).where(
            or_(Loan.account_no.ilike(like), Borrower.customer_code.ilike(like), Borrower.name_en.ilike(like), Borrower.name_km.ilike(like)))
    rows, total, page, page_size = await paginate(db, stmt.order_by(Loan.created_at.desc()), page, page_size)
    return ok(await _loan_summary(db, list(rows)), page=page, page_size=page_size, total=total)


@router.get("/loans/{loan_id}")
async def get_loan(loan_id: uuid.UUID, current_user: CurrentUser = Depends(require_permission("loans", "view")),
                   db: AsyncSession = Depends(get_db)):
    l = await _loan(db, loan_id, current_user)
    return ok(await _loan_detail(db, l, current_user))


async def _loan_detail(db, l: Loan, user: CurrentUser) -> dict:
    names = await _names(db)
    out = (await _loan_summary(db, [l]))[0]
    app = (await db.execute(select(LoanApplication).where(LoanApplication.id == l.application_id))).scalar_one()
    conds = (await db.execute(select(ApplicationCondition).where(ApplicationCondition.application_id == l.application_id))).scalars().all()
    coll = (await db.execute(select(CollateralLink, CollateralAsset).join(CollateralAsset, CollateralAsset.id == CollateralLink.asset_id)
                             .where(CollateralLink.loan_id == l.id))).all()
    guar = (await db.execute(select(GuaranteeLink, Guarantor).join(Guarantor, Guarantor.id == GuaranteeLink.guarantor_id)
                             .where(GuaranteeLink.loan_id == l.id))).all()
    executed = _executed_agreement(l)
    can = user.has_permission
    actions = []
    if l.status in ("PENDING_ACCEPTANCE", "ACCEPTED", "PENDING_DISBURSEMENT") and can("loans", "update"):
        # The loan agreement is locked after acceptance (AGREEMENT_LOCKED); other documents can still be produced.
        actions += ["generate", "execute"]
        if l.status == "PENDING_ACCEPTANCE" and executed:
            actions.append("accept_terms")
    if l.status in ("ACCEPTED", "PENDING_DISBURSEMENT") and can("disbursements", "create"):
        actions.append("request_disbursement")
    if l.status in ("PENDING_ACCEPTANCE", "ACCEPTED", "PENDING_DISBURSEMENT") and can("loans", "cancel"):
        actions.append("cancel")
    out.update({
        "application_reference": app.reference, "day_count": l.day_count, "amortisation": l.amortisation,
        "disbursement_date": l.disbursement_date.isoformat(), "first_due_date": l.first_due_date.isoformat() if l.first_due_date else None,
        "terms_version": l.terms_version, "terms_snapshot": l.terms_snapshot, "schedule": l.schedule,
        "accepted_at": l.accepted_at.isoformat() if l.accepted_at else None, "accepted_by": names.get(l.accepted_by),
        "documents": [_gdoc(d, names) for d in l.documents],
        "status_history": [{"from_status": h.from_status, "to_status": h.to_status, "reason": h.reason,
                            "by": names.get(h.created_by), "at": h.created_at.isoformat()} for h in l.status_history],
        "conditions": [{"id": str(c.id), "text": c.text, "stage": c.stage, "status": c.status, "note": c.note} for c in conds],
        "collateral": [{"link_id": str(k.id), "asset_id": str(a.id), "code": a.code, "collateral_type": a.collateral_type,
                        "identifier": a.identifier, "asset_status": a.status, "pledged_value": str(k.pledged_value),
                        "currency": k.currency, "status": k.status} for k, a in coll],
        "guarantors": [{"link_id": str(k.id), "name_en": g.name_en, "relationship": k.relationship_, "status": k.status,
                        "amount": str(k.amount) if k.amount is not None else None} for k, g in guar],
        "executed_agreement_id": str(executed.id) if executed else None,
        "actions": actions,
    })
    return out


def _executed_agreement(l: Loan) -> Optional[GeneratedDocument]:
    return next((d for d in l.documents if d.doc_type == "LOAN_AGREEMENT" and d.executed and d.terms_version == l.terms_version), None)


class GenerateIn(BaseModel):
    doc_type: Literal["LOAN_AGREEMENT", "REPAYMENT_SCHEDULE", "DISBURSEMENT_AUTHORISATION", "BORROWER_ACKNOWLEDGEMENT",
                      "COLLATERAL_RECEIPT", "GUARANTOR_AGREEMENT"]
    language: Literal["EN", "KM", "BILINGUAL"] = "BILINGUAL"


@router.post("/loans/{loan_id}/documents", status_code=201)
async def generate_document(loan_id: uuid.UUID, payload: GenerateIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("loans", "update")),
                            db: AsyncSession = Depends(get_db)):
    """FR-AGR-001/003/004/007: generate from the approved template; unsigned earlier versions are superseded."""
    l = await _loan(db, loan_id, current_user)
    if l.status in ("CANCELLED", "CLOSED_PAID", "CLOSED_EARLY_SETTLEMENT", "WRITTEN_OFF"):
        raise conflict("INVALID_STATUS_TRANSITION", f"Loan is {l.status}", "កម្ចីត្រូវបានបិទ")
    if payload.doc_type == "LOAN_AGREEMENT" and l.status != "PENDING_ACCEPTANCE":
        raise conflict("AGREEMENT_LOCKED", "The agreement was already accepted; changes need a modification agreement",
                       "កិច្ចសន្យាត្រូវបានទទួលយករួចហើយ")
    t = (await db.execute(select(DocumentTemplate).where(DocumentTemplate.doc_type == payload.doc_type,
                                                         DocumentTemplate.language == payload.language,
                                                         DocumentTemplate.status == "APPROVED"))).scalar_one_or_none()
    if not t:
        raise conflict("TEMPLATE_NOT_APPROVED", f"No approved {payload.language} template for {payload.doc_type}",
                       "មិនមានគំរូដែលបានអនុម័ត")
    data = await agr.build_snapshot(db, l)
    same = [d for d in l.documents if d.doc_type == payload.doc_type and d.language == payload.language]
    version_no = max((d.version_no for d in same), default=0) + 1
    pdf = agr.render_pdf(payload.doc_type, payload.language, t, data, version_no)
    digest = agr.sha256(pdf)
    key = f"loans/{l.id}/{payload.doc_type.lower()}-{payload.language.lower()}-v{version_no}-{digest[:12]}.pdf"
    backend = await store_object(key, pdf, "application/pdf")
    for d in same:
        if not d.executed and d.status == "GENERATED":
            d.status = "SUPERSEDED"
    doc = GeneratedDocument(loan_id=l.id, doc_type=payload.doc_type, language=payload.language, version_no=version_no,
                            template_id=t.id, template_version=t.version_no, terms_version=l.terms_version, data_snapshot=data,
                            sha256=digest, object_key=key, storage_backend=backend, status="GENERATED", created_by=current_user.id)
    l.documents.append(doc)
    await db.flush()
    await _audit(db, request, current_user, "GENERATE_DOCUMENT", "Loan", l.id, None,
                 {"doc_type": doc.doc_type, "language": doc.language, "version_no": version_no, "sha256": digest,
                  "template_version": t.version_no})
    await db.commit()
    return ok(_gdoc(doc, await _names(db)))


@router.get("/loans/{loan_id}/documents/{doc_id}/file")
async def download_document(loan_id: uuid.UUID, doc_id: uuid.UUID, request: Request, executed: bool = False,
                            current_user: CurrentUser = Depends(require_permission("loans", "view")),
                            db: AsyncSession = Depends(get_db)):
    l = await _loan(db, loan_id, current_user)
    d = next((x for x in l.documents if x.id == doc_id), None)
    if not d or (executed and not d.executed_object_key):
        raise not_found("Document")
    key, backend = (d.executed_object_key, d.executed_storage_backend) if executed else (d.object_key, d.storage_backend)
    data = await load_object(key, backend)
    if data is None:
        raise not_found("File")
    await _audit(db, request, current_user, "DOWNLOAD_DOCUMENT", "Loan", l.id, None,
                 {"doc_type": d.doc_type, "version_no": d.version_no, "executed": executed})
    name = d.executed_file_name if executed and d.executed_file_name else f"{l.account_no}-{d.doc_type.lower()}-v{d.version_no}.pdf"
    ctype = "application/pdf" if name.lower().endswith(".pdf") else ("image/png" if name.lower().endswith(".png") else "image/jpeg")
    await db.commit()
    return Response(content=data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/loans/{loan_id}/documents/{doc_id}/execute")
async def execute_document(loan_id: uuid.UUID, doc_id: uuid.UUID, request: Request,
                           method: Literal["WET", "ELECTRONIC"] = Form(...), signed_on: date = Form(...),
                           signatories: str = Form(..., description='JSON list, e.g. [{"name":"Sok Srey Leak","role":"BORROWER"}]'),
                           file: Optional[UploadFile] = File(None),
                           current_user: CurrentUser = Depends(require_permission("loans", "update")),
                           db: AsyncSession = Depends(get_db)):
    """FR-AGR-004/005: record signing; the executed copy is locked with its hash and never replaced (AT-AGR-01)."""
    from app.api.v1.documents import _read_upload

    l = await _loan(db, loan_id, current_user)
    d = next((x for x in l.documents if x.id == doc_id), None)
    if not d:
        raise not_found("Document")
    if d.executed:
        raise conflict("DOCUMENT_ALREADY_EXECUTED", "This document is already executed; the signed copy cannot be replaced",
                       "ឯកសារនេះបានចុះហត្ថលេខារួចហើយ; មិនអាចជំនួសបានទេ", {"sha256": d.executed_sha256})
    if d.status != "GENERATED":
        raise conflict("DOCUMENT_SUPERSEDED", "Only the latest generated version can be executed", "អាចចុះហត្ថលេខាតែកំណែចុងក្រោយ")
    if d.terms_version != l.terms_version:
        raise conflict("DOCUMENT_OUTDATED", "The approved terms changed after this document was generated; regenerate it",
                       "លក្ខខណ្ឌបានផ្លាស់ប្តូរ; សូមបង្កើតឯកសារឡើងវិញ")
    if signed_on > date.today():
        raise unprocessable("ERR_VALIDATION_FAILED", "Signing date cannot be in the future", "ថ្ងៃចុះហត្ថលេខាមិនអាចនៅអនាគត")
    try:
        people = json.loads(signatories)
        assert isinstance(people, list) and people and all(isinstance(p, dict) and p.get("name") for p in people)
    except Exception:
        raise unprocessable("ERR_VALIDATION_FAILED", "List at least one signatory with a name", "សូមបញ្ចូលអ្នកចុះហត្ថលេខា")
    if method == "WET":
        if file is None:
            raise unprocessable("ERR_VALIDATION_FAILED", "Upload the signed copy for a wet signature", "សូមផ្ទុកច្បាប់ចម្លងដែលបានចុះហត្ថលេខា")
        data, ctype = await _read_upload(file)
        digest = agr.sha256(data)
        key = f"loans/{l.id}/executed-{d.doc_type.lower()}-v{d.version_no}-{digest[:12]}"
        d.executed_storage_backend = await store_object(key, data, ctype)
        d.executed_object_key, d.executed_sha256, d.executed_file_name = key, digest, file.filename or "signed.pdf"
    else:
        # Electronic acknowledgement: the generated PDF itself is the executed version (validity subject to V-06).
        d.executed_object_key, d.executed_storage_backend, d.executed_sha256 = d.object_key, d.storage_backend, d.sha256
    d.executed, d.status, d.signing_method, d.signed_on, d.signatories = True, "EXECUTED", method, signed_on, people
    d.executed_by, d.executed_at = current_user.id, _now()
    await _audit(db, request, current_user, "EXECUTE_DOCUMENT", "Loan", l.id, None,
                 {"doc_type": d.doc_type, "version_no": d.version_no, "method": method, "sha256": d.executed_sha256,
                  "signatories": [p.get("name") for p in people]})
    await db.commit()
    return ok(await _loan_detail(db, l, current_user))


@router.post("/loans/{loan_id}/accept-terms")
async def accept_terms(loan_id: uuid.UUID, request: Request,
                       current_user: CurrentUser = Depends(require_permission("loans", "update")),
                       db: AsyncSession = Depends(get_db)):
    """FR-AGR-006: Pending Acceptance -> Accepted only with an executed agreement for the current terms."""
    l = await _loan(db, loan_id, current_user)
    assert_transition(LOAN_TRANSITIONS, l.status, "ACCEPTED", "Loan")
    if not _executed_agreement(l):
        raise conflict("AGREEMENT_NOT_EXECUTED", "Record the executed loan agreement before accepting terms",
                       "សូមកត់ត្រាកិច្ចសន្យាដែលបានចុះហត្ថលេខាមុនទទួលយកលក្ខខណ្ឌ")
    prev = l.status
    l.status, l.accepted_at, l.accepted_by = "ACCEPTED", _now(), current_user.id
    l.status_history.append(LoanStatusHistory(from_status=prev, to_status="ACCEPTED", reason="Executed agreement recorded",
                                              created_by=current_user.id))
    await _audit(db, request, current_user, "ACCEPT_TERMS", "Loan", l.id, {"status": prev}, {"status": "ACCEPTED"})
    await db.commit()
    return ok(await _loan_detail(db, l, current_user))


class CancelIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


@router.post("/loans/{loan_id}/cancel")
async def cancel(loan_id: uuid.UUID, payload: CancelIn, request: Request,
                 current_user: CurrentUser = Depends(require_permission("loans", "cancel")),
                 db: AsyncSession = Depends(get_db)):
    """AGR A1: borrower declines terms -> loan cancelled; security released."""
    from app.api.v1.applications import cancel_loan

    l = await _loan(db, loan_id, current_user)
    await cancel_loan(db, request, current_user, l, payload.reason)
    await db.flush()
    await db.refresh(l, attribute_names=["status_history"])
    await db.commit()
    return ok(await _loan_detail(db, l, current_user))
