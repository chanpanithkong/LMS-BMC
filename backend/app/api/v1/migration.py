"""§20.7 data migration and §21.7 go-live readiness endpoints."""
import asyncio
import json
import uuid
from datetime import date, datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.hardening import export_limit
from app.core.deps import CurrentUser, get_client_ip, require_permission
from app.core.exceptions import conflict, forbidden, not_found, unprocessable
from app.models.auth import User
from app.models.migration import MIGRATION_TRANSITIONS, MigrationBatch
from app.schemas.common import ok
from app.services import golive
from app.services import migration as mig
from app.services.common import assert_transition, next_document_number, record_audit_log
from app.services.export_service import render_excel_workbook

router = APIRouter(tags=["Migration & go-live"])
_post_lock = asyncio.Lock()  # one batch posts at a time (double-click / concurrent posting)
MAX_BYTES = 20 * 1024 * 1024


async def _audit(db, request, user, action, entity_id, old=None, new=None, reason=None):
    await record_audit_log(db, user_id=user.id, role_code=user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action=action, entity_type="MigrationBatch", entity_id=str(entity_id),
                           old_values=old, new_values=new, reason=reason)


async def _names(db: AsyncSession) -> dict:
    return {u.id: u.full_name_en for u in (await db.execute(select(User))).scalars().all()}


def _out(b: MigrationBatch, names: dict, rows: bool = False) -> dict:
    d = {"id": str(b.id), "number": b.number, "cutover_date": b.cutover_date.isoformat(), "status": b.status, "file_name": b.file_name,
         "product_map": b.product_map, "summary": b.summary, "note": b.note,
         "created_at": b.created_at.isoformat() if b.created_at else None, "created_by_name": names.get(b.created_by),
         "posted_at": b.posted_at.isoformat() if b.posted_at else None, "posted_by_name": names.get(b.posted_by),
         "signed_off_at": b.signed_off_at.isoformat() if b.signed_off_at else None, "signed_off_by_name": names.get(b.signed_off_by)}
    if rows:
        d["rows"] = [{k: r.get(k) for k in ("row", "legacy_loan_no", "branch_code", "product_code", "currency", "status", "messages",
                                             "account_no", "loan_id")} | {"principal_outstanding": r["data"].get("principal_outstanding"),
                                                                           "borrower": r["data"].get("borrower_name_en")}
                     for r in b.rows]
    return d


async def _get(db, bid: uuid.UUID) -> MigrationBatch:
    b = (await db.execute(select(MigrationBatch).where(MigrationBatch.id == bid))).scalar_one_or_none()
    if not b:
        raise not_found("Migration batch")
    return b


@router.get("/migration/template")
async def template(current_user: CurrentUser = Depends(require_permission("migration", "view"))):
    return Response(mig.template_workbook(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="lms-migration-template.xlsx"'})


@router.get("/migration/batches")
async def list_batches(current_user: CurrentUser = Depends(require_permission("migration", "view")), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MigrationBatch).order_by(MigrationBatch.created_at.desc()))).scalars().all()
    names = await _names(db)
    return ok([_out(b, names) for b in rows])


@router.post("/migration/batches", status_code=201)
async def upload(request: Request, file: UploadFile = File(...), cutover_date: date = Form(...), product_map: str = Form("{}"),
                 current_user: CurrentUser = Depends(require_permission("migration", "create")), db: AsyncSession = Depends(get_db)):
    """Dry run: read and validate every row; nothing is posted (§20.7)."""
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise unprocessable("FILE_TOO_LARGE", "The file is larger than 20 MB", "ឯកសារធំជាង 20 MB")
    if cutover_date > date.today():
        raise unprocessable("VALIDATION_FAILED", "The cut-over date cannot be in the future", "ថ្ងៃផ្ទេរមិនអាចនៅថ្ងៃអនាគតបានទេ")
    try:
        pmap = {str(k).strip(): str(v).strip() for k, v in (json.loads(product_map or "{}") or {}).items()}
    except (ValueError, AttributeError):
        raise unprocessable("VALIDATION_FAILED", "The product mapping is not valid JSON", "ការផ្គូផ្គងផលិតផលមិនត្រឹមត្រូវ")
    loans, schedule = mig.read_file(file.filename or "upload", data)
    if not loans:
        raise unprocessable("VALIDATION_FAILED", "The file has no loan rows", "ឯកសារគ្មានជួរឥណទាន")
    missing = [c for c in mig.REQUIRED if c not in loans[0]]
    if missing:
        raise unprocessable("VALIDATION_FAILED", f"Missing columns: {', '.join(missing)}", "ខ្វះជួរឈរ", {"missing": missing})
    collateral, guarantors = mig.read_extras(file.filename or "upload", data)
    rows, summary = await mig.validate(db, loans, schedule, cutover_date, pmap, collateral, guarantors)
    b = MigrationBatch(number=await next_document_number(db, "MIGRATION", "MIG"), cutover_date=cutover_date, status="VALIDATED",
                       file_name=(file.filename or "upload")[:200], product_map=pmap, rows=rows, summary=summary, created_by=current_user.id)
    db.add(b)
    await db.flush()
    await _audit(db, request, current_user, "MIGRATION_UPLOAD", b.id, None, {"number": b.number, "file": b.file_name, **{
        k: summary[k] for k in ("rows", "OK", "REVIEW", "ERROR")}})
    await db.commit()
    return ok(_out(b, await _names(db), rows=True))


@router.get("/migration/batches/{bid}")
async def get_batch(bid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("migration", "view")),
                    db: AsyncSession = Depends(get_db)):
    return ok(_out(await _get(db, bid), await _names(db), rows=True))


class NoteIn(BaseModel):
    note: Optional[str] = Field(None, max_length=2000)


@router.post("/migration/batches/{bid}/post")
async def post(bid: uuid.UUID, request: Request, payload: NoteIn,
               current_user: CurrentUser = Depends(require_permission("migration", "process")), db: AsyncSession = Depends(get_db)):
    """Load the OK rows as opening balances, in one database transaction."""
    async with _post_lock:
        return await _post(bid, request, payload, current_user, db)


async def _post(bid, request, payload, current_user, db):
    b = await _get(db, bid)
    await db.refresh(b)
    assert_transition(MIGRATION_TRANSITIONS, b.status, "POSTED", "Migration batch")
    if not b.summary.get("OK"):
        raise conflict("NOTHING_TO_POST", "The batch has no valid rows", "បាច់នេះគ្មានជួរត្រឹមត្រូវ")
    from app.services.migration import suspense_code
    if not await suspense_code(db):
        raise conflict("MAPPING_MISSING", "Map MIGRATION_SUSPENSE to a GL account first", "សូមផ្គូផ្គង MIGRATION_SUSPENSE ជាមុន")
    # rows may have been migrated by another batch since validation
    from app.models.origination import Loan
    taken = {r for (r,) in (await db.execute(select(Loan.legacy_ref).where(Loan.legacy_ref.in_(
        [r["legacy_loan_no"] for r in b.rows if r["status"] == "OK"])))).all()}
    if taken:
        raise conflict("ALREADY_MIGRATED", f"{len(taken)} loan(s) were migrated by another batch; upload the file again",
                       "ឥណទានមួយចំនួនត្រូវបានផ្ទេររួចហើយ", {"legacy_loan_no": sorted(taken)[:50]})
    result = await mig.post_batch(db, b, current_user.id)
    b.status, b.posted_by, b.posted_at = "POSTED", current_user.id, datetime.now(timezone.utc)
    if payload.note:
        b.note = payload.note
    await _audit(db, request, current_user, "MIGRATION_POST", b.id, {"status": "VALIDATED"}, {"status": "POSTED", **result})
    await db.commit()
    return ok({**_out(b, await _names(db)), "result": result})


@router.get("/migration/batches/{bid}/reconciliation")
async def reconciliation(bid: uuid.UUID, current_user: CurrentUser = Depends(require_permission("migration", "view")),
                         db: AsyncSession = Depends(get_db)):
    return ok(await mig.reconciliation(db, await _get(db, bid)))


@router.get("/migration/batches/{bid}/reconciliation/export", dependencies=[Depends(export_limit)])
async def export_reconciliation(bid: uuid.UUID, request: Request,
                                current_user: CurrentUser = Depends(require_permission("migration", "export")),
                                db: AsyncSession = Depends(get_db)):
    b = await _get(db, bid)
    rec = await mig.reconciliation(db, b)
    rows = []
    for l in rec["by_loan"]:
        for c in l["components"]:
            rows.append([l["legacy_loan_no"], l["account_no"] or "", l["branch"], l["product"], l["currency"], c["component"],
                         c["legacy"], c["system"], c["difference"]])
    data = render_excel_workbook(sheet_title="Reconciliation", headers=["Legacy loan", "Account", "Branch", "Product", "Currency",
                                                                          "Component", "Legacy", "System", "Difference"], rows=rows)
    await _audit(db, request, current_user, "EXPORT", b.id, None, {"rows": len(rows), "report": "migration reconciliation"})
    await db.commit()
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{b.number}-reconciliation.xlsx"'})


class SignOffIn(BaseModel):
    note: str = Field(..., min_length=3, max_length=2000)


@router.post("/migration/batches/{bid}/sign-off")
async def sign_off(bid: uuid.UUID, request: Request, payload: SignOffIn,
                   current_user: CurrentUser = Depends(require_permission("migration", "approve")), db: AsyncSession = Depends(get_db)):
    """Finance sign-off (§20.7): zero differences, ledger chain balanced and migration suspense at zero; not the poster."""
    b = await _get(db, bid)
    assert_transition(MIGRATION_TRANSITIONS, b.status, "SIGNED_OFF", "Migration batch")
    if b.posted_by == current_user.id:
        raise forbidden("The user who posted the batch cannot sign it off")
    rec = await mig.reconciliation(db, b)
    if not rec["ready_for_sign_off"]:
        raise conflict("RECONCILIATION_NOT_ZERO", "Sign-off needs zero differences, a balanced ledger and a zero migration suspense",
                       "ការចុះហត្ថលេខាតម្រូវឱ្យគ្មានភាពខុសគ្នា និងគណនីព្យួរស្មើសូន្យ",
                       {"loan_differences": rec["loan_differences"], "suspense": rec["suspense"], "ledger": rec["ledger_chain_balanced"]})
    b.status, b.signed_off_by, b.signed_off_at = "SIGNED_OFF", current_user.id, datetime.now(timezone.utc)
    b.note = ((b.note + "\n") if b.note else "") + f"Sign-off: {payload.note}"
    await _audit(db, request, current_user, "MIGRATION_SIGN_OFF", b.id, {"status": "POSTED"}, {"status": "SIGNED_OFF"}, payload.note)
    await db.commit()
    return ok(_out(b, await _names(db)))


@router.post("/migration/batches/{bid}/cancel")
async def cancel(bid: uuid.UUID, request: Request, payload: SignOffIn,
                 current_user: CurrentUser = Depends(require_permission("migration", "cancel")), db: AsyncSession = Depends(get_db)):
    b = await _get(db, bid)
    assert_transition(MIGRATION_TRANSITIONS, b.status, "CANCELLED", "Migration batch")
    b.status, b.note = "CANCELLED", payload.note
    await _audit(db, request, current_user, "CANCEL", b.id, {"status": "VALIDATED"}, {"status": "CANCELLED"}, payload.note)
    await db.commit()
    return ok(_out(b, await _names(db)))


# ----------------------------------------------------------------------------- go-live readiness (§21.7)
@router.get("/go-live/readiness")
async def readiness(current_user: CurrentUser = Depends(require_permission("golive", "view")), db: AsyncSession = Depends(get_db)):
    return ok(await golive.readiness(db))


@router.get("/go-live/backups")
async def backups(current_user: CurrentUser = Depends(require_permission("golive", "view"))):
    return ok({"backup_dir": str(golive.backup_dir()), "backups": golive.list_backups()})
