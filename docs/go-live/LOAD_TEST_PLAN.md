# Load and performance test plan — Workload W1 (NFR-PERF-001…008, AC-16)

## Environment (SRS §7.1 W1)

Application 2 × (4 vCPU, 8 GB), worker 2 × (4 vCPU, 8 GB), PostgreSQL 8 vCPU / 32 GB SSD, production-like nginx.
Set on staging only: `LOGIN_RATE_PER_MIN=100000`, `PAYMENT_RATE_PER_MIN=100000` (otherwise the security rate limits
answer 429 to the load generator).

## Data

```
cd backend
alembic upgrade head                                   # includes pg_trgm search indexes (NFR-PERF-002)
python scripts/simulate_portfolio.py --loans 40000 --days 90 --report ac07_reconciliation_report.md
```

This creates 40,000 synthetic loans (labelled `SYN…`, batch note "Synthetic portfolio") through the real migration
code, then simulates 90 days of servicing and repayments. The report is also the **AC-07** evidence (must show zero
differences) and gives the servicing time per loan per day, from which the end-of-day time for 40,000 loans is
estimated (**NFR-PERF-005**, ≤ 30 min). Confirm with a real end-of-day run on staging.

For W1's 60,000 borrowers and 5 years of history, run the generator in several batches with different `--seed`/`--tag`.

## Tests

| NFR | Target | Tool |
|---|---|---|
| PERF-001 common reads/writes | p95 ≤ 400 ms, errors < 0.5 % | `k6 run loadtest/w1.js` (scenario staff) |
| PERF-002 search | p95 ≤ 500 ms first 25 results | k6 `search_ms` |
| PERF-003 schedule preview | ≤ 300 ms (≤ 60 inst.), ≤ 1 s long schedules | k6 `schedule_preview_ms`; `loadtest/bench.py` |
| PERF-004 repayment | p95 ≤ 800 ms; 30/s sustained | k6 scenario repayments (`LOAN_IDS` from the synthetic batch) |
| PERF-005 end of day | 40,000 loans ≤ 30 min | simulate_portfolio estimate + staging EOD run |
| PERF-006 dashboard | ≤ 3 s | browser timing; bench `dashboard` |
| PERF-007 reports | branch/month ≤ 10 s | time RPT-01, RPT-12, RPT-17 exports on staging |
| PERF-008 concurrency | 150 users within PERF-001 | k6 `constant-vus: 150` for 30 min |

```
k6 run -e BASE_URL=https://staging.example/api/v1 -e USERNAME=... -e PASSWORD=... -e LOAN_IDS=<ids> loadtest/w1.js
python loadtest/bench.py --base https://staging.example/api/v1 --user loanoff --password ... --n 500 --c 20
```

Results go in `LOAD_TEST_REPORT.md` with the k6 summary attached.
