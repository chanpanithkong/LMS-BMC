"""AC-07 / Workload W1 data: python scripts/simulate_portfolio.py --loans 40000 --days 90 [--report out.md]

Creates a synthetic portfolio (clearly labelled batch, legacy numbers SYN...) in the database named by DATABASE_URL,
simulates the given number of days ending today, and writes a reconciliation report. Run it on staging only.
"""
import argparse
import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(a) -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal
    from app.services import simulation as sim
    if get_settings().is_production:
        print("Refusing to create synthetic loans in production.")
        return 2
    start = date.today() - timedelta(days=a.days)
    async with AsyncSessionLocal() as db:
        user = await sim.system_user(db)
        print(f"Generating {a.loans} loans (cut-over {start}) ...", flush=True)
        gen = await sim.generate(db, a.loans, start, user.id, seed=a.seed, tag=a.tag)
        print(f"Posted {gen['loans']} loans in {gen['batch']} ({gen['REVIEW']} review, {gen['ERROR']} error)", flush=True)
        stats = await sim.simulate(db, gen["loan_ids"], start, a.days, user.id, seed=a.seed + 1,
                                   progress=lambda k, d: print(f"  day {k}/{a.days} ({d})", flush=True) if k % 10 == 0 else None)
    rec = stats["reconciliation"]
    per_ms = stats["seconds"] * 1000 / max(stats["loans"] * a.days, 1)
    lines = ["# AC-07 reconciliation report (synthetic portfolio)", "",
             f"- Batch: {gen['batch']} — {gen['loans']} loans, cut-over {start}", f"- Simulated days: {a.days}",
             f"- Repayments: {stats['repayments']} ({stats['amount_received']} USD); installments billed: {stats['installments_billed']};"
             f" loans closed: {stats['loans_closed']}; penalties posted: {stats['penalty_posted']}",
             f"- Run time: {stats['seconds']} s; servicing time per loan per day: "
             f"{per_ms:.1f} ms -> end of day for 40,000 loans about {per_ms * 40000 / 60000:.1f} min (NFR-PERF-005 target <= 30 min)", f"- **Result: {'ZERO DIFFERENCES' if rec['balanced'] else 'DIFFERENCES FOUND'}**",
             f"  ({rec['loans_checked']} loans checked against the GL control accounts and the balance caches)", "",
             "| Account | Roles | Currency | Sub-ledger | General ledger | Difference |", "|---|---|---|---|---|---|"]
    for i in rec["control_accounts"]:
        lines.append(f"| {i['account_code']} | {', '.join(i['roles'])} | {i['currency']} | {i['subledger']} | {i['general_ledger']} | {i['difference']} |")
    if rec["cache_differences"]:
        lines += ["", "Cache differences (first 50):", "```", json.dumps(rec["cache_differences"], indent=1), "```"]
    lines += ["", "Signed (Accountant): ____________________  Date: __________", ""]
    out = Path(a.report)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"Report: {out.resolve()}")
    return 0 if rec["balanced"] else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--loans", type=int, default=1000)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--tag", default=None)
    ap.add_argument("--report", default="ac07_reconciliation_report.md")
    raise SystemExit(asyncio.run(main(ap.parse_args())))
