"""Quick local benchmark of the NFR-PERF endpoints against a running API (indicative only; the W1 test is k6 on staging).

python loadtest/bench.py --base http://127.0.0.1:8010/api/v1 --user loanoff --password <test password> [--n 200 --c 10]
Prints p50 / p95 per scenario and checks them against the NFR-PERF targets.
"""
import argparse
import asyncio
import statistics
import time
import uuid
from datetime import date

import httpx

TARGETS = {"schedule preview 12 monthly": 300, "schedule preview 260 weekly": 1000, "borrower search": 500, "loan list": 400,
           "dashboard": 3000}


def body(term: int, freq: str) -> dict:
    return {"principal": "1200", "currency": "USD", "term": term, "annual_rate": "18", "interest_method": "REDUCING",
            "amortisation": "EQUAL_INSTALLMENT", "day_count": "30/360", "frequency": freq,
            "disbursement_date": date.today().isoformat()}


async def run(a) -> int:
    async with httpx.AsyncClient(base_url=a.base, timeout=60) as c:
        r = await c.post("/auth/login", json={"username": a.user, "password": a.password})
        r.raise_for_status()
        h = {"Authorization": f"Bearer {r.json()['data']['access_token']}"}
        scenarios = {
            "schedule preview 12 monthly": lambda: c.post("/calculations/schedule-preview", json=body(12, "MONTHLY"), headers=h),
            "schedule preview 260 weekly": lambda: c.post("/calculations/schedule-preview", json=body(260, "WEEKLY"), headers=h),
            "borrower search": lambda: c.get("/borrowers", params={"q": "So", "page": 1, "page_size": 25}, headers=h),
            "loan list": lambda: c.get("/loans", params={"page": 1, "page_size": 25}, headers=h),
            "dashboard": lambda: c.get("/dashboard/summary", headers=h),
        }
        failed = 0
        print(f"{'scenario':32} {'n':>5} {'p50 ms':>8} {'p95 ms':>8} {'target':>7}  result")
        for name, call in scenarios.items():
            times, errors = [], 0
            sem = asyncio.Semaphore(a.c)

            async def one():
                nonlocal errors
                async with sem:
                    t = time.perf_counter()
                    resp = await call()
                    times.append((time.perf_counter() - t) * 1000)
                    if resp.status_code >= 400:
                        errors += 1
            await asyncio.gather(*[one() for _ in range(a.n)])
            times.sort()
            p95 = times[int(len(times) * 0.95) - 1]
            ok = p95 <= TARGETS[name] and errors == 0
            failed += not ok
            print(f"{name:32} {len(times):5} {statistics.median(times):8.0f} {p95:8.0f} {TARGETS[name]:7}  {'PASS' if ok else 'FAIL'}"
                  + (f" ({errors} errors)" if errors else ""))
        return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000/api/v1")
    ap.add_argument("--user", default="loanoff")
    ap.add_argument("--password", required=True)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--c", type=int, default=10)
    raise SystemExit(asyncio.run(run(ap.parse_args())))
