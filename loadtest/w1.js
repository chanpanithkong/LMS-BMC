// Workload W1 load test (SRS §7.1, NFR-PERF-001..004, 008) — k6 run loadtest/w1.js
// Env: BASE_URL (default http://localhost:8000/api/v1), USERNAME/PASSWORD (a staging cashier/officer test account),
//      LOAN_IDS (comma-separated active loan ids from the synthetic portfolio, for the repayment scenario).
// Run against staging sized as in W1 with the synthetic portfolio (scripts/simulate_portfolio.py) loaded first.
// Set PAYMENT_RATE_PER_MIN / LOGIN_RATE_PER_MIN high on staging, otherwise the API rate limits answer 429.
import http from "k6/http";
import { check, sleep } from "k6";
import { Trend, Rate } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://localhost:8000/api/v1";
const LOANS = (__ENV.LOAN_IDS || "").split(",").filter(Boolean);
const search = new Trend("search_ms", true);
const preview = new Trend("schedule_preview_ms", true);
const repay = new Trend("repayment_ms", true);
const errors = new Rate("errors");

export const options = {
  scenarios: {
    staff: { executor: "constant-vus", vus: 150, duration: "30m", exec: "staff" },              // NFR-PERF-008
    repayments: { executor: "constant-arrival-rate", rate: 30, timeUnit: "1s", duration: "30m",  // NFR-PERF-004
                  preAllocatedVUs: 60, maxVUs: 200, exec: "repayment" },
  },
  thresholds: {
    "http_req_duration{kind:read}": ["p(95)<400"],   // NFR-PERF-001
    search_ms: ["p(95)<500"],                        // NFR-PERF-002
    schedule_preview_ms: ["p(95)<300"],              // NFR-PERF-003 (<= 60 installments)
    repayment_ms: ["p(95)<800"],                     // NFR-PERF-004
    errors: ["rate<0.005"],                          // error rate < 0.5 %
  },
};

export function setup() {
  const r = http.post(`${BASE}/auth/login`, JSON.stringify({ username: __ENV.USERNAME, password: __ENV.PASSWORD }),
    { headers: { "Content-Type": "application/json" } });
  check(r, { "login ok": (x) => x.status === 200 });
  return { token: r.json("data.access_token") };
}

function h(token, extra) {
  return { headers: Object.assign({ Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, extra || {}) };
}

const TERMS = ["Sok", "Chan", "Dara", "L-0", "C-0", "012"];

export function staff(data) {
  const p = h(data.token);
  const reads = [`${BASE}/dashboard/summary`, `${BASE}/loans?page=1&page_size=25`, `${BASE}/repayments?page=1&page_size=25`,
                 `${BASE}/collections/summary`];
  const r1 = http.get(reads[Math.floor(Math.random() * reads.length)], Object.assign({ tags: { kind: "read" } }, p));
  errors.add(r1.status >= 400);
  const q = TERMS[Math.floor(Math.random() * TERMS.length)];
  const r2 = http.get(`${BASE}/borrowers?q=${q}&page=1&page_size=25`, Object.assign({ tags: { kind: "read" } }, p));
  search.add(r2.timings.duration);
  errors.add(r2.status >= 400);
  const r3 = http.post(`${BASE}/calculations/schedule-preview`, JSON.stringify({ principal: "1200", currency: "USD", term: 12, annual_rate: "18",
    interest_method: "REDUCING", amortisation: "EQUAL_INSTALLMENT", day_count: "30/360", frequency: "MONTHLY",
    disbursement_date: new Date().toISOString().slice(0, 10) }), p);
  preview.add(r3.timings.duration);
  errors.add(r3.status >= 400);
  sleep(1 + Math.random() * 2);
}

export function repayment(data) {
  if (!LOANS.length) return;
  const loan = LOANS[Math.floor(Math.random() * LOANS.length)];
  const key = `${__VU}-${__ITER}-${Date.now()}`;
  const r = http.post(`${BASE}/loans/${loan}/repayments`, JSON.stringify({ amount: "5.00", method: "BANK_TRANSFER",
    value_date: new Date().toISOString().slice(0, 10), external_reference: `K6-${key}` }), h(data.token, { "Idempotency-Key": key }));
  repay.add(r.timings.duration);
  errors.add(r.status >= 400);
}
