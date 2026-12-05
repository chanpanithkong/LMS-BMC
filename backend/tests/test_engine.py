"""Schedule engine against the worked examples of LMS-SRS-001 §10.9 (E1–E14) and AT-CALC-01..03."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest

from app.services.engine import EngineError, Terms, accrued_interest, generate_schedule, penalty_interest, revise_prepayment

BASE = Terms(principal=D("1200.00"), currency="USD", annual_rate=D("18"), interest_method="REDUCING",
             amortisation="EQUAL_INSTALLMENT", day_count="30/360", frequency="MONTHLY", term=12,
             disbursement_date=date(2027, 1, 5))


def s(values):
    return [str(v) for v in values]


def test_e1_at_calc_01_annuity():
    e1 = generate_schedule(BASE)
    r = e1.installments
    assert s([r[0].total, r[0].principal, r[0].interest]) == ["110.02", "92.02", "18.00"]
    assert all(x.total == D("110.02") for x in r[:11])
    assert s([r[11].total, r[11].principal, r[11].interest]) == ["109.98", "108.35", "1.63"]
    assert s([e1.total_interest, e1.total_principal, e1.total_payment]) == ["120.20", "1200.00", "1320.20"]
    assert str(r[2].closing) == "919.78"


def test_e2_at_calc_02_equal_principal():
    e2 = generate_schedule(replace(BASE, amortisation="EQUAL_PRINCIPAL", term=6))
    assert s(x.total for x in e2.installments) == ["218.00", "215.00", "212.00", "209.00", "206.00", "203.00"]
    assert str(e2.total_interest) == "63.00"


def test_e3_flat_and_effective_rate():
    e3 = generate_schedule(replace(BASE, principal=D("1000.00"), annual_rate=D("24"), interest_method="FLAT", term=6))
    assert s(x.total for x in e3.installments) == ["186.67"] * 5 + ["186.65"]
    assert s([e3.total_interest, e3.effective_rate_per_period, e3.effective_rate_nominal_annual]) == ["120.00", "3.3374", "40.05"]


def test_e4_interest_only():
    e4 = generate_schedule(replace(BASE, principal=D("5000.00"), annual_rate=D("12"), amortisation="INTEREST_ONLY", term=6))
    assert s(x.total for x in e4.installments) == ["50.00"] * 5 + ["5050.00"]


def test_e5_simple_bullet_act365():
    e5 = generate_schedule(replace(BASE, principal=D("2000.00"), annual_rate=D("15"), interest_method="SIMPLE",
                                   amortisation="BULLET", day_count="ACT/365", term=1,
                                   disbursement_date=date(2027, 1, 1), first_due_date=date(2027, 4, 1)))
    assert s([e5.total_interest, e5.total_payment]) == ["73.97", "2073.97"]


def test_e6_khr_whole_riel_and_100_riel_rounding():
    khr = replace(BASE, principal=D("4000000"), currency="KHR", annual_rate=D("24"))
    e6 = generate_schedule(khr)
    r = e6.installments
    assert s([r[0].total, r[0].interest, r[0].principal, r[11].total, e6.total_interest]) == \
        ["378238.00", "80000.00", "298238.00", "378244.00", "538862.00"]
    e6b = generate_schedule(replace(khr, rounding_increment=D("100")))
    assert s([e6b.installments[0].total, e6b.installments[11].total, e6b.total_interest]) == ["378300.00", "377475.00", "538775.00"]


def test_e7_month_end_actual_days_and_business_day():
    t = replace(BASE, principal=D("1000.00"), amortisation="EQUAL_PRINCIPAL", day_count="ACT/365", term=3,
                disbursement_date=date(2027, 1, 15), first_due_date=date(2027, 2, 28))
    e7 = generate_schedule(t)
    assert [x.due_date for x in e7.installments] == [date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)]
    assert [x.days for x in e7.installments] == [44, 31, 30]
    assert s(x.interest for x in e7.installments) == ["21.70", "10.19", "4.93"]
    assert s(x.total for x in e7.installments) == ["355.03", "343.52", "338.27"]
    assert str(e7.total_interest) == "36.82"
    # 28 Feb 2027 is a Sunday: payment moves to Monday 1 Mar, the interest period does not.
    assert e7.installments[0].payment_due_date == date(2027, 3, 1)
    m = generate_schedule(replace(t, disbursement_date=date(2026, 12, 15), first_due_date=date(2027, 1, 31)))
    assert [x.due_date for x in m.installments] == [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31)]


def test_e8_at_calc_03_leap_year_actual():
    t = replace(BASE, principal=D("1000.00"), amortisation="EQUAL_PRINCIPAL", day_count="ACT/365", term=3,
                disbursement_date=date(2028, 1, 31), first_due_date=date(2028, 2, 29))
    e8 = generate_schedule(t)
    assert e8.installments[0].days == 29 and str(e8.installments[0].interest) == "14.30"
    assert [x.due_date for x in e8.installments] == [date(2028, 2, 29), date(2028, 3, 31), date(2028, 4, 30)]
    assert s(x.interest for x in e8.installments) == ["14.30", "10.19", "4.93"] and str(e8.total_interest) == "29.42"
    a366 = generate_schedule(replace(t, day_count="ACT/366"))
    assert s(x.interest for x in a366.installments) == ["14.26", "10.16", "4.92"] and str(a366.total_interest) == "29.34"
    assert str(generate_schedule(replace(t, day_count="ACT/ACT")).total_interest) == "29.34"


def test_e9_principal_grace():
    e9 = generate_schedule(replace(BASE, term=8, grace_type="PRINCIPAL", grace_periods=2))
    r = e9.installments
    assert s([r[0].total, r[2].total, r[7].principal, r[7].interest, e9.total_interest]) == ["18.00", "210.63", "207.52", "3.11", "99.78"]


def test_e10_odd_first_period():
    e10 = generate_schedule(replace(BASE, disbursement_date=date(2027, 1, 20), first_due_date=date(2027, 3, 5)))
    assert str(e10.installments[0].total) == "119.02"


def test_e11_weekly():
    e11 = generate_schedule(replace(BASE, principal=D("520.00"), annual_rate=D("26"), frequency="WEEKLY", term=10))
    assert s([e11.installments[0].total, e11.installments[9].total, e11.total_interest]) == ["53.44", "53.46", "14.42"]


def test_e12_capitalised_grace():
    e12 = generate_schedule(replace(BASE, principal=D("1000.00"), annual_rate=D("12"), term=6,
                                    grace_type="FULL_CAPITALISED", grace_periods=2))
    r = e12.installments
    assert s([r[1].closing, r[2].total, r[5].total, e12.total_interest]) == ["1020.10", "261.43", "261.44", "45.73"]


def test_e13_settlement_interest():
    assert str(accrued_interest(D("919.78"), BASE, date(2027, 4, 5), date(2027, 4, 20))) == "6.90"


def test_e14_penalty():
    assert str(penalty_interest(D("110.02"), D("0.1"), 7)) == "0.77"
    assert str(penalty_interest(D("92.02"), D("0.1"), 7)) == "0.64"


def test_at_prd_02_flat_equal_principal_rejected():
    with pytest.raises(EngineError) as e:
        generate_schedule(replace(BASE, interest_method="FLAT", amortisation="EQUAL_PRINCIPAL"))
    assert e.value.code == "UNSUPPORTED_METHOD_COMBINATION"


@pytest.mark.parametrize("option,on,expected", [
    ("REDUCE_TERM", date(2027, 4, 5), [7, "110.02", "10.80", "103.20", "101.67", "43.54", "0.00"]),
    ("REDUCE_INSTALLMENT", date(2027, 4, 5), [9, "86.09", "10.80", "86.13", "84.86", "55.07", "0.00"]),
    ("REDUCE_TERM", date(2027, 4, 20), [7, "110.02", "12.30", "104.83", "103.28", "45.17", "0.00"]),
    ("REDUCE_INSTALLMENT", date(2027, 4, 20), [9, "86.09", "12.30", "87.81", "86.51", "56.75", "0.00"]),
])
def test_partial_prepayment(option, on, expected):
    e1 = generate_schedule(BASE).installments
    after3 = e1[3:]
    rows = revise_prepayment(BASE, balance=D("919.78"), amount=D("200.00"), on=on, period_start=date(2027, 4, 5),
                             remaining_due_dates=[r.due_date for r in after3], regular_total=after3[0].total,
                             regular_principal=after3[0].principal, option=option)
    got = [len(rows), str(rows[0].total), str(rows[0].interest), str(rows[-1].total), str(rows[-1].principal),
           str(sum(r.interest for r in rows)), str(rows[-1].closing)]
    assert got == expected
