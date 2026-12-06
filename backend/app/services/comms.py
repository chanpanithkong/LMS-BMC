"""NTF (§6.20): borrower messages from bilingual templates, consent and preferences, delivery with retries.

Delivery providers come from system settings extra.notifications:
  sms_provider: "" (not configured -> message BLOCKED), "TEST_OK", "TEST_FAIL" (test doubles)
  email_provider: "" (not configured -> BLOCKED), "SMTP" (uses smtp_host/smtp_port/smtp_from), "TEST_OK", "TEST_FAIL"
A failed send is retried 3 times with backoff (1, 5, 15 minutes); after the last failure the message is FAILED and an
in-app alert is raised (FR-NTF-006, AT-NTF-01). Every message has a unique event key, so an event is never sent twice.
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
import re
import smtplib
from email.message import EmailMessage
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.borrowers import Borrower
from app.models.origination import Loan
from app.models.servicing import BorrowerConsent, Communication, MessageTemplate
from app.services.common import get_system_settings

RETRY_MINUTES = [1, 5, 15]
MAX_ATTEMPTS = 1 + len(RETRY_MINUTES)

DEFAULT_TEMPLATES = [
    # code, mandatory, subject EN, body EN, subject KM, body KM
    ("DUE_REMINDER", False, "Repayment reminder {{account_no}}",
     "Dear {{name}}, your installment of {{amount}} {{currency}} for loan {{account_no}} is due on {{due_date}}.",
     "រំលឹកការបង់ប្រាក់ {{account_no}}",
     "ជូនចំពោះ {{name}} ប្រាក់សងរំលស់ {{amount}} {{currency}} នៃកម្ចី {{account_no}} ដល់កំណត់នៅថ្ងៃ {{due_date}}។"),
    ("OVERDUE_NOTICE", True, "Overdue notice {{account_no}}",
     "Dear {{name}}, loan {{account_no}} is {{dpd}} days past due. Amount overdue: {{amount}} {{currency}}. Please contact your branch.",
     "សេចក្តីជូនដំណឹងហួសកំណត់ {{account_no}}",
     "ជូនចំពោះ {{name}} កម្ចី {{account_no}} ហួសកំណត់ {{dpd}} ថ្ងៃ។ ចំនួនហួសកំណត់៖ {{amount}} {{currency}}។ សូមទាក់ទងសាខា។"),
    ("PAYMENT_RECEIVED", False, "Payment received {{receipt_no}}",
     "Dear {{name}}, we received {{amount}} {{currency}} for loan {{account_no}} on {{value_date}} (receipt {{receipt_no}}).",
     "បានទទួលការបង់ប្រាក់ {{receipt_no}}",
     "ជូនចំពោះ {{name}} យើងបានទទួល {{amount}} {{currency}} សម្រាប់កម្ចី {{account_no}} នៅថ្ងៃ {{value_date}} (បង្កាន់ដៃ {{receipt_no}})។"),
    ("LOAN_CLOSED", True, "Loan {{account_no}} closed",
     "Dear {{name}}, loan {{account_no}} is fully repaid and closed. Thank you.",
     "កម្ចី {{account_no}} ត្រូវបានបិទ",
     "ជូនចំពោះ {{name}} កម្ចី {{account_no}} ត្រូវបានសងរួចរាល់ និងបិទ។ សូមអរគុណ។"),
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def render(text: str, data: dict) -> str:
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(data.get(m.group(1), "")), text or "")


async def seed_templates(db: AsyncSession) -> None:
    have = {(t.code, t.channel, t.language) for t in (await db.execute(select(MessageTemplate))).scalars().all()}
    for code, mandatory, s_en, b_en, s_km, b_km in DEFAULT_TEMPLATES:
        for channel in ("EMAIL", "SMS"):
            for lang, subj, body in (("EN", s_en, b_en), ("KM", s_km, b_km)):
                if (code, channel, lang) not in have:
                    db.add(MessageTemplate(code=code, channel=channel, language=lang, subject=subj if channel == "EMAIL" else None,
                                           body=body, mandatory=mandatory))
    await db.flush()


async def consent_of(db: AsyncSession, borrower_id) -> Optional[BorrowerConsent]:
    return (await db.execute(select(BorrowerConsent).where(BorrowerConsent.borrower_id == borrower_id))).scalar_one_or_none()


async def queue_event(db: AsyncSession, loan: Loan, code: str, event_key: str, data: dict, mandatory: bool = False) -> list[Communication]:
    """Queue one message per channel the borrower can receive. Blocked rows record why nothing was sent."""
    b = (await db.execute(select(Borrower).where(Borrower.id == loan.borrower_id))).scalar_one_or_none()
    if not b:
        return []
    consent = await consent_of(db, b.id)
    lang = (consent.language if consent else ("KM" if (b.preferred_lang or "km").lower().startswith("km") else "EN")).upper()
    base = {"name": b.name_km if lang == "KM" and b.name_km else b.name_en, "account_no": loan.account_no, "currency": loan.currency, **data}
    out = []
    for channel, address, opted in (("SMS", b.phone, consent.sms_opt_in if consent else False),
                                    ("EMAIL", b.email, consent.email_opt_in if consent else False)):
        key = f"{event_key}:{channel}"
        if (await db.execute(select(Communication.id).where(Communication.event_key == key))).first():
            continue
        tpl = (await db.execute(select(MessageTemplate).where(MessageTemplate.code == code, MessageTemplate.channel == channel,
                                                              MessageTemplate.language == lang, MessageTemplate.is_active.is_(True))
                                .order_by(MessageTemplate.version_no.desc()))).scalars().first()
        if not tpl or not address:
            continue
        mand = mandatory or tpl.mandatory
        status, reason = "QUEUED", None
        if not opted:
            status, reason = "BLOCKED", "No consent for this channel"  # FR-NTF-005: nothing is sent without consent
        elif consent and consent.reminders_opt_out and not mand:
            status, reason = "BLOCKED", "Borrower opted out of non-mandatory messages"
        c = Communication(borrower_id=b.id, loan_id=loan.id, event_key=key, template_code=code, channel=channel, language=lang,
                          recipient=address, subject=render(tpl.subject or "", base) or None, body=render(tpl.body, base),
                          status=status, last_error=reason, next_attempt_at=_now() if status == "QUEUED" else None)
        db.add(c)
        out.append(c)
    await db.flush()
    return out


async def _send(settings_extra: dict, c: Communication) -> tuple[str, Optional[str]]:
    """Returns (outcome, error): SENT, ERROR (retry) or UNCONFIGURED."""
    cfg = settings_extra.get("notifications") or {}
    provider = (cfg.get("sms_provider") if c.channel == "SMS" else cfg.get("email_provider")) or ""
    if provider == "TEST_OK":
        return "SENT", None
    if provider == "TEST_FAIL":
        return "ERROR", "Provider returned HTTP 503"
    if c.channel == "EMAIL" and provider == "SMTP" and cfg.get("smtp_host"):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = cfg.get("smtp_from") or "no-reply@localhost", c.recipient, c.subject or ""
        msg.set_content(c.body)

        def go():
            with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port") or 25), timeout=15) as s:
                if cfg.get("smtp_starttls"):
                    s.starttls()
                if cfg.get("smtp_user"):
                    s.login(cfg["smtp_user"], cfg.get("smtp_password") or "")
                s.send_message(msg)
        try:
            await asyncio.to_thread(go)
            return "SENT", None
        except Exception as e:  # pragma: no cover - network
            return "ERROR", str(e)[:500]
    return "UNCONFIGURED", f"{c.channel} provider is not configured"


async def dispatch(db: AsyncSession, now: Optional[datetime] = None, limit: int = 200) -> dict:
    """Send due messages; retry with backoff; FAILED plus an in-app alert after the last attempt."""
    from app.api.v1.notifications import notify

    now = now or _now()
    s = await get_system_settings(db)
    rows = (await db.execute(select(Communication).where(Communication.status == "QUEUED").order_by(Communication.created_at)
                             .limit(limit))).scalars().all()
    stats = {"sent": 0, "retry": 0, "failed": 0, "blocked": 0}
    for c in rows:
        if c.next_attempt_at and _aware(c.next_attempt_at) > now:
            continue
        outcome, err = await _send(s.extra or {}, c)
        if outcome == "UNCONFIGURED":
            c.status, c.last_error = "BLOCKED", err
            stats["blocked"] += 1
            continue
        c.attempts += 1
        if outcome == "SENT":
            c.status, c.sent_at, c.last_error = "SENT", now, None
            stats["sent"] += 1
        elif c.attempts >= MAX_ATTEMPTS:
            c.status, c.last_error = "FAILED", err
            stats["failed"] += 1
            await notify(db, title=f"Message delivery failed ({c.channel})",
                         message=f"{c.template_code} to {c.recipient}: {err} after {c.attempts} attempts",
                         severity="ERROR", href="/communications", role_code="BRMGR", entity_type="Communication", entity_id=str(c.id))
        else:
            c.last_error, c.next_attempt_at = err, now + timedelta(minutes=RETRY_MINUTES[c.attempts - 1])
            stats["retry"] += 1
    await db.flush()
    return stats


async def reminders(db: AsyncSession, d: date) -> int:
    """EOD: due-date reminders N days before (extra.notifications.reminder_days_before, default 3) and overdue notices
    on days 1, 7 and 30 past due."""
    from app.models.ledger import LoanBalance, LoanInstallment
    from app.services import servicing as svc

    s = await get_system_settings(db)
    cfg = (s.extra or {}).get("notifications") or {}
    before = int(cfg.get("reminder_days_before", 3))
    notice_days = cfg.get("overdue_notice_days") or [1, 7, 30]
    n = 0
    for loan in (await db.execute(select(Loan).where(Loan.status == "ACTIVE"))).scalars().all():
        bal = (await db.execute(select(LoanBalance).where(LoanBalance.loan_id == loan.id))).scalar_one_or_none()
        if not bal:
            continue
        insts = (await db.execute(select(LoanInstallment).where(LoanInstallment.loan_id == loan.id,
                                                                LoanInstallment.schedule_version == bal.schedule_version))).scalars().all()
        for i in insts:
            if i.due_date == d + timedelta(days=before):
                amt = i.principal + i.interest - i.principal_paid - i.interest_paid
                if amt > 0:
                    n += len(await queue_event(db, loan, "DUE_REMINDER", f"due:{loan.id}:{bal.schedule_version}:{i.no}",
                                               {"amount": f"{amt:,.2f}", "due_date": i.due_date.strftime("%d/%m/%Y")}))
        dpd = svc.dpd(insts, d)
        if dpd in notice_days:
            n += len(await queue_event(db, loan, "OVERDUE_NOTICE", f"overdue:{loan.id}:{d.isoformat()}",
                                       {"dpd": dpd, "amount": f"{svc.amount_overdue(insts, d + timedelta(days=1)):,.2f}"}, mandatory=True))
    return n


async def send_reset_email(db: AsyncSession, user, token: str) -> str:
    """Production password reset: the link goes only to the user's email (the token is never stored or returned)."""
    from types import SimpleNamespace
    import logging
    from app.core.config import get_settings
    s = await get_system_settings(db)
    url = f"{get_settings().PUBLIC_APP_URL.rstrip('/')}/reset-password?token={token}"
    msg = SimpleNamespace(channel="EMAIL", recipient=user.email, subject="Password reset / កំណត់ពាក្យសម្ងាត់ឡើងវិញ",
                          body=f"A password reset was requested for {user.username}. Open this link within 30 minutes: {url}\n"
                               "If you did not ask for it, ignore this message and tell your administrator.")
    outcome, err = await _send(s.extra or {}, msg)  # type: ignore[arg-type]
    if outcome != "SENT":
        logging.getLogger("app.security").warning("Password reset email for user %s not sent: %s", user.username, err)
    return outcome
