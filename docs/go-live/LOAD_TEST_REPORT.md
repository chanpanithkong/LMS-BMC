# Load and performance test report (AC-16)

## 1. Local indicative run — 6 Dec 2026 (development, not the W1 environment)

Setup: one uvicorn worker, SQLite, Windows workstation; `loadtest/bench.py --n 200 --c 10` (200 requests, 10 concurrent).
These numbers only show that nothing is pathologically slow; **AC-16 needs the W1 run on staging (section 2).**

| Scenario | p50 ms | p95 ms | Target p95 | Result |
|---|---|---|---|---|
| Schedule preview, 12 monthly (NFR-PERF-003) | 135 | 222 | 300 | Pass |
| Schedule preview, 260 weekly (NFR-PERF-003 long schedule) | 382 | 518 | 1,000 | Pass |
| Borrower search, first 25 (NFR-PERF-002) | 132 | 205 | 500 | Pass |
| Loan list (NFR-PERF-001) | 129 | 233 | 400 | Pass |
| Dashboard (NFR-PERF-006) | 491 | 639 | 3,000 | Pass |

Defect found and fixed in this run: the effective-rate calculation (IRR) used exact fractions over every payment;
a 260-installment preview took **22 s (p50)**. It now uses 50-digit decimal arithmetic: **0.38 s**, same disclosed rate
(engine tests unchanged).

AC-07 small run (pytest `test_ac07_synthetic_portfolio_reconciles_after_simulated_days`): 25 synthetic loans,
75 simulated days with on-time, partial, late, missed and over-payments → loan ledger = GL = caches, **zero differences**.

## 2. Workload W1 on staging — to be completed

| NFR | Target | p95 measured | Errors | Result |
|---|---|---|---|---|
| PERF-001 reads/writes | ≤ 400 ms, < 0.5 % errors | | | |
| PERF-002 search | ≤ 500 ms | | | |
| PERF-003 preview | ≤ 300 ms / ≤ 1 s | | | |
| PERF-004 repayment 30/s | ≤ 800 ms | | | |
| PERF-005 EOD 40,000 loans | ≤ 30 min | | | |
| PERF-006 dashboard | ≤ 3 s | | | |
| PERF-007 reports | ≤ 10 s | | | |
| PERF-008 150 users | within PERF-001 | | | |
| AC-07 40,000 loans × 90 days | zero differences | | | |

Run by: ____________  Date: ________  Accepted (Development Lead): ____________
