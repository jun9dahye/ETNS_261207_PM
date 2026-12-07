"""급여 계산 엔진 단위 테스트 (DB 불필요)."""
from decimal import Decimal as D

from app.services.payroll import (calc_employee, employee_base_hours, annual_income_tax, floor_unit, ceil_unit,
                                  DEFAULT_PARAMS)

PARAMS = {k: D(v) for k, v in DEFAULT_PARAMS.items()}
META = {
    "BASE": dict(in_ordinary=True, in_min=True, taxable=True, nontax_type=None, is_base=True),
    "MEAL": dict(in_ordinary=True, in_min=True, taxable=False, nontax_type="MEAL", is_base=False),
    "BONUS": dict(in_ordinary=False, in_min=False, taxable=True, nontax_type=None, is_base=False),
}
RULE = dict(weekly_hours=40, monthly_base_hours=209, rounding_unit=10, iaci_rate=None)


def rec(base, meal=200000, **kw):
    r = dict(items={"BASE": str(base), "MEAL": str(meal)}, weekly_hours=40, ot_hours=0, night_hours=0,
             holiday_hours=0, dependents=1)
    r.update(kw)
    return r


def test_rounding():
    assert floor_unit(D("12345.9"), 10) == D("12340")
    assert ceil_unit(D("12341"), 10) == D("12350")


def test_base_hours():
    assert employee_base_hours(40, 40, 209) == D("209")
    # 주 30시간: (30 + 6) * 365 / 7 / 12 = 156.43
    assert employee_base_hours(30, 40, 209) == D("156.43")


def test_min_wage_violation_and_adjust():
    p = dict(PARAMS, MIN_WAGE_HOURLY=D("10700"))
    r = calc_employee(rec(2000000), META, RULE, p, adjust_min_wage=False)
    assert r["min_wage_violation"] is True          # (2,000,000+200,000)/209 = 10,526 < 10,700
    r2 = calc_employee(rec(2000000), META, RULE, p, adjust_min_wage=True)
    assert r2["min_wage_violation"] is False
    # 필요액 10,700*209 = 2,236,300 → 부족 36,300 → 10원 올림 36,300
    assert D(r2["min_wage_adjust"]) == D("36300")
    assert D(r2["items"]["BASE"]) == D("2036300")


def test_nontax_meal_limit():
    r = calc_employee(rec(3000000, meal=250000), META, RULE, PARAMS)
    assert D(r["nontax"]) == D("200000")             # 식대는 한도 20만원까지만 비과세
    assert D(r["taxable"]) == D("3050000")


def test_insurance():
    r = calc_employee(rec(3000000), META, RULE, PARAMS)
    taxable = D("3000000")
    assert D(r["nps_emp"]) == floor_unit(taxable * D("9.5") / 100 / 2)       # 142,500
    assert D(r["nhi_emp"]) == floor_unit(taxable * D("7.19") / 100 / 2)      # 107,850
    assert D(r["ei_emp"]) == floor_unit(taxable * D("0.9") / 100)            # 27,000
    assert D(r["employer_cost"]) == D(r["gross"]) + D(r["er_insurance"]) + D(r["retirement"])


def test_nps_cap():
    r = calc_employee(rec(9000000), META, RULE, PARAMS)
    assert D(r["nps_emp"]) == floor_unit(D("6370000") * D("9.5") / 100 / 2)


def test_overtime():
    r = calc_employee(rec(2090000, meal=0, ot_hours=10), META, RULE, PARAMS)
    # 통상시급 = 2,090,000/209 = 10,000 → 연장 10h * 1.5 = 150,000
    assert D(r["ot_pay"]) == D("150000")


def test_ordinary_excludes_bonus():
    r1 = calc_employee(dict(rec(2090000, meal=0, ot_hours=10), items={"BASE": "2090000", "BONUS": "500000"}),
                       META, RULE, PARAMS)
    assert D(r1["ot_pay"]) == D("150000")            # 통상임금 미포함 항목은 연장수당에 영향 없음


def test_income_tax_monotonic():
    t1 = annual_income_tax(D(30_000_000), 1, D(0))
    t2 = annual_income_tax(D(60_000_000), 1, D(0))
    assert D(0) < t1 < t2
    assert annual_income_tax(D(10_000_000), 4, D(0)) == D(0)
