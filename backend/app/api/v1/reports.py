"""RPT (§18, PG-24): report catalogue, run with parameters, export (CSV / Excel / PDF) with logging, loan statement.

Every result carries its definition, parameters, as-of time and the "management report" label (FR-RPT-005).
Branch scope applies to every report. Reports with personal data need reports:export and borrowers:export to export.
"""
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.hardening import export_limit
from app.core.deps import CurrentUser, branch_scope, ensure_in_scope, get_client_ip, require_permission
from app.core.exceptions import AppException, forbidden, not_found, unprocessable
from app.models.borrowers import Borrower
from app.models.origination import Loan
from app.schemas.common import ok
from app.services import reports as rp
from app.services.common import get_system_settings, record_audit_log
from app.services.export_service import render_document_pdf, render_excel_workbook

router = APIRouter(tags=["Reports"])
LABEL = "Management report — generated from the loan ledger and general ledger; not a statutory or regulatory return."


def _allowed(d: rp.ReportDef, user: CurrentUser) -> bool:
    return user.role_code in d.roles or user.role_code in rp.OVERSIGHT


def _params(d: rp.ReportDef, user: CurrentUser, as_of, date_from, date_to, currency, branch_id, product_id, officer_id, loan_id,
            status, account_code, compare_date, thresholds) -> rp.P:
    today = date.today()
    scope = branch_scope(user)
    if scope is not None and branch_id and branch_id != scope:
        raise not_found("Branch")
    th = [int(x) for x in thresholds.split(",") if x.strip().isdigit()] if thresholds else [1, 7, 30, 60, 90]
    p = rp.P(as_of=min(as_of or today, today), date_from=date_from or today.replace(day=1), date_to=min(date_to or today, today),
             currency=(currency or "USD").upper(), branch_id=scope or branch_id, product_id=product_id, officer_id=officer_id, loan_id=loan_id,
             status=status, account_code=account_code, compare_date=compare_date, thresholds=th or [30])
    if p.date_from > p.date_to:
        raise unprocessable("VALIDATION_FAILED", "The start date is after the end date", "ថ្ងៃចាប់ផ្តើមក្រោយថ្ងៃបញ្ចប់")
    if (p.date_to - p.date_from).days > 1830:
        raise unprocessable("VALIDATION_FAILED", "The period is limited to five years", "រយៈពេលត្រូវមិនលើសពី ៥ ឆ្នាំ")
    return p


def _meta(d: rp.ReportDef) -> dict:
    return {"code": d.code, "title": d.title, "title_km": d.title_km, "group": d.group, "description": d.description, "params": list(d.params),
            "roles": list(d.roles), "personal_data": d.personal}


@router.get("/reports")
async def catalogue(current_user: CurrentUser = Depends(require_permission("reports", "view"))):
    return ok([{**_meta(d), "can_export": current_user.has_permission("reports", "export") and
                (not d.personal or current_user.has_permission("borrowers", "export"))}
               for d in rp.REGISTRY.values() if _allowed(d, current_user)])


async def _run(db, code: str, user: CurrentUser, **kw) -> tuple[rp.ReportDef, rp.P, dict]:
    d = rp.REGISTRY.get(code.upper())
    if not d or not _allowed(d, user):
        raise not_found("Report")
    p = _params(d, user, **kw)
    if p.loan_id:
        loan = (await db.execute(select(Loan).where(Loan.id == p.loan_id))).scalar_one_or_none()
        if not loan:
            raise not_found("Loan")
        ensure_in_scope(user, loan.branch_id, "Loan")
    res = await d.fn(db, p)
    res = {**res, "report": _meta(d), "label": LABEL, "generated_at": datetime.now(timezone.utc).isoformat(),
           "parameters": {k: (v.isoformat() if isinstance(v, date) else str(v) if isinstance(v, uuid.UUID) else v)
                          for k, v in p.__dict__.items() if v is not None and (k in d.params or k == "currency")}}
    return d, p, res


def _q(as_of: Optional[date] = None, date_from: Optional[date] = None, date_to: Optional[date] = None, currency: Optional[str] = None,
       branch_id: Optional[uuid.UUID] = None, product_id: Optional[uuid.UUID] = None, officer_id: Optional[uuid.UUID] = None,
       loan_id: Optional[uuid.UUID] = None, status: Optional[str] = None, account_code: Optional[str] = None,
       compare_date: Optional[date] = None, thresholds: Optional[str] = None) -> dict:
    return dict(as_of=as_of, date_from=date_from, date_to=date_to, currency=currency, branch_id=branch_id, product_id=product_id,
                officer_id=officer_id, loan_id=loan_id, status=status, account_code=account_code, compare_date=compare_date, thresholds=thresholds)


@router.get("/reports/{code}")
async def run_report(code: str, q: dict = Depends(_q), current_user: CurrentUser = Depends(require_permission("reports", "view")),
                     db: AsyncSession = Depends(get_db)):
    _, _, res = await _run(db, code, current_user, **q)
    return ok(res)


def _cell(v, kind: str):
    if v is None:
        return ""
    if kind in ("money", "pct") and v != "":
        try:
            return float(Decimal(str(v)))
        except Exception:
            return v
    return v


@router.get("/reports/{code}/export", dependencies=[Depends(export_limit)])
async def export_report(code: str, request: Request, format: str = "xlsx", q: dict = Depends(_q),
                        current_user: CurrentUser = Depends(require_permission("reports", "export")), db: AsyncSession = Depends(get_db)):
    d, p, res = await _run(db, code, current_user, **q)
    if d.personal and not current_user.has_permission("borrowers", "export"):  # BR-SEC: personal data export needs explicit right
        raise AppException(403, "EXPORT_NOT_PERMITTED", "This report contains personal data; your role cannot export it",
                           "របាយការណ៍នេះមានទិន្នន័យផ្ទាល់ខ្លួន តួនាទីរបស់អ្នកមិនអាចនាំចេញ")
    cols = res["columns"]
    headers = [c["label"] for c in cols]
    rows = [[_cell(r.get(c["key"]), c["type"]) for c in cols] for r in res["rows"]]
    if res.get("totals"):
        rows.append([_cell(res["totals"].get(c["key"], "Total" if i == 0 else ""), c["type"]) for i, c in enumerate(cols)])
    fmt = format.lower()
    name = f"{d.code}-{date.today().isoformat()}"
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([f"{d.code} {d.title}", LABEL])
        w.writerow([f"{k}={v}" for k, v in res["parameters"].items()])
        w.writerow(headers)
        w.writerows(rows)
        data, media, ext = ("﻿" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8", "csv"
    elif fmt == "pdf":
        s = await get_system_settings(db)
        data = render_document_pdf(title=f"{d.code} {d.title}", subtitle=LABEL, org_name=s.org_name_en, org_info=s.address,
                                   meta_lines=[(k.replace("_", " ").title(), str(v)) for k, v in res["parameters"].items()] +
                                   [("Generated", res["generated_at"][:19].replace("T", " ") + " UTC")],
                                   headers=headers, rows=[[f"{x:,.2f}" if isinstance(x, float) else str(x) for x in r] for r in rows],
                                   totals=[], footer_note=" ".join(res.get("notes") or []) or d.description)
        media, ext = "application/pdf", "pdf"
    else:
        money = [i for i, c in enumerate(cols) if c["type"] == "money"]
        data = render_excel_workbook(sheet_title=d.code, headers=headers, rows=rows,
                                     currency_cols=money if p.currency == "USD" else [], khr_cols=money if p.currency == "KHR" else [])
        media, ext = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="EXPORT_REPORT", entity_type="Report", entity_id=d.code, old_values=None,
                           new_values={"format": ext, "rows": len(res["rows"]), "parameters": res["parameters"], "personal_data": d.personal})
    await db.commit()
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}.{ext}"'})


@router.get("/loans/{loan_id}/statement")
async def loan_statement(loan_id: uuid.UUID, request: Request, date_from: Optional[date] = None, date_to: Optional[date] = None,
                         format: str = "json", current_user: CurrentUser = Depends(require_permission("loans", "view")),
                         db: AsyncSession = Depends(get_db)):
    """FR-LOAN-011: borrower statement for a period (JSON or PDF)."""
    loan = (await db.execute(select(Loan).where(Loan.id == loan_id))).scalar_one_or_none()
    if not loan:
        raise not_found("Loan")
    ensure_in_scope(current_user, loan.branch_id, "Loan")
    a = date_from or loan.disbursement_date
    b = min(date_to or date.today(), date.today())
    st = await rp.statement(db, loan, a, b)
    if format != "pdf":
        return ok({"loan_id": str(loan.id), "account_no": loan.account_no, "currency": loan.currency, "date_from": a.isoformat(),
                   "date_to": b.isoformat(), **st})
    bw = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one()
    s = await get_system_settings(db)
    rows = [[date.fromisoformat(r["date"]).strftime("%d/%m/%Y"), r["type"], str(r["reference"]), f"{Decimal(r['amount']):,.2f}",
             f"{Decimal(r['principal_balance']):,.2f}", f"{Decimal(r['total_balance']):,.2f}"] for r in st["rows"]]
    data = render_document_pdf(title="Loan statement", subtitle=f"{loan.account_no} · {a:%d/%m/%Y} – {b:%d/%m/%Y}", org_name=s.org_name_en,
                               org_info=f"{s.address} · {s.phone}",
                               meta_lines=[("Borrower", f"{bw.name_en} ({bw.customer_code})"), ("Loan", loan.account_no), ("Currency", loan.currency),
                                           ("Opening balance owed", f"{Decimal(st['opening_total']):,.2f}")],
                               headers=["Date", "Transaction", "Reference", "Amount", "Principal balance", "Total owed"], rows=rows,
                               totals=[("Closing balance owed", f"{Decimal(st['closing_total']):,.2f} {loan.currency}")],
                               footer_note="Please report any difference to your branch within 30 days.")
    await record_audit_log(db, user_id=current_user.id, role_code=current_user.role_code, client_ip=get_client_ip(request),
                           endpoint=str(request.url.path), action="PRINT_STATEMENT", entity_type="Loan", entity_id=str(loan.id), old_values=None,
                           new_values={"from": a.isoformat(), "to": b.isoformat()})
    await db.commit()
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="statement-{loan.account_no}.pdf"'})
