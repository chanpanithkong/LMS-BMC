"""Phase 6 go-live support (§21.7, AC-07/08/17/18): ledger totals for backup manifests, audit chain check,
backup discovery and the go-live readiness checks shown on the Go-live page."""
import json
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.integrity import TRIGGER_NAMES, installed_triggers

ZERO = Decimal("0")

# Tables whose row counts go into the backup manifest and must match after a restore.
MANIFEST_TABLES = ["users", "borrowers", "loan_applications", "loans", "loan_installments", "loan_transactions", "loan_balances",
                   "disbursements", "repayments", "repayment_allocations", "journal_entries", "journal_lines", "audit_logs",
                   "migration_batches"]


def _s(v) -> str:
    return str(Decimal(v or 0).quantize(Decimal("0.01")))


async def ledger_totals(db: AsyncSession) -> dict[str, Any]:
    """Row counts and money totals that a restored copy must reproduce exactly (AC-18)."""
    counts = {}
    for t in MANIFEST_TABLES:
        try:
            counts[t] = int((await db.execute(text(f"SELECT COUNT(*) FROM {t}"))).scalar() or 0)
        except Exception:
            await db.rollback()
            counts[t] = None
    from app.models.accounting import JournalEntry, JournalLine
    from app.models.ledger import LoanTransaction, Repayment
    comp = {f"{c}|{cur}": _s(a) for c, cur, a in (await db.execute(
        select(LoanTransaction.component, LoanTransaction.currency, func.sum(LoanTransaction.amount))
        .group_by(LoanTransaction.component, LoanTransaction.currency))).all()}
    jl = (await db.execute(select(func.sum(JournalLine.debit), func.sum(JournalLine.credit))
                           .join(JournalEntry, JournalEntry.id == JournalLine.journal_id)
                           .where(JournalEntry.status.in_(("POSTED", "REVERSED"))))).one()
    rep = {cur: _s(a) for cur, a in (await db.execute(select(Repayment.currency, func.sum(Repayment.amount))
                                                       .where(Repayment.status == "COMPLETED").group_by(Repayment.currency))).all()}
    from app.models.auth import AuditLog
    last = (await db.execute(select(AuditLog.seq, AuditLog.entry_hash).order_by(AuditLog.seq.desc()).limit(1))).first()
    return {"row_counts": counts, "loan_ledger_by_component": dict(sorted(comp.items())),
            "journal_debits": _s(jl[0]), "journal_credits": _s(jl[1]), "repayments_completed": rep,
            "audit_last_seq": last[0] if last else 0, "audit_last_hash": last[1] if last else ""}


async def audit_chain(db: AsyncSession) -> dict[str, Any]:
    """FR-AUD-003: recompute the hash chain (same rule as GET /audit-logs/verify)."""
    from app.models.auth import AuditLog
    from app.services.common import audit_hash
    rows = (await db.execute(select(AuditLog).order_by(AuditLog.seq.asc()))).scalars().all()
    prev = ""
    expected = rows[0].seq if rows else 1
    for r in rows:
        if r.seq != expected or r.prev_hash != prev or audit_hash(r) != r.entry_hash:
            return {"valid": False, "checked": len(rows), "broken_at_seq": r.seq}
        prev = r.entry_hash
        expected += 1
    return {"valid": True, "checked": len(rows), "last_hash": prev}


def backup_dir() -> Path:
    return Path(get_settings().BACKUP_DIR).resolve()


def list_backups(limit: int = 20) -> list[dict[str, Any]]:
    """Backups written by scripts/backup.py: one folder per backup with manifest.json."""
    root = backup_dir()
    if not root.exists():
        return []
    out = []
    for m in sorted(root.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        try:
            data = json.loads(m.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({"name": m.parent.name, "created_at": data.get("created_at"), "engine": data.get("engine"),
                    "size_bytes": sum(f.stat().st_size for f in m.parent.iterdir() if f.is_file()),
                    "restore_verified_at": (data.get("restore_check") or {}).get("verified_at"),
                    "restore_ok": (data.get("restore_check") or {}).get("ok"),
                    "restore_seconds": (data.get("restore_check") or {}).get("seconds")})
    return out


def _check(code: str, title: str, status: str, detail: str, ac: str = "", items: Optional[list] = None) -> dict[str, Any]:
    return {"code": code, "title": title, "status": status, "detail": detail, "ac": ac, "items": items or []}


async def readiness(db: AsyncSession) -> dict[str, Any]:
    """Go-live checklist items the system can verify itself. Manual items (UAT sign-off, training, pilot) are in
    docs/go-live/GO_LIVE_CHECKLIST.md."""
    from app.core.security import verify_password
    from app.models.auth import Role, User
    from app.models.ledger import EodRun
    from app.models.migration import MigrationBatch
    from app.models.org import HolidayCalendar
    from app.services import servicing as svc
    from app.services.common import get_system_settings
    from app.services.seed import SEED_USERS

    s = get_settings()
    prod = s.is_production
    soft = "FAIL" if prod else "WARN"  # configuration items only block in production
    checks: list[dict[str, Any]] = []

    probs = s.production_problems()
    checks.append(_check("CONFIG", "Production configuration", "PASS" if not probs else soft,
                         "All production settings are safe" if not probs else f"{len(probs)} setting(s) not ready for production",
                         "AC-17", probs))

    users = (await db.execute(select(User, Role.code).join(Role, Role.id == User.role_id).where(User.is_active.is_(True)))).all()
    priv = [(u, rc) for u, rc in users if rc in s.MFA_REQUIRED_ROLES]
    no_mfa = [f"{u.username} ({rc})" for u, rc in priv if not u.mfa_enabled]
    if not s.mfa_enforced:
        st, det = soft, "MFA is not enforced (set ENVIRONMENT=production or MFA_ENFORCED=true)"
    else:
        st, det = ("PASS" if not no_mfa else "WARN"), (f"Enforced; {len(priv) - len(no_mfa)} of {len(priv)} privileged users enrolled"
                                                       + ("; the others must enrol at next sign-in" if no_mfa else ""))
    checks.append(_check("MFA", "Two-step sign-in for privileged roles", st, det, "AC-17", no_mfa))

    demo = {u: p for u, p, *_ in SEED_USERS}
    weak = [u.username for u, _ in users if u.username in demo and verify_password(demo[u.username], u.password_hash)]
    checks.append(_check("DEMO_PASSWORDS", "Demo passwords removed", "PASS" if not weak else soft,
                         "No active account uses a published demo password" if not weak
                         else f"{len(weak)} active account(s) still use the demo password", "AC-17", weak))
    sa = [u.username for u, rc in users if rc == "SUPER_ADMIN"]
    checks.append(_check("BOOTSTRAP", "Installation account disabled", "PASS" if not sa else "WARN",
                         "No active Super Administrator" if not sa else "Disable the installation account after go-live", "AC-10", sa))

    conn = await db.connection()
    names = await conn.run_sync(installed_triggers)
    dialect = conn.dialect.name
    expected = list(TRIGGER_NAMES)
    if dialect == "postgresql":
        expected = ["loan_txn_append_only"] + [n for n in expected if not n.startswith("loan_txn_")]
    missing = [n for n in expected if n not in names]
    checks.append(_check("TRIGGERS", "Posted records protected in the database", "PASS" if not missing else "FAIL",
                         f"{len(expected) - len(missing)} of {len(expected)} integrity triggers installed", "AC-08", missing))

    rec = await svc.reconcile(db)
    diffs = [f"{i['account_code']} {i['currency']}: {i['difference']}" for i in rec["control_accounts"] if Decimal(i["difference"])]
    diffs += [f"{d['loan']} {d['component']}: cache {d['cache']} / ledger {d['ledger']}" for d in rec["cache_differences"][:20]]
    diffs += [f"Missing mapping {m}" for m in rec["missing_mappings"]]
    checks.append(_check("RECONCILIATION", "Loan ledger = general ledger = balance cache", "PASS" if rec["balanced"] else "FAIL",
                         f"{rec['loans']} loans checked" + ("; zero differences" if rec["balanced"] else f"; {len(diffs)} difference(s)"),
                         "AC-07", diffs))

    chain = await audit_chain(db)
    checks.append(_check("AUDIT_CHAIN", "Audit log hash chain intact", "PASS" if chain["valid"] else "FAIL",
                         f"{chain['checked']} entries verified" if chain["valid"] else f"Chain broken at entry {chain['broken_at_seq']}",
                         "AC-11"))

    last_eod = (await db.execute(select(func.max(EodRun.business_date)).where(EodRun.status == "COMPLETED"))).scalar_one()
    today = date.today()
    eod_ok = last_eod is not None and last_eod >= today - timedelta(days=1)
    checks.append(_check("EOD", "End of day up to date", "PASS" if eod_ok else "WARN",
                         f"Last completed business date {last_eod.isoformat()}" if last_eod else "End of day has never run", "AC-07"))

    cals = (await db.execute(select(HolidayCalendar))).scalars().all()
    unconfirmed = [c.code for c in cals if today.year not in (c.confirmed_years or [])]
    checks.append(_check("CALENDAR", "Holiday calendar confirmed for this year", "PASS" if cals and not unconfirmed else "WARN",
                         "All calendars confirmed" if cals and not unconfirmed else "Confirm the holiday list on the Organisation page",
                         "AC-03", unconfirmed))

    cfg = ((await get_system_settings(db)).extra or {}).get("notifications") or {}
    prov = [k for k in ("sms_provider", "email_provider") if not cfg.get(k) or str(cfg.get(k)).startswith("TEST_")]
    checks.append(_check("PROVIDERS", "SMS and e-mail providers configured", "PASS" if not prov else "WARN",
                         "Live providers configured" if not prov else "Messages stay BLOCKED until a live provider is set", "FR-NTF-003",
                         prov))

    backups = list_backups(1)
    if not backups:
        checks.append(_check("BACKUP", "Recent backup with a verified restore", soft, "No backup found in BACKUP_DIR "
                             f"({backup_dir()}); run scripts/backup.py", "AC-18"))
    else:
        b = backups[0]
        age_h = None
        try:
            age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(b["created_at"])).total_seconds() / 3600
        except Exception:
            pass
        fresh = age_h is not None and age_h <= 26
        ok = fresh and b.get("restore_ok") is True
        checks.append(_check("BACKUP", "Recent backup with a verified restore", "PASS" if ok else "WARN",
                             f"Latest {b['name']}" + (f", {age_h:.0f} h old" if age_h is not None else "")
                             + ("; restore verified" if b.get("restore_ok") else "; restore not verified (run scripts/restore_verify.py)"),
                             "AC-18"))

    batches = (await db.execute(select(MigrationBatch).where(MigrationBatch.status.in_(("POSTED", "SIGNED_OFF"))))).scalars().all()
    unsigned = [b.number for b in batches if b.status != "SIGNED_OFF"]
    from app.services.migration import suspense_balance
    susp = await suspense_balance(db)
    nonzero = [f"{cur}: {amt}" for cur, amt in susp.items() if Decimal(amt)]
    if not batches:
        st, det = "WARN", "No migration batch posted yet"
    else:
        st = "PASS" if not unsigned and not nonzero else "FAIL"
        det = f"{len(batches)} batch(es); " + ("all signed off" if not unsigned else f"{len(unsigned)} awaiting finance sign-off") \
              + ("; suspense nets to zero" if not nonzero else "; migration suspense is not zero")
    checks.append(_check("MIGRATION", "Migration reconciled and signed off", st, det, "AC-19", unsigned + nonzero))

    summary = {k: sum(1 for c in checks if c["status"] == k) for k in ("PASS", "WARN", "FAIL")}
    return {"environment": s.ENVIRONMENT, "generated_at": datetime.now(timezone.utc).isoformat(), "summary": summary,
            "ready": summary["FAIL"] == 0 and (summary["WARN"] == 0 or not prod), "checks": checks}


def write_manifest(folder: Path, data: dict) -> None:
    (folder / "manifest.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")


def env_engine() -> str:
    return "postgresql" if os.environ.get("DATABASE_URL", get_settings().DATABASE_URL).startswith("postgres") else "sqlite"
