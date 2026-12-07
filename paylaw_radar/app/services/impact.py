"""M4 고객사별 법령 영향 분석 (규칙 → 데이터 → AI 3단계)."""
from datetime import date

from ..extensions import db
from ..models import Client, ImpactAssessment, ActionItem, LawAnalysis
from . import payroll
from .ai import impact_comment

ACTIONS_BY_CATEGORY = {
    "WAGE_MIN": ["최저임금 미달 인원 기본급 조정", "ERP 최저임금 기준값 변경", "근로자 급여 변경 안내"],
    "WAGE_ORDINARY": ["통상임금 범위 재검토", "연장·야간수당 산정 기준 변경"],
    "WORK_HOURS": ["근로시간·가산수당 규정 점검", "ERP 가산율 설정 확인"],
    "LEAVE": ["취업규칙 휴가 규정 개정 검토", "근태 시스템 휴가 설정 변경"],
    "SOCIAL_INS": ["ERP 4대보험 요율 갱신", "시행월 공제액 검증"],
    "TAX": ["ERP 간이세액표/비과세 한도 갱신", "원천징수 검증"],
    "RETIREMENT": ["퇴직급여 규정·적립 기준 점검"],
    "ALLOWANCE": ["수당 규정 및 과세 여부 점검"],
    "EMPLOYMENT": ["근로계약서 양식 점검"],
    "REPORTING": ["신고 서식·기한 확인"],
}
LEVEL_ORDER = {"NONE": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}
RATE_CODES = {"NPS_RATE", "NPS_CAP_UPPER", "NPS_CAP_LOWER", "NHI_RATE", "LTC_RATE", "EI_RATE_EMP", "EI_RATE_ER",
              "IACI_RATE", "MEAL_NONTAX_LIMIT", "CHILDCARE_NONTAX_LIMIT", "OT_PREMIUM", "NIGHT_PREMIUM",
              "HOLIDAY_PREMIUM"}


def check_conditions(client, cond):
    """1단계: 적용 조건 비교. 반환 (applicability, reasons)."""
    reasons = []
    cond = cond or {}
    n = client.employee_count or 0
    mn, mx = cond.get("min_employee_count"), cond.get("max_employee_count")
    try:
        if mn not in (None, "") and n < int(mn):
            return "NOT_APPLICABLE", [f"상시근로자 {n}명 < 적용 기준 {mn}명 이상"]
        if mx not in (None, "") and n > int(mx):
            return "NOT_APPLICABLE", [f"상시근로자 {n}명 > 적용 기준 {mx}명 이하"]
    except (TypeError, ValueError):
        reasons.append("규모 조건 해석 불가")
    inds = [str(i) for i in (cond.get("industries") or []) if i]
    if inds:
        if not client.industry_code:
            return "NEEDS_REVIEW", ["업종 코드 미등록 → 업종 조건 판단 불가"]
        if not any(client.industry_code.startswith(i) for i in inds):
            return "NOT_APPLICABLE", [f"업종 {client.industry_code} 은(는) 적용 업종 {inds} 아님"]
        reasons.append(f"업종 조건 {inds} 해당")
    if mn or mx:
        reasons.append(f"규모 조건 충족 (상시 {n}명)")
    if not reasons:
        reasons.append("특별한 적용 제외 조건 없음 → 전체 사업장 적용")
    return "APPLICABLE", reasons


def assess(client, analysis, use_ai=True, user_id=None):
    ia = ImpactAssessment.query.filter_by(client_id=client.id, law_analysis_id=analysis.id).first()
    if ia and ia.override_reason:
        # 사용자가 수정한 판단은 자동 덮어쓰지 않음 (stale 표시만 해제하지 않음)
        return ia
    if not ia:
        ia = ImpactAssessment(client_id=client.id, law_analysis_id=analysis.id)
        db.session.add(ia)
    applic, reasons = check_conditions(client, analysis.conditions)
    snap = client.latest_snapshot
    total = len(snap.records) if snap else (client.employee_count or 0)
    affected, level, items = 0, "NONE", []
    cats = set(analysis.categories or [])

    if applic == "NOT_APPLICABLE":
        level = "NONE"
    else:
        level = analysis.impact_level or "LOW"
        params = {p["code"]: p for p in (analysis.parameters or [])}
        # 2단계: 데이터 기반 판단
        if "MIN_WAGE_HOURLY" in params:
            if snap:
                affected = payroll.count_min_wage_violations(client, snap, params["MIN_WAGE_HOURLY"]["new"])
                reasons.append(f"새 최저시급 {int(float(params['MIN_WAGE_HOURLY']['new'])):,}원 미달 인원 {affected}명 "
                               f"(기준월 {snap.base_month}, 전체 {total}명)")
                level = "HIGH" if affected > 0 else "LOW"
                items = [w.name for w in client.wage_items if w.in_min_wage]
            else:
                reasons.append("급여 데이터 미등록 → 영향 인원 계산 불가")
                applic = "NEEDS_REVIEW"
        elif set(params) & RATE_CODES:
            affected = total
            level = "MEDIUM"  # 요율 변경은 전 직원 공통·소폭 변동 → 고객사 단위로는 '중'
            reasons.append(f"요율/한도 변경 → 전 직원({total}명) 공제·부담액 변동")
            items = ["4대보험/세금 공제"]
        else:
            affected = total if cats & {"WAGE_ORDINARY", "WORK_HOURS", "LEAVE", "RETIREMENT", "ALLOWANCE"} else 0
            if cats & {"WAGE_ORDINARY", "WORK_HOURS"}:
                items = [w.name for w in client.wage_items if w.in_ordinary_wage]
    actions = []
    for c in analysis.categories or []:
        actions += ACTIONS_BY_CATEGORY.get(c, [])
    actions += (analysis.conditions or {}).get("required_actions", [])
    actions = list(dict.fromkeys(actions)) if level != "NONE" else []

    ia.applicability, ia.impact_level, ia.affected_count, ia.total_count = applic, level, affected, total
    ia.affected_items, ia.required_actions, ia.reasons = items, actions, reasons
    ia.due_date = analysis.effective_date
    ia.is_stale = False
    ia.updated_by = user_id
    if use_ai and level in ("HIGH", "MEDIUM"):
        ia.ai_comment = impact_comment(client, analysis, {"영향도": level, "영향인원": affected, "전체인원": total,
                                                           "판단근거": reasons}) or ia.ai_comment
    db.session.flush()
    create_action_drafts(ia)
    return ia


def create_action_drafts(ia):
    """M7-03 필요 조치 → 조치 항목 초안 자동 생성 (중복 방지)."""
    if ia.impact_level in (None, "NONE"):
        return 0
    client = ia.client or db.session.get(Client, ia.client_id)
    assignee = client.consultants[0].id if client.consultants else None
    prio = {"HIGH": "HIGH", "MEDIUM": "MEDIUM"}.get(ia.impact_level, "LOW")
    n = 0
    for title in ia.required_actions or []:
        exists = ActionItem.query.filter_by(impact_assessment_id=ia.id, title=title).first()
        if exists:
            continue
        db.session.add(ActionItem(client_id=ia.client_id, impact_assessment_id=ia.id, title=title,
                                  description=f"[자동 생성] {ia.analysis.law_change.law_name} 개정 대응",
                                  assignee_id=assignee, priority=prio, due_date=ia.due_date, status="TODO"))
        n += 1
    return n


def run_for_analysis(analysis, use_ai=True, user_id=None):
    out = []
    for c in Client.query.filter_by(status="ACTIVE"):
        out.append(assess(c, analysis, use_ai=use_ai, user_id=user_id))
    db.session.commit()
    return out


def run_for_client(client, use_ai=True, user_id=None):
    out = []
    for a in LawAnalysis.query.filter(LawAnalysis.review_status.in_(["APPROVED", "MODIFIED"])):
        if a.law_change.approved_analysis is a:
            out.append(assess(client, a, use_ai=use_ai, user_id=user_id))
    db.session.commit()
    return out


def mark_stale(client):
    """M4-08 고객사 정보/데이터 변경 시 재분석 필요 표시."""
    ImpactAssessment.query.filter_by(client_id=client.id).update({"is_stale": True})


def max_level(levels):
    return max(levels, key=lambda x: LEVEL_ORDER.get(x, 0)) if levels else "NONE"


def days_left(d):
    return (d - date.today()).days if d else None
