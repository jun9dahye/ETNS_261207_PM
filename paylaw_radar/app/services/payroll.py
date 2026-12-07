"""M5 급여·인건비 계산 엔진 (순수 함수, Decimal 사용).

주의: 근로소득세는 간이세액표를 연간 환산 공식으로 근사한 값입니다. 실제 원천징수액과
다를 수 있으므로 정확한 금액은 국세청 간이세액표로 확인해야 합니다.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING

ENGINE_VERSION = "1.0.0"
D = Decimal
ZERO = D("0")

# DB에 값이 없을 때 쓰는 기본값 (seed 데이터와 동일, 반드시 고시로 확인)
DEFAULT_PARAMS = {
    "MIN_WAGE_HOURLY": "10320", "NPS_RATE": "9.5", "NPS_CAP_UPPER": "6370000", "NPS_CAP_LOWER": "400000",
    "NHI_RATE": "7.19", "LTC_RATE": "13.14", "EI_RATE_EMP": "0.9", "EI_RATE_ER": "1.15",
    "IACI_RATE": "1.47", "OT_PREMIUM": "50", "NIGHT_PREMIUM": "50", "HOLIDAY_PREMIUM": "50",
    "MEAL_NONTAX_LIMIT": "200000", "CHILDCARE_NONTAX_LIMIT": "200000",
}

RESULT_KEYS = [
    ("gross", "총지급액"), ("ot_pay", "연장수당"), ("night_pay", "야간수당"), ("holiday_pay", "휴일수당"),
    ("nontax", "비과세"), ("taxable", "과세급여"),
    ("nps_emp", "국민연금(근로자)"), ("nhi_emp", "건강보험(근로자)"), ("ltc_emp", "장기요양(근로자)"),
    ("ei_emp", "고용보험(근로자)"), ("income_tax", "근로소득세"), ("local_tax", "지방소득세"),
    ("deductions", "공제합계"), ("net_pay", "실지급액"),
    ("nps_er", "국민연금(사업주)"), ("nhi_er", "건강보험(사업주)"), ("ltc_er", "장기요양(사업주)"),
    ("ei_er", "고용보험(사업주)"), ("iaci_er", "산재보험(사업주)"), ("er_insurance", "사업주 4대보험"),
    ("retirement", "퇴직급여 충당"), ("employer_cost", "월 인건비"),
]


def floor_unit(v, unit=10):
    unit = D(unit or 1)
    return (D(v) / unit).to_integral_value(rounding=ROUND_FLOOR) * unit


def ceil_unit(v, unit=10):
    unit = D(unit or 1)
    return (D(v) / unit).to_integral_value(rounding=ROUND_CEILING) * unit


def load_params(on=None, overrides=None):
    """on 날짜 기준 유효한 법정 파라미터 + overrides."""
    from ..models import LegalParameter
    on = on or date.today()
    out = {k: D(v) for k, v in DEFAULT_PARAMS.items()}
    rows = (LegalParameter.query.filter(LegalParameter.effective_from <= on)
            .order_by(LegalParameter.code, LegalParameter.effective_from).all())
    for r in rows:  # 날짜 오름차순이므로 마지막 값이 최신
        out[r.code] = D(r.value)
    for k, v in (overrides or {}).items():
        if v not in (None, ""):
            out[k] = D(str(v).replace(",", ""))
    return out


def employee_base_hours(weekly_hours, rule_weekly, rule_base):
    """월 환산 기준시간. 주 소정근로시간이 규정과 다르면 주휴시간 포함 비례 환산."""
    if not weekly_hours or float(weekly_hours) == float(rule_weekly or 40):
        return D(str(rule_base or 209))
    wh = D(str(weekly_hours))
    paid_rest = (wh / D(5)) if wh >= 15 else ZERO
    paid_rest = min(paid_rest, D(8))
    return ((wh + paid_rest) * D(365) / D(7) / D(12)).quantize(D("0.01"))


def annual_income_tax(annual_taxable, dependents, annual_nps):
    """근로소득세(연) 근사 계산."""
    s = D(annual_taxable)
    if s <= 0:
        return ZERO
    if s <= 5_000_000:
        ded = s * D("0.7")
    elif s <= 15_000_000:
        ded = D(3_500_000) + (s - 5_000_000) * D("0.4")
    elif s <= 45_000_000:
        ded = D(7_500_000) + (s - 15_000_000) * D("0.15")
    elif s <= 100_000_000:
        ded = D(12_000_000) + (s - 45_000_000) * D("0.05")
    else:
        ded = D(14_750_000) + (s - 100_000_000) * D("0.02")
    ded = min(ded, D(20_000_000))
    base = s - ded - D(1_500_000) * max(int(dependents or 1), 1) - D(annual_nps)
    if base <= 0:
        return ZERO
    brackets = [(14_000_000, "0.06", 0), (50_000_000, "0.15", 1_260_000), (88_000_000, "0.24", 5_760_000),
                (150_000_000, "0.35", 15_440_000), (300_000_000, "0.38", 19_940_000),
                (500_000_000, "0.40", 25_940_000), (1_000_000_000, "0.42", 35_940_000)]
    tax = base * D("0.45") - 65_940_000
    for limit, rate, prog in brackets:
        if base <= limit:
            tax = base * D(rate) - prog
            break
    # 근로소득세액공제
    credit = tax * D("0.55") if tax <= 1_300_000 else D(715_000) + (tax - 1_300_000) * D("0.30")
    if s <= 33_000_000:
        cap = D(740_000)
    elif s <= 70_000_000:
        cap = max(D(660_000), D(740_000) - (s - 33_000_000) * D("0.008"))
    else:
        cap = max(D(500_000), D(660_000) - (s - 70_000_000) * D("0.5"))
    return max(ZERO, tax - min(credit, cap))


def calc_employee(rec, meta, rule, params, adjust_min_wage=False):
    """직원 1명 월 급여 계산.

    rec  : {items:{code:amount}, weekly_hours, ot_hours, night_hours, holiday_hours, dependents}
    meta : {code: {in_ordinary, in_min, taxable, nontax_type, is_base}}
    rule : {weekly_hours, monthly_base_hours, rounding_unit, iaci_rate}
    """
    unit = int(rule.get("rounding_unit") or 10)
    items = {k: D(str(v or 0)) for k, v in (rec.get("items") or {}).items()}
    base_hours = employee_base_hours(rec.get("weekly_hours"), rule.get("weekly_hours"), rule.get("monthly_base_hours"))

    def sum_where(flag):
        return sum((v for k, v in items.items() if meta.get(k, {}).get(flag, True)), ZERO)

    min_incl = sum_where("in_min")
    hourly_min = (min_incl / base_hours) if base_hours else ZERO
    min_wage = params["MIN_WAGE_HOURLY"]
    violation = hourly_min < min_wage
    adjust = ZERO
    if violation and adjust_min_wage:
        adjust = ceil_unit(min_wage * base_hours - min_incl, 10)
        base_code = next((k for k, m in meta.items() if m.get("is_base") and k in items), None) \
            or next((k for k in items if meta.get(k, {}).get("in_min", True)), "BASE")
        items[base_code] = items.get(base_code, ZERO) + adjust
        min_incl += adjust
        hourly_min = min_incl / base_hours
        violation = False

    ordinary = sum_where("in_ordinary")
    hourly_ord = (ordinary / base_hours) if base_hours else ZERO
    ot_h, night_h, hol_h = (D(str(rec.get(k) or 0)) for k in ("ot_hours", "night_hours", "holiday_hours"))
    ot_pay = floor_unit(hourly_ord * ot_h * (1 + params["OT_PREMIUM"] / 100), unit)
    night_pay = floor_unit(hourly_ord * night_h * (params["NIGHT_PREMIUM"] / 100), unit)
    hol_pay = floor_unit(hourly_ord * hol_h * (1 + params["HOLIDAY_PREMIUM"] / 100), unit)
    gross = sum(items.values(), ZERO) + ot_pay + night_pay + hol_pay

    nontax = ZERO
    for k, v in items.items():
        m = meta.get(k, {})
        if not m.get("taxable", True):
            nt = m.get("nontax_type")
            if nt == "MEAL":
                nontax += min(v, params["MEAL_NONTAX_LIMIT"])
            elif nt == "CHILDCARE":
                nontax += min(v, params["CHILDCARE_NONTAX_LIMIT"])
            else:
                nontax += v
    taxable = gross - nontax

    nps_base = min(max(floor_unit(taxable, 1000), params["NPS_CAP_LOWER"]), params["NPS_CAP_UPPER"])
    nps_emp = floor_unit(nps_base * params["NPS_RATE"] / 100 / 2, unit)
    nhi_emp = floor_unit(taxable * params["NHI_RATE"] / 100 / 2, unit)
    ltc_emp = floor_unit(nhi_emp * params["LTC_RATE"] / 100, unit)
    ei_emp = floor_unit(taxable * params["EI_RATE_EMP"] / 100, unit)
    iaci_rate = D(str(rule["iaci_rate"])) if rule.get("iaci_rate") else params["IACI_RATE"]
    ei_er = floor_unit(taxable * params["EI_RATE_ER"] / 100, unit)
    iaci_er = floor_unit(taxable * iaci_rate / 100, unit)
    er_ins = nps_emp + nhi_emp + ltc_emp + ei_er + iaci_er

    annual_tax = annual_income_tax(taxable * 12, rec.get("dependents"), nps_emp * 12)
    income_tax = floor_unit(annual_tax / 12, unit)
    local_tax = floor_unit(income_tax / 10, unit)
    deductions = nps_emp + nhi_emp + ltc_emp + ei_emp + income_tax + local_tax
    retirement = floor_unit(gross / 12, unit)

    r = dict(
        items={k: str(v) for k, v in items.items()},
        base_hours=str(base_hours), hourly_min=str(hourly_min.quantize(D("0.01"))),
        hourly_ordinary=str(hourly_ord.quantize(D("0.01"))), min_wage=str(min_wage),
        min_wage_violation=bool(violation), min_wage_adjust=str(adjust),
        ot_pay=ot_pay, night_pay=night_pay, holiday_pay=hol_pay, gross=gross, nontax=nontax, taxable=taxable,
        nps_emp=nps_emp, nps_er=nps_emp, nhi_emp=nhi_emp, nhi_er=nhi_emp, ltc_emp=ltc_emp, ltc_er=ltc_emp,
        ei_emp=ei_emp, ei_er=ei_er, iaci_er=iaci_er, er_insurance=er_ins,
        income_tax=income_tax, local_tax=local_tax, deductions=deductions, net_pay=gross - deductions,
        retirement=retirement, employer_cost=gross + er_ins + retirement,
    )
    return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()}


# ---------------- DB 연결부 ----------------
def client_meta(client):
    return {w.code: dict(in_ordinary=w.in_ordinary_wage, in_min=w.in_min_wage, taxable=w.taxable,
                         nontax_type=w.nontax_type, is_base=w.is_base) for w in client.wage_items}


def client_rule(client):
    r = client.current_rule
    if not r:
        return dict(weekly_hours=40, monthly_base_hours=209, rounding_unit=10, iaci_rate=None)
    return dict(weekly_hours=r.weekly_hours, monthly_base_hours=r.monthly_base_hours,
                rounding_unit=r.rounding_unit, iaci_rate=r.iaci_rate)


def record_dict(rec):
    return dict(items=rec.items or {}, weekly_hours=rec.weekly_hours, ot_hours=rec.ot_hours,
                night_hours=rec.night_hours, holiday_hours=rec.holiday_hours, dependents=rec.dependents)


def count_min_wage_violations(client, snapshot, min_wage):
    """M4 영향 인원: 새 최저시급 미달 직원 수."""
    meta, rule = client_meta(client), client_rule(client)
    cnt = 0
    for rec in snapshot.records:
        min_incl = sum((D(str(v or 0)) for k, v in (rec.items or {}).items()
                        if meta.get(k, {}).get("in_min", True)), ZERO)
        bh = employee_base_hours(rec.weekly_hours, rule["weekly_hours"], rule["monthly_base_hours"])
        if bh and min_incl / bh < D(str(min_wage)):
            cnt += 1
    return cnt


def scenario_params(scenario):
    """시나리오 → (before_params, after_params)."""
    from ..models import LawAnalysis
    from ..extensions import db
    from ..utils import parse_date
    before_date = parse_date(scenario.get("before_date")) or date.today()
    analyses = [db.session.get(LawAnalysis, int(i)) for i in scenario.get("analysis_ids", [])]
    analyses = [a for a in analyses if a]
    after_date = parse_date(scenario.get("after_date"))
    if not after_date:
        dates = [a.effective_date for a in analyses if a.effective_date]
        after_date = max(dates) if dates else before_date
    before = load_params(before_date)
    after = load_params(after_date)
    for a in analyses:
        for p in a.parameters or []:
            if p.get("new") not in (None, ""):
                after[p["code"]] = D(str(p["new"]))
    pct = scenario.get("min_wage_increase_pct")
    if pct not in (None, ""):
        after["MIN_WAGE_HOURLY"] = ceil_unit(before["MIN_WAGE_HOURLY"] * (1 + D(str(pct)) / 100), 10)
    for k, v in (scenario.get("overrides") or {}).items():
        if v not in (None, ""):
            after[k] = D(str(v).replace(",", ""))
    return before, after, before_date, after_date


def run_simulation(sim):
    from ..extensions import db
    from ..models import SimulationResult
    client, snap = sim.client, sim.snapshot
    meta, rule = client_meta(client), client_rule(client)
    sc = sim.scenario or {}
    before_p, after_p, bd, ad = scenario_params(sc)
    strategy = sc.get("strategy", "raise_base")
    SimulationResult.query.filter_by(simulation_id=sim.id).delete()

    tot_b, tot_a = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    by_dept, by_grade = defaultdict(lambda: [ZERO, ZERO]), defaultdict(lambda: [ZERO, ZERO])
    viol_b = viol_a = adjusted = 0
    for rec in snap.records:
        rd = record_dict(rec)
        b = calc_employee(rd, meta, rule, before_p, adjust_min_wage=False)
        a = calc_employee(rd, meta, rule, after_p, adjust_min_wage=(strategy == "raise_base"))
        viol_b += b["min_wage_violation"]
        viol_a += a["min_wage_violation"]
        adjusted += D(a["min_wage_adjust"]) > 0
        for k, _ in RESULT_KEYS:
            tot_b[k] += D(b[k])
            tot_a[k] += D(a[k])
        diff = D(a["employer_cost"]) - D(b["employer_cost"])
        for bucket, key in ((by_dept, rec.department or "-"), (by_grade, rec.job_grade or "-")):
            bucket[key][0] += D(b["employer_cost"])
            bucket[key][1] += D(a["employer_cost"])
        db.session.add(SimulationResult(simulation_id=sim.id, emp_key=rec.emp_key, department=rec.department,
                                        job_grade=rec.job_grade, before_json=b, after_json=a, diff_total=str(diff)))

    def pct(a, b):
        return float((a - b) / b * 100) if b else 0.0

    cost_b, cost_a = tot_b["employer_cost"], tot_a["employer_cost"]
    sim.summary = dict(
        headcount=len(snap.records),
        before={k: str(v) for k, v in tot_b.items()}, after={k: str(v) for k, v in tot_a.items()},
        diff_cost=str(cost_a - cost_b), diff_cost_annual=str((cost_a - cost_b) * 12),
        diff_pct=round(pct(cost_a, cost_b), 2),
        by_department={k: {"before": str(v[0]), "after": str(v[1]), "diff": str(v[1] - v[0])} for k, v in by_dept.items()},
        by_grade={k: {"before": str(v[0]), "after": str(v[1]), "diff": str(v[1] - v[0])} for k, v in by_grade.items()},
        violations_before=viol_b, violations_after=viol_a, adjusted_count=adjusted,
        params_before={k: str(v) for k, v in before_p.items()},
        params_after={k: str(v) for k, v in after_p.items()},
        before_date=bd.isoformat(), after_date=ad.isoformat(), strategy=strategy,
    )
    sim.engine_version = ENGINE_VERSION
    sim.status = "DONE"
    db.session.commit()
    return sim
