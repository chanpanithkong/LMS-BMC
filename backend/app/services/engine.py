"""Schedule engine — LMS-SRS-001 §10 (FR-CALC-001..011, BR-CALC-001..005).

Arithmetic is exact: amounts are integers in hundredths of the currency unit ("cents"), intermediate
values are `fractions.Fraction`, and rounding happens only where the SRS says, half-up (BR-CALC-003).
Results are returned as `Decimal`. Verified against the worked examples E1–E14 in §10.9
(tests/test_engine.py).
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Iterable, Literal, Optional

ENGINE_VERSION = "lms-engine-1.0"

InterestMethod = Literal["REDUCING", "FLAT", "SIMPLE"]
Amortisation = Literal["EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"]
DayCount = Literal["30/360", "ACT/365", "ACT/366", "ACT/ACT"]
Frequency = Literal["WEEKLY", "BIWEEKLY", "MONTHLY", "QUARTERLY", "AT_MATURITY"]
GraceType = Literal["NONE", "PRINCIPAL", "FULL_CAPITALISED"]

PERIODS = {"WEEKLY": 52, "BIWEEKLY": 26, "MONTHLY": 12, "QUARTERLY": 4, "AT_MATURITY": 12}

# SRS §10.2: valid interest-method / amortisation combinations.
VALID_COMBINATIONS: dict[str, set[str]] = {
    "REDUCING": {"EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY", "BULLET"},
    "FLAT": {"EQUAL_INSTALLMENT", "BULLET"},
    "SIMPLE": {"INTEREST_ONLY", "BULLET"},
}


class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Terms:
    principal: Decimal
    currency: str
    annual_rate: Decimal  # percent per year, e.g. 18
    interest_method: str
    amortisation: str
    day_count: str
    frequency: str
    term: int
    disbursement_date: date
    first_due_date: Optional[date] = None
    grace_type: str = "NONE"
    grace_periods: int = 0
    rounding_increment: Optional[Decimal] = None  # e.g. 100 riel


@dataclass
class Installment:
    no: int
    due_date: date
    payment_due_date: date
    days: int
    opening: Decimal
    principal: Decimal
    interest: Decimal
    total: Decimal
    closing: Decimal


@dataclass
class Schedule:
    installments: list[Installment]
    total_principal: Decimal
    total_interest: Decimal
    total_payment: Decimal
    regular_installment: Decimal
    maturity_date: date
    effective_rate_per_period: Decimal
    effective_rate_nominal_annual: Decimal
    engine_version: str = ENGINE_VERSION
    warnings: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- money helpers
def to_cents(v: Decimal | str | int) -> int:
    return int((Decimal(str(v)) * 100).to_integral_value())


def from_cents(c: int) -> Decimal:
    return (Decimal(c) / 100).quantize(Decimal("0.01"))


def round_half_up(v: Fraction, unit: int = 1) -> int:
    """Round a value in cents to a multiple of `unit` cents, halves away from zero."""
    q = v / unit
    sign = -1 if q < 0 else 1
    q = abs(q)
    n = q.numerator // q.denominator
    if (q - n) * 2 >= 1:
        n += 1
    return sign * n * unit


def round_up(v: Fraction, unit: int) -> int:
    q = v / unit
    n = -((-q.numerator) // q.denominator)
    return n * unit


# ----------------------------------------------------------------------------- date helpers
def add_months_anchored(d: date, months: int, anchor: int) -> date:
    total = d.year * 12 + (d.month - 1) + months
    y, m = divmod(total, 12)
    return date(y, m + 1, min(anchor, calendar.monthrange(y, m + 1)[1]))


def days_30360(a: date, b: date) -> int:
    d1, d2 = min(a.day, 30), min(b.day, 30)
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + (d2 - d1)


def actual_fraction(day_count: str, start: date, end: date) -> Fraction:
    """ACT/ACT splits a period at year ends: leap-year days over 366, the rest over 365."""
    if day_count == "ACT/365":
        return Fraction((end - start).days, 365)
    if day_count == "ACT/366":
        return Fraction((end - start).days, 366)
    result = Fraction(0)
    cur = start
    while cur < end:
        year_end = date(cur.year + 1, 1, 1)
        stop = min(year_end, end)
        result += Fraction((stop - cur).days, 366 if calendar.isleap(cur.year) else 365)
        cur = stop
    return result


def default_business_day(d: date, holidays: Iterable[date] = (), weekend: Iterable[int] = (6, 7)) -> date:
    """BR-CALC-004: the payment date moves to the next business day; the interest period keeps the scheduled date."""
    hol = set(holidays)
    wk = set(weekend)
    while d.isoweekday() in wk or d in hol:
        d += timedelta(days=1)
    return d


def _default_first_due(t: Terms) -> date:
    if t.frequency == "WEEKLY":
        return t.disbursement_date + timedelta(days=7)
    if t.frequency == "BIWEEKLY":
        return t.disbursement_date + timedelta(days=14)
    months = 3 if t.frequency == "QUARTERLY" else (t.term if t.frequency == "AT_MATURITY" else 1)
    return add_months_anchored(t.disbursement_date, months, t.disbursement_date.day)


def due_dates(t: Terms, count: int) -> list[date]:
    first = t.first_due_date or _default_first_due(t)
    if t.frequency in ("WEEKLY", "BIWEEKLY"):
        step = 7 if t.frequency == "WEEKLY" else 14
        return [first + timedelta(days=step * k) for k in range(count)]
    step = 3 if t.frequency == "QUARTERLY" else 1
    # BR-CALC-004 / §10 "Anchor": the anchor is the first due day; a month-end first due date anchors to
    # month-end (E7: 28 Feb → 31 Mar → 30 Apr 2027; E8: 29 Feb → 31 Mar → 30 Apr 2028).
    anchor = 31 if first.day == calendar.monthrange(first.year, first.month)[1] else first.day
    return [add_months_anchored(first, k * step, anchor) for k in range(count)]


# ----------------------------------------------------------------------------- validation
def validate_combination(interest_method: str, amortisation: str) -> None:
    if amortisation not in VALID_COMBINATIONS.get(interest_method, set()):
        raise EngineError("UNSUPPORTED_METHOD_COMBINATION",
                          f"{interest_method} interest cannot be combined with {amortisation} amortisation (SRS §10.2).")


def _validate(t: Terms) -> None:
    validate_combination(t.interest_method, t.amortisation)
    if t.principal <= 0:
        raise EngineError("ERR_VALIDATION_FAILED", "Principal must be greater than zero.")
    if t.term < 1:
        raise EngineError("ERR_VALIDATION_FAILED", "Term must be at least one period.")
    if t.annual_rate < 0:
        raise EngineError("ERR_VALIDATION_FAILED", "Rate cannot be negative.")
    if t.first_due_date and t.first_due_date <= t.disbursement_date:
        raise EngineError("ERR_VALIDATION_FAILED", "First due date must be after the disbursement date.")
    if t.grace_periods and t.grace_periods >= t.term:
        raise EngineError("ERR_VALIDATION_FAILED", "Grace periods must be fewer than the term.")
    if t.currency not in ("USD", "KHR"):
        raise EngineError("ERR_VALIDATION_FAILED", "Currency must be USD or KHR.")


# ----------------------------------------------------------------------------- schedule
def generate_schedule(t: Terms, holidays: Iterable[date] = (), weekend: Iterable[int] = (6, 7)) -> Schedule:
    _validate(t)
    hol = list(holidays)
    single = t.amortisation == "BULLET"
    count = 1 if single else t.term
    grace = 0 if single else (t.grace_periods or 0)
    grace_type = (t.grace_type or "NONE") if grace > 0 else "NONE"
    principal = to_cents(t.principal)
    annual = Fraction(Decimal(str(t.annual_rate))) / 100
    i = annual / PERIODS[t.frequency]
    dates = due_dates(t, count)
    periodic = t.day_count == "30/360"
    increment = to_cents(t.rounding_increment) if t.rounding_increment else 0
    unit = 100 if t.currency == "KHR" else 1  # KHR has no minor unit

    def rnd(v: Fraction) -> int:
        return round_half_up(v, unit)

    def interest_for(balance: int, k: int) -> int:
        if periodic:
            return rnd(balance * i)
        start = t.disbursement_date if k == 0 else dates[k - 1]
        return rnd(balance * annual * actual_fraction(t.day_count, start, dates[k]))

    # BR-CALC-005 / E10: irregular first period on 30/360 monthly products.
    odd_interest = 0
    if periodic and t.first_due_date and t.frequency == "MONTHLY" and not single:
        odd = days_30360(t.disbursement_date, t.first_due_date) - 30
        if odd != 0:
            odd_interest = rnd(principal * annual * odd / 360)

    rows: list[list[int]] = []  # [no, opening, principal, interest, total, closing]

    def row(no: int, opening: int, p: int, interest: int) -> list[int]:
        return [no, opening, p, interest, p + interest, opening - p]

    balance = principal
    if single:
        frac = Fraction(days_30360(t.disbursement_date, dates[0]), 360) if periodic \
            else actual_fraction(t.day_count, t.disbursement_date, dates[0])
        rows.append(row(1, principal, principal, rnd(principal * annual * frac)))
    elif t.interest_method == "FLAT":
        total_interest = rnd(principal * i * count)
        each = rnd(Fraction(total_interest, count))
        p_each = rnd(Fraction(principal, count))
        for k in range(count):
            last = k == count - 1
            p = balance if last else p_each
            rows.append(row(k + 1, balance, p, total_interest - each * (count - 1) if last else each))
            balance -= p
    elif t.amortisation == "INTEREST_ONLY":
        for k in range(count):
            last = k == count - 1
            rows.append(row(k + 1, balance, balance if last else 0, interest_for(balance, k)))
    else:
        for k in range(grace):
            interest = interest_for(balance, k)
            if grace_type == "FULL_CAPITALISED":
                rows.append([k + 1, balance, 0, interest, 0, balance + interest])
                balance += interest
            else:
                rows.append(row(k + 1, balance, 0, interest))
        remaining = count - grace
        if t.amortisation == "EQUAL_INSTALLMENT":
            annuity = Fraction(balance, remaining) if i == 0 else balance * i / (1 - 1 / (1 + i) ** remaining)
            installment = round_up(annuity, increment) if increment else rnd(annuity)
        else:
            installment = 0
        p_each = rnd(Fraction(balance, remaining))
        for k in range(grace, count):
            interest = interest_for(balance, k)
            last = k == count - 1
            p = balance if last else (installment - interest if t.amortisation == "EQUAL_INSTALLMENT" else p_each)
            if p <= 0 and not last:
                raise EngineError("ERR_VALIDATION_FAILED", "Installment does not cover interest for these terms.")
            rows.append(row(k + 1, balance, p, interest))
            balance -= p

    if odd_interest:
        rows[0][3] += odd_interest
        rows[0][4] += odd_interest

    installments = []
    for k, r in enumerate(rows):
        start = t.disbursement_date if k == 0 else dates[k - 1]
        installments.append(Installment(
            no=r[0], due_date=dates[k], payment_due_date=default_business_day(dates[k], hol, weekend),
            days=days_30360(start, dates[k]) if periodic else (dates[k] - start).days,
            opening=from_cents(r[1]), principal=from_cents(r[2]), interest=from_cents(r[3]),
            total=from_cents(r[4]), closing=from_cents(r[5]),
        ))

    total_interest = sum(r[3] for r in rows)
    total_payment = sum(r[4] for r in rows)
    capitalised = sum(r[3] for r in rows[:grace]) if grace_type == "FULL_CAPITALISED" else 0
    irr = internal_rate(principal, [r[4] for r in rows])
    ppy = PERIODS[t.frequency]
    return Schedule(
        installments=installments,
        total_principal=from_cents(total_payment - total_interest + capitalised),
        total_interest=from_cents(total_interest),
        total_payment=from_cents(total_payment),
        regular_installment=from_cents(rows[min(grace, len(rows) - 1)][4]),
        maturity_date=dates[-1],
        effective_rate_per_period=_pct(irr, 4),
        effective_rate_nominal_annual=_pct(irr * ppy, 2),
    )


def internal_rate(amount: int, payments: list[int]) -> Fraction:
    """Per-period IRR by bisection (FR-CALC-008 effective-rate disclosure).

    NPV is evaluated in 50-digit decimal arithmetic: exact fractions grow without bound over long schedules
    (260 weekly installments took tens of seconds); 50 digits is far beyond the 1e-18 bisection step and the
    disclosed precision, so the result is unchanged.
    """
    import decimal
    ctx = decimal.Context(prec=50)
    pays = [Decimal(p) for p in payments]
    amt = Decimal(amount)

    def npv(r: Fraction) -> Decimal:
        d = ctx.divide(Decimal(r.numerator), Decimal(r.denominator))
        v = ctx.divide(Decimal(1), ctx.add(Decimal(1), d))
        pv, f = Decimal(0), Decimal(1)
        for p in pays:
            f = ctx.multiply(f, v)
            pv = ctx.add(pv, ctx.multiply(p, f))
        return ctx.subtract(pv, amt)

    lo, hi = Fraction(0), Fraction(1)
    for _ in range(60):
        mid = (lo + hi) / 2
        mid = Fraction(round(mid * 10**18), 10**18)  # keep the fractions small
        if npv(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _pct(rate: Fraction, places: int) -> Decimal:
    scaled = rate * 100 * 10**places
    return Decimal(round_half_up(scaled)) / Decimal(10**places)


# ----------------------------------------------------------------------------- prepayment (§10.6)
def revise_prepayment(t: Terms, *, balance: Decimal, amount: Decimal, on: date, period_start: date,
                      remaining_due_dates: list[date], regular_total: Decimal, regular_principal: Decimal,
                      option: Literal["REDUCE_TERM", "REDUCE_INSTALLMENT"],
                      holidays: Iterable[date] = ()) -> list[Installment]:
    interest_only = t.amortisation == "INTEREST_ONLY"
    if t.interest_method != "REDUCING" or t.amortisation not in ("EQUAL_INSTALLMENT", "EQUAL_PRINCIPAL", "INTEREST_ONLY"):
        raise EngineError("UNSUPPORTED_PREPAYMENT_METHOD",
                          "Partial prepayment is available for reducing-balance installment and interest-only loans.")
    if interest_only and option == "REDUCE_TERM":
        raise EngineError("UNSUPPORTED_PREPAYMENT_OPTION", "Interest-only loans can only reduce the installment.")
    unit = 100 if t.currency == "KHR" else 1
    annual = Fraction(Decimal(str(t.annual_rate))) / 100
    i = annual / PERIODS[t.frequency]
    periodic = t.day_count == "30/360"
    before = to_cents(balance)
    bal = before - to_cents(amount)
    count = len(remaining_due_dates)
    hol = list(holidays)

    def rnd(v: Fraction) -> int:
        return round_half_up(v, unit)

    def first_interest() -> int:
        nxt = remaining_due_dates[0]
        if periodic:
            w = Fraction(days_30360(period_start, on), days_30360(period_start, nxt))
            return rnd((before * w + bal * (1 - w)) * i)
        return rnd(annual * (before * actual_fraction(t.day_count, period_start, on) + bal * actual_fraction(t.day_count, on, nxt)))

    installment = to_cents(regular_total)
    p_each = to_cents(regular_principal)
    if option == "REDUCE_INSTALLMENT":
        annuity = Fraction(bal, count) if i == 0 else bal * i / (1 - 1 / (1 + i) ** count)
        inc = to_cents(t.rounding_increment) if t.rounding_increment else 0
        installment = round_up(annuity, inc) if inc else rnd(annuity)
        p_each = rnd(Fraction(bal, count))

    out: list[Installment] = []
    start = period_start
    for k in range(count):
        if bal <= 0:
            break
        due = remaining_due_dates[k]
        if k == 0:
            interest = first_interest()
        else:
            interest = rnd(bal * i) if periodic else rnd(bal * annual * actual_fraction(t.day_count, start, due))
        p = 0 if interest_only else (installment - interest if t.amortisation == "EQUAL_INSTALLMENT" else p_each)
        if k == count - 1 or p >= bal:
            p = bal
        if p <= 0 and not interest_only:
            raise EngineError("ERR_VALIDATION_FAILED", "The revised installment does not cover interest for these terms.")
        out.append(Installment(no=k + 1, due_date=due, payment_due_date=default_business_day(due, hol),
                               days=days_30360(start, due) if periodic else (due - start).days,
                               opening=from_cents(bal), principal=from_cents(p), interest=from_cents(interest),
                               total=from_cents(p + interest), closing=from_cents(bal - p)))
        bal -= p
        start = due
    return out


def accrued_interest(balance: Decimal, t: Terms, start: date, end: date) -> Decimal:
    """Settlement interest (§10.7, E13)."""
    annual = Fraction(Decimal(str(t.annual_rate))) / 100
    frac = Fraction(max(days_30360(start, end), 0), 360) if t.day_count == "30/360" else actual_fraction(t.day_count, start, end)
    return from_cents(round_half_up(to_cents(balance) * annual * frac))


def penalty_interest(base: Decimal, daily_rate_percent: Decimal, chargeable_days: int) -> Decimal:
    """Penalty interest on a base amount (§10.8, E14)."""
    if chargeable_days <= 0:
        return Decimal("0.00")
    return from_cents(round_half_up(to_cents(base) * Fraction(Decimal(str(daily_rate_percent))) / 100 * chargeable_days))
