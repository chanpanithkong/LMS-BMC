"""Backup and restore verification (NFR-AVAIL, AC-18).

backup(): database copy (SQLite online backup, or pg_dump custom format) + uploaded files (zip) + manifest.json holding
row counts, ledger totals, the audit chain head and SHA-256 checksums.
restore_verify(): restores the copy into a scratch database, then checks that the row counts and totals equal the
manifest, the loan ledger reconciles to the general ledger and the caches, the audit chain is intact and the integrity
triggers exist. The result (and the time taken, for the RTO) is written back into the manifest and a restore_report.md.
"""
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_path(url: str) -> Path:
    return Path(url.split("///", 1)[1]).resolve()


def _pg_plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://").replace("postgres+asyncpg://", "postgresql://")


async def _facts(url: str) -> dict[str, Any]:
    from app.core.integrity import installed_triggers
    from app.services import golive
    from app.services import servicing as svc
    eng = create_async_engine(url)
    try:
        async with async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)() as db:
            totals = await golive.ledger_totals(db)
            rec = await svc.reconcile(db)
            chain = await golive.audit_chain(db)
            conn = await db.connection()
            trig = await conn.run_sync(installed_triggers)
        return {"totals": totals, "reconciliation_balanced": rec["balanced"], "loans": rec["loans"], "audit_chain": chain,
                "triggers": sorted(trig)}
    finally:
        await eng.dispose()


async def backup(url: Optional[str] = None, out_dir: Optional[str] = None, upload_dir: Optional[str] = None) -> Path:
    s = get_settings()
    url = url or s.DATABASE_URL
    root = Path(out_dir or s.BACKUP_DIR).resolve()
    folder = root / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    facts = await _facts(url)  # taken first: a restore must reproduce at least these
    if url.startswith("sqlite"):
        engine_name, dump = "sqlite", folder / "lms.db"
        src = sqlite3.connect(str(_sqlite_path(url)))
        dst = sqlite3.connect(str(dump))
        with dst:
            src.backup(dst)  # consistent online copy
        src.close()
        dst.close()
    else:
        engine_name, dump = "postgresql", folder / "lms.dump"
        subprocess.run(["pg_dump", "--format=custom", "--no-owner", f"--file={dump}", _pg_plain(url)], check=True)
    files = Path(upload_dir or s.UPLOAD_DIR).resolve()
    archive = folder / "uploads.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        if files.exists():
            for p in files.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(files).as_posix())
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "engine": engine_name, "app_version": s.APP_VERSION,
                "database_file": dump.name, "database_sha256": _sha256(dump), "uploads_file": archive.name,
                "uploads_sha256": _sha256(archive), "seconds": round(time.monotonic() - started, 2), **facts}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    return folder


async def restore_verify(folder: str | Path, target_url: Optional[str] = None) -> dict[str, Any]:
    folder = Path(folder).resolve()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    dump = folder / manifest["database_file"]
    problems: list[str] = []
    if _sha256(dump) != manifest["database_sha256"]:
        problems.append("database file checksum differs from the manifest")
    started = time.monotonic()
    tmp: Optional[str] = None
    if manifest["engine"] == "sqlite":
        tmp = tempfile.mkdtemp(prefix="lms-restore-")
        restored = Path(tmp) / "restored.db"
        shutil.copyfile(dump, restored)
        url = f"sqlite+aiosqlite:///{restored.as_posix()}"
    else:
        if not target_url:
            raise SystemExit("PostgreSQL backups need --target-url pointing at an empty scratch database")
        subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", f"--dbname={_pg_plain(target_url)}", str(dump)], check=True)
        url = target_url
    try:
        facts = await _facts(url)
    finally:
        if tmp:
            await asyncio.sleep(0)
            shutil.rmtree(tmp, ignore_errors=True)
    seconds = round(time.monotonic() - started, 2)
    for k, v in manifest["totals"]["row_counts"].items():
        got = facts["totals"]["row_counts"].get(k)
        if got != v:
            problems.append(f"row count {k}: backup {v}, restored {got}")
    for k in ("loan_ledger_by_component", "journal_debits", "journal_credits", "repayments_completed", "audit_last_seq", "audit_last_hash"):
        if facts["totals"].get(k) != manifest["totals"].get(k):
            problems.append(f"{k} differs after restore")
    if not facts["reconciliation_balanced"]:
        problems.append("loan ledger does not reconcile to the general ledger after restore")
    if not facts["audit_chain"]["valid"]:
        problems.append(f"audit chain broken at entry {facts['audit_chain'].get('broken_at_seq')}")
    missing = [t for t in manifest.get("triggers", []) if t not in facts["triggers"]]
    if missing:
        problems.append(f"integrity triggers missing after restore: {', '.join(missing)}")
    result = {"verified_at": datetime.now(timezone.utc).isoformat(), "ok": not problems, "seconds": seconds,
              "problems": problems, "loans": facts["loans"], "audit_entries": facts["audit_chain"]["checked"]}
    manifest["restore_check"] = result
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str), encoding="utf-8")
    (folder / "restore_report.md").write_text(report_md(folder.name, manifest, result), encoding="utf-8")
    return result


def report_md(name: str, manifest: dict, r: dict) -> str:
    t = manifest["totals"]
    lines = [f"# Restore test report — backup {name}", "",
             f"- Backup taken: {manifest['created_at']} ({manifest['engine']}, app {manifest.get('app_version')})",
             f"- Restore verified: {r['verified_at']}",
             f"- Result: **{'PASS' if r['ok'] else 'FAIL'}**",
             f"- Restore and verification time: {r['seconds']} s (RTO target: see NFR-AVAIL; record the full-environment time too)",
             f"- Loans reconciled: {r['loans']}; audit entries verified: {r['audit_entries']}", "",
             "| Check | Backup | Restored |", "|---|---|---|"]
    for k, v in t["row_counts"].items():
        lines.append(f"| rows: {k} | {v} | {'same' if not any(p.startswith(f'row count {k}:') for p in r['problems']) else 'DIFFERENT'} |")
    lines += [f"| journal debits | {t['journal_debits']} | {'same' if 'journal_debits differs after restore' not in r['problems'] else 'DIFFERENT'} |",
              f"| journal credits | {t['journal_credits']} | {'same' if 'journal_credits differs after restore' not in r['problems'] else 'DIFFERENT'} |",
              f"| audit chain head | seq {t['audit_last_seq']} | {'same' if 'audit_last_hash differs after restore' not in r['problems'] else 'DIFFERENT'} |",
              "", "Problems:" if r["problems"] else "No problems found.", *[f"- {p}" for p in r["problems"]], "",
              "Signed (Operations): ____________________  Date: __________", ""]
    return "\n".join(lines)


def run_cli(fn: str) -> None:  # used by scripts/backup.py and scripts/restore_verify.py
    import argparse
    ap = argparse.ArgumentParser()
    if fn == "backup":
        ap.add_argument("--out", default=None, help="backup root folder (default BACKUP_DIR)")
        a = ap.parse_args()
        print(asyncio.run(backup(out_dir=a.out)))
    else:
        ap.add_argument("folder")
        ap.add_argument("--target-url", default=os.environ.get("RESTORE_TARGET_URL"))
        a = ap.parse_args()
        res = asyncio.run(restore_verify(a.folder, a.target_url))
        print(json.dumps(res, indent=2))
        raise SystemExit(0 if res["ok"] else 1)
