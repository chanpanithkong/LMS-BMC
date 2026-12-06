"""FR-FIL-006 retention disposal (phase 7). A document is due when its retention date has passed, it is not on legal
hold and it has not been disposed of. Documents of a borrower who still has an open loan are held back (blocked)."""
from datetime import date
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.documents import Document
from app.models.origination import CLOSED_LOAN_STATUSES, Loan
from app.services.storage_service import delete_object

FINISHED = set(CLOSED_LOAN_STATUSES) | {"WRITTEN_OFF"}


async def open_loan_borrowers(db: AsyncSession) -> set:
    return {b for (b, st) in (await db.execute(select(Loan.borrower_id, Loan.status))).all() if st not in FINISHED}


async def due_documents(db: AsyncSession, today: Optional[date] = None, branch_id=None) -> list[tuple[Document, Optional[str]]]:
    """[(document, blocked_reason or None)]"""
    today = today or date.today()
    stmt = (select(Document).options(selectinload(Document.category), selectinload(Document.versions))
            .where(Document.retention_until.is_not(None), Document.retention_until <= today, Document.legal_hold.is_(False),
                   Document.disposed_at.is_(None)).order_by(Document.retention_until))
    if branch_id is not None:
        stmt = stmt.where(Document.branch_id == branch_id)
    busy = await open_loan_borrowers(db)
    return [(d, "BORROWER_HAS_OPEN_LOAN" if d.entity_type == "BORROWER" and d.entity_id in busy else None)
            for d in (await db.execute(stmt)).scalars().all()]


async def dispose(db: AsyncSession, doc: Document, user_id, reason: str, today: Optional[date] = None) -> dict:
    """Destroy every stored version; keep the record (title, hashes, sizes) as evidence of what existed."""
    removed, failed = 0, []
    for v in doc.versions:
        if await delete_object(v.object_key, v.storage_backend):
            removed += 1
        else:
            failed.append(v.version_no)
    if failed:
        return {"disposed": False, "failed_versions": failed}
    doc.disposed_at, doc.disposed_by, doc.disposal_reason = today or date.today(), user_id, reason
    return {"disposed": True, "versions": removed}
