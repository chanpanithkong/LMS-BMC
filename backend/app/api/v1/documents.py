"""FIL module: documents and files — LMS-SRS-001 §6.21 (FR-FIL-001..006, AT-FIL-01)."""
from datetime import date, datetime, timezone
import hashlib
import time
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import crypto
from app.core.database import get_db
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, conflict, forbidden, not_found, unprocessable
from app.models.auth import Branch, User
from app.models.borrowers import Borrower
from app.models.documents import CLASSIFICATIONS, Document, DocumentAccessLog, DocumentCategory, DocumentVersion
from app.schemas.common import ok
from app.services.common import paginate, record_audit_log
from app.services.storage_service import load_object, store_object

router = APIRouter(tags=["Documents"])

MAX_BYTES = 10 * 1024 * 1024  # FIL validation rule: max 10 MB (configurable)
LINK_TTL_SECONDS = 300  # FR-FIL-003: signed URLs ≤ 5 minutes
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def sniff(data: bytes) -> Optional[str]:
    """FR-FIL-004: decide the type from the bytes, not the file name."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


def scan_for_malware(data: bytes) -> bool:
    """Hook for a real scanner (ClamAV in production). Rejects the EICAR test signature."""
    return EICAR in data


async def _entity_branch(db: AsyncSession, entity_type: str, entity_id: uuid.UUID, user: CurrentUser) -> uuid.UUID:
    if entity_type == "BORROWER":
        b = (await db.execute(select(Borrower).where(Borrower.id == entity_id))).scalar_one_or_none()
        if not b:
            raise not_found("Borrower")
        ensure_in_scope(user, b.branch_id, "Borrower")
        return b.branch_id
    from app.models.collateral import CollateralAsset, Guarantor
    from app.models.origination import Loan, LoanApplication
    models = {"APPLICATION": (LoanApplication, "Application"), "LOAN": (Loan, "Loan"),
              "COLLATERAL": (CollateralAsset, "Collateral"), "GUARANTOR": (Guarantor, "Guarantor")}
    if entity_type in models:
        model, label = models[entity_type]
        obj = (await db.execute(select(model).where(model.id == entity_id))).scalar_one_or_none()
        if not obj:
            raise not_found(label)
        ensure_in_scope(user, obj.branch_id, label)
        return obj.branch_id
    raise unprocessable("ERR_VALIDATION_FAILED", f"Unsupported entity type {entity_type}")


def _can_open(user: CurrentUser, cat: DocumentCategory) -> bool:
    """Restricted categories (identity documents) follow the full-identification permission (BR-SEC-004)."""
    if cat.classification == "RESTRICTED":
        return user.has_permission("borrowers", "update")
    return True


def _doc(d: Document, names: dict, entity_label: Optional[str] = None) -> dict:
    return {
        "id": str(d.id), "entity_type": d.entity_type, "entity_id": str(d.entity_id), "entity_label": entity_label,
        "branch_id": str(d.branch_id), "title": d.title, "category_code": d.category.code,
        "category_name_en": d.category.name_en, "category_name_km": d.category.name_km,
        "classification": d.category.classification, "current_version": d.current_version,
        "legal_hold": d.legal_hold, "disposed_at": d.disposed_at.isoformat() if d.disposed_at else None, "retention_until": d.retention_until.isoformat() if d.retention_until else None,
        "created_by": names.get(d.created_by), "created_at": d.created_at.isoformat(),
        "versions": [{"version_no": v.version_no, "file_name": v.file_name, "content_type": v.content_type,
                      "size_bytes": v.size_bytes, "sha256": v.sha256, "note": v.note,
                      "uploaded_by": names.get(v.created_by), "created_at": v.created_at.isoformat()} for v in d.versions],
    }


async def _names(db: AsyncSession) -> dict:
    return {u.id: u.username for u in (await db.execute(select(User))).scalars().all()}


async def _load(db: AsyncSession, doc_id: uuid.UUID, user: CurrentUser) -> Document:
    d = (await db.execute(select(Document).options(selectinload(Document.category), selectinload(Document.versions))
                          .where(Document.id == doc_id))).scalar_one_or_none()
    if not d:
        raise not_found("Document")
    ensure_in_scope(user, d.branch_id, "Document")
    return d


async def _read_upload(file: UploadFile) -> tuple[bytes, str]:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise unprocessable("FILE_TOO_LARGE", "File is larger than 10 MB", "ឯកសារធំជាង 10 MB")
    if not data:
        raise unprocessable("ERR_VALIDATION_FAILED", "File is empty", "ឯកសារទទេ")
    ctype = sniff(data)
    if ctype is None:
        raise unprocessable("UNSUPPORTED_FILE_TYPE", "Only PDF, JPG and PNG files are accepted",
                            "ទទួលយកតែឯកសារ PDF, JPG និង PNG ប៉ុណ្ណោះ")
    if scan_for_malware(data):
        raise unprocessable("FILE_INFECTED", "The file failed the malware scan and was rejected",
                            "ឯកសារមិនបានឆ្លងកាត់ការស្កេនមេរោគ ហើយត្រូវបានបដិសេធ")
    return data, ctype


async def _log(db, doc: Document, version_no: int, user_id, action: str, ip: Optional[str]):
    db.add(DocumentAccessLog(document_id=doc.id, version_no=version_no, user_id=user_id, action=action, client_ip=ip))


# ----------------------------------------------------------------------------- categories (FR-FIL-001)
class CategoryIn(BaseModel):
    code: str = Field(..., min_length=2, max_length=30, pattern=r"^[A-Z0-9_]+$")
    name_en: str = Field(..., min_length=2, max_length=120)
    name_km: Optional[str] = None
    classification: str = "CONFIDENTIAL"
    retention_years: int = Field(10, ge=1, le=50)


class CategoryPatch(BaseModel):
    name_en: Optional[str] = None
    name_km: Optional[str] = None
    classification: Optional[str] = None
    retention_years: Optional[int] = Field(None, ge=1, le=50)
    is_active: Optional[bool] = None


def _cat(c: DocumentCategory) -> dict:
    return {"id": str(c.id), "code": c.code, "name_en": c.name_en, "name_km": c.name_km,
            "classification": c.classification, "retention_years": c.retention_years, "is_active": c.is_active}


@router.get("/document-categories")
async def list_categories(current_user: CurrentUser = Depends(require_permission("documents", "view")),
                          db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(DocumentCategory).order_by(DocumentCategory.code))).scalars().all()
    return ok([_cat(c) for c in rows])


@router.post("/document-categories", status_code=201)
async def create_category(payload: CategoryIn, request: Request,
                          current_user: CurrentUser = Depends(require_permission("settings", "update")),
                          db: AsyncSession = Depends(get_db)):
    if payload.classification not in CLASSIFICATIONS:
        raise unprocessable("ERR_VALIDATION_FAILED", f"Classification must be one of {', '.join(CLASSIFICATIONS)}")
    if (await db.execute(select(DocumentCategory).where(DocumentCategory.code == payload.code))).scalar_one_or_none():
        raise conflict("ERR_DUPLICATE", "Category code already exists", "លេខកូដប្រភេទមានរួចហើយ")
    c = DocumentCategory(**payload.model_dump(), created_by=current_user.id)
    db.add(c)
    await db.flush()
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="CREATE", entity_type="DocumentCategory",
                           entity_id=str(c.id), new_values=payload.model_dump())
    await db.commit()
    return ok(_cat(c))


@router.patch("/document-categories/{cat_id}")
async def update_category(cat_id: uuid.UUID, payload: CategoryPatch, request: Request,
                          current_user: CurrentUser = Depends(require_permission("settings", "update")),
                          db: AsyncSession = Depends(get_db)):
    c = (await db.execute(select(DocumentCategory).where(DocumentCategory.id == cat_id))).scalar_one_or_none()
    if not c:
        raise not_found("Document category")
    if payload.classification and payload.classification not in CLASSIFICATIONS:
        raise unprocessable("ERR_VALIDATION_FAILED", f"Classification must be one of {', '.join(CLASSIFICATIONS)}")
    old = _cat(c)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="UPDATE", entity_type="DocumentCategory",
                           entity_id=str(c.id), old_values=old, new_values=payload.model_dump(exclude_unset=True))
    await db.commit()
    return ok(_cat(c))


# ----------------------------------------------------------------------------- documents
@router.get("/documents")
async def list_documents(
    entity_type: Optional[str] = None,
    entity_id: Optional[uuid.UUID] = None,
    category: Optional[str] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = Query(25, le=100),
    current_user: CurrentUser = Depends(require_permission("documents", "view")),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Document).options(selectinload(Document.category), selectinload(Document.versions)) \
        .join(DocumentCategory, Document.category_id == DocumentCategory.id).order_by(Document.created_at.desc())
    scope = branch_scope(current_user)
    if scope is not None:
        stmt = stmt.where(Document.branch_id == scope)
    if entity_type:
        stmt = stmt.where(Document.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(Document.entity_id == entity_id)
    if category:
        stmt = stmt.where(DocumentCategory.code == category)
    if q:
        stmt = stmt.where(Document.title.ilike(f"%{q.strip()}%"))
    rows, total, page, page_size = await paginate(db, stmt, page, page_size)
    names = await _names(db)
    ids = [r.entity_id for r in rows if r.entity_type == "BORROWER"]
    labels = {}
    if ids:
        labels = {b.id: f"{b.customer_code} · {b.name_en}" for b in
                  (await db.execute(select(Borrower).where(Borrower.id.in_(ids)))).scalars().all()}
    return ok([_doc(r, names, labels.get(r.entity_id)) for r in rows], page=page, page_size=page_size, total=total)


@router.post("/documents", status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    entity_type: str = Form("BORROWER"),
    entity_id: uuid.UUID = Form(...),
    category_code: str = Form(...),
    title: Optional[str] = Form(None),
    current_user: CurrentUser = Depends(require_permission("documents", "create")),
    db: AsyncSession = Depends(get_db),
):
    branch_id = await _entity_branch(db, entity_type, entity_id, current_user)
    cat = (await db.execute(select(DocumentCategory).where(DocumentCategory.code == category_code,
                                                           DocumentCategory.is_active.is_(True)))).scalar_one_or_none()
    if not cat:
        raise unprocessable("ERR_VALIDATION_FAILED", "Unknown document category", "ប្រភេទឯកសារមិនស្គាល់",
                            [{"field": "category_code", "message": "Unknown"}])
    if not _can_open(current_user, cat):
        raise forbidden("You are not permitted to upload documents in this category")
    data, ctype = await _read_upload(file)
    doc = Document(id=uuid.uuid4(), entity_type=entity_type, entity_id=entity_id, branch_id=branch_id, category_id=cat.id,
                   title=(title or file.filename or cat.name_en)[:200], current_version=1, created_by=current_user.id)
    try:
        doc.retention_until = date.today().replace(year=date.today().year + cat.retention_years)
    except ValueError:  # 29 Feb
        doc.retention_until = date.today().replace(year=date.today().year + cat.retention_years, day=28)
    key = f"documents/{doc.id}/v1-{uuid.uuid4().hex}"
    backend = await store_object(key, data, ctype)
    doc.versions = [DocumentVersion(version_no=1, file_name=(file.filename or "file")[:255], content_type=ctype,
                                    size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), object_key=key,
                                    storage_backend=backend, created_by=current_user.id)]
    db.add(doc)
    await db.flush()
    await _log(db, doc, 1, current_user.id, "UPLOAD", get_client_ip(request))
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="UPLOAD", entity_type="Document", entity_id=str(doc.id),
                           new_values={"category": cat.code, "entity_type": entity_type, "entity_id": str(entity_id),
                                       "file_name": file.filename, "size_bytes": len(data)})
    await db.commit()
    return ok(_doc(await _load(db, doc.id, current_user), await _names(db)))


@router.post("/documents/{doc_id}/versions", status_code=201)
async def upload_version(
    doc_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    note: Optional[str] = Form(None),
    current_user: CurrentUser = Depends(require_permission("documents", "update")),
    db: AsyncSession = Depends(get_db),
):
    """FR-FIL-002 alternative flow A1: a new version; earlier versions are kept."""
    doc = await _load(db, doc_id, current_user)
    if not _can_open(current_user, doc.category):
        raise not_found("Document")
    if doc.disposed_at:
        raise AppException(410, "DOCUMENT_DISPOSED", f"The files were disposed of on {doc.disposed_at.isoformat()} (retention)",
                           "ឯកសារត្រូវបានបំផ្លាញតាមរយៈពេលរក្សាទុក")
    data, ctype = await _read_upload(file)
    n = doc.current_version + 1
    key = f"documents/{doc.id}/v{n}-{uuid.uuid4().hex}"
    backend = await store_object(key, data, ctype)
    doc.versions.append(DocumentVersion(version_no=n, file_name=(file.filename or "file")[:255], content_type=ctype,
                                        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), object_key=key,
                                        storage_backend=backend, note=note, created_by=current_user.id))
    doc.current_version = n
    await _log(db, doc, n, current_user.id, "UPLOAD", get_client_ip(request))
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="NEW_VERSION", entity_type="Document",
                           entity_id=str(doc.id), new_values={"version_no": n, "file_name": file.filename}, reason=note)
    await db.commit()
    return ok(_doc(await _load(db, doc.id, current_user), await _names(db)))


@router.post("/documents/{doc_id}/link")
async def signed_link(
    doc_id: uuid.UUID,
    request: Request,
    version_no: Optional[int] = None,
    current_user: CurrentUser = Depends(require_permission("documents", "view")),
    db: AsyncSession = Depends(get_db),
):
    """FR-FIL-003: a link signed for this document and version, valid for 5 minutes."""
    doc = await _load(db, doc_id, current_user)
    if not _can_open(current_user, doc.category):
        raise not_found("Document")
    if doc.disposed_at:
        raise AppException(410, "DOCUMENT_DISPOSED", f"The files were disposed of on {doc.disposed_at.isoformat()} (retention)",
                           "ឯកសារត្រូវបានបំផ្លាញតាមរយៈពេលរក្សាទុក")
    v = version_no or doc.current_version
    if not any(x.version_no == v for x in doc.versions):
        raise not_found("Document version")
    exp = int(time.time()) + LINK_TTL_SECONDS
    payload = f"{doc.id}.{v}.{exp}.{current_user.id}"
    token = f"{payload}.{crypto.sign(payload)}"
    await _log(db, doc, v, current_user.id, "LINK", get_client_ip(request))
    if doc.category.classification != "INTERNAL":
        await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code,
                               client_ip=get_client_ip(request), endpoint=str(request.url.path), action="VIEW_SENSITIVE",
                               entity_type="Document", entity_id=str(doc.id), new_values={"version_no": v})
    await db.commit()
    return ok({"url": f"/api/v1/documents/files/{token}", "expires_at": datetime.fromtimestamp(exp, timezone.utc).isoformat()})


@router.get("/documents/files/{token}")
async def download_signed(token: str, request: Request, db: AsyncSession = Depends(get_db)):
    """AT-FIL-01: no token, a forged token or an expired one is refused. No other public route serves files."""
    denied = AppException(403, "LINK_INVALID", "This link is invalid or has expired", "តំណនេះមិនត្រឹមត្រូវ ឬផុតកំណត់")
    parts = token.split(".")
    if len(parts) != 5:
        raise denied
    doc_s, ver_s, exp_s, user_s, sig = parts
    payload = ".".join(parts[:4])
    if not crypto.hmac.compare_digest(crypto.sign(payload), sig):
        raise denied
    try:
        doc_id, ver, exp, user_id = uuid.UUID(doc_s), int(ver_s), int(exp_s), uuid.UUID(user_s)
    except ValueError:
        raise denied
    if exp < int(time.time()):
        raise denied
    doc = (await db.execute(select(Document).options(selectinload(Document.versions)).where(Document.id == doc_id))).scalar_one_or_none()
    v = next((x for x in doc.versions if x.version_no == ver), None) if doc else None
    if not v or doc.disposed_at:
        raise denied
    data = await load_object(v.object_key, v.storage_backend)
    if data is None:
        raise not_found("File")
    await _log(db, doc, ver, user_id, "DOWNLOAD", get_client_ip(request))
    await db.commit()
    safe_name = v.file_name.replace('"', "")
    return Response(data, media_type=v.content_type,
                    headers={"Content-Disposition": f'inline; filename="{safe_name}"', "Cache-Control": "no-store",
                             "X-Content-Type-Options": "nosniff"})


@router.get("/documents/{doc_id}")
async def get_document(doc_id: uuid.UUID,
                       current_user: CurrentUser = Depends(require_permission("documents", "view")),
                       db: AsyncSession = Depends(get_db)):
    doc = await _load(db, doc_id, current_user)
    return ok(_doc(doc, await _names(db)))


@router.get("/documents/{doc_id}/access-log")
async def access_log(doc_id: uuid.UUID,
                     current_user: CurrentUser = Depends(require_permission("documents", "view")),
                     db: AsyncSession = Depends(get_db)):
    """FR-FIL-005."""
    doc = await _load(db, doc_id, current_user)
    names = await _names(db)
    rows = (await db.execute(select(DocumentAccessLog).where(DocumentAccessLog.document_id == doc.id)
                             .order_by(DocumentAccessLog.created_at.desc()).limit(200))).scalars().all()
    return ok([{"version_no": r.version_no, "user": names.get(r.user_id), "action": r.action, "client_ip": r.client_ip,
                "at": r.created_at.isoformat()} for r in rows])


class HoldIn(BaseModel):
    legal_hold: bool
    reason: str = Field(..., min_length=3, max_length=500)


@router.post("/documents/{doc_id}/legal-hold")
async def set_legal_hold(doc_id: uuid.UUID, payload: HoldIn, request: Request,
                         current_user: CurrentUser = Depends(require_permission("borrowers", "approve")),
                         db: AsyncSession = Depends(get_db)):
    """FR-FIL-006: a legal hold stops retention disposal."""
    doc = await _load(db, doc_id, current_user)
    old = doc.legal_hold
    doc.legal_hold = payload.legal_hold
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="LEGAL_HOLD", entity_type="Document",
                           entity_id=str(doc.id), old_values={"legal_hold": old},
                           new_values={"legal_hold": payload.legal_hold}, reason=payload.reason)
    await db.commit()
    return ok(_doc(await _load(db, doc.id, current_user), await _names(db)))


# ============================================================================ FR-FIL-006 retention disposal (phase 7)
@router.get("/retention/documents")
async def retention_due(current_user: CurrentUser = Depends(require_permission("documents", "delete")),
                        db: AsyncSession = Depends(get_db)):
    """Documents past their retention date, not on legal hold and not yet disposed of."""
    from app.services.retention import due_documents
    rows = await due_documents(db, branch_id=branch_scope(current_user))
    return ok([{"id": str(d.id), "title": d.title, "entity_type": d.entity_type, "entity_id": str(d.entity_id),
                "category": d.category.name_en if d.category else None, "category_km": d.category.name_km if d.category else None,
                "retention_until": d.retention_until.isoformat(), "versions": len(d.versions), "blocked": blocked}
               for d, blocked in rows])


class DisposeIn(BaseModel):
    document_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=500)
    reason: str = Field(..., min_length=5, max_length=500)


@router.post("/retention/dispose")
async def retention_dispose(payload: DisposeIn, request: Request,
                            current_user: CurrentUser = Depends(require_permission("documents", "delete")),
                            db: AsyncSession = Depends(get_db)):
    """Destroys the stored files of each due document; the record, its hashes and this audit entry remain."""
    from app.services.retention import dispose, due_documents
    due = {d.id: (d, blocked) for d, blocked in await due_documents(db, branch_id=branch_scope(current_user))}
    done, skipped = [], []
    for did in payload.document_ids:
        if did not in due:
            skipped.append({"id": str(did), "reason": "NOT_DUE"})  # not found, held, not yet due or already disposed
            continue
        doc, blocked = due[did]
        if blocked:
            skipped.append({"id": str(did), "reason": blocked})
            continue
        res = await dispose(db, doc, current_user.id, payload.reason)
        if not res["disposed"]:
            skipped.append({"id": str(did), "reason": "STORAGE_ERROR"})
            continue
        await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                               endpoint=str(request.url.path), action="DISPOSE", entity_type="Document", entity_id=str(doc.id),
                               old_values={"retention_until": doc.retention_until.isoformat(), "versions": res["versions"]},
                               new_values={"disposed_at": doc.disposed_at.isoformat(),
                                           "sha256": [v.sha256 for v in doc.versions]}, reason=payload.reason)
        done.append(str(doc.id))
    await db.commit()
    return ok({"disposed": done, "skipped": skipped})
