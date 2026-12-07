"""M2 AI 기반 법령 분석 및 분류 + AI 문장 생성 공통 모듈.

ANTHROPIC_API_KEY 가 있으면 Claude API를 호출하고, 없거나 실패하면 규칙 기반 분석으로 대체한다.
직원 개인 데이터는 절대 이 모듈로 넘기지 않는다 (집계값·규정 텍스트만).
"""
import json
import re
import time
from datetime import date, datetime

from flask import current_app

from ..extensions import db
from ..models import LawAnalysis, AiCallLog, CATEGORIES, PARAM_CODES, LegalParameter
from ..utils import parse_date

PROMPT_VERSION = "v1.0"

SYSTEM_LAW = (
    "당신은 한국 노동법·세법·사회보험 전문가입니다. 법령 개정 내용을 급여 실무 관점에서 분석합니다. "
    "반드시 지정된 JSON 형식으로만 답하고, 원문에 근거가 없는 수치는 만들지 마세요."
)

LAW_SCHEMA_HINT = {
    "summary": "3~5줄 요약 (문자열)",
    "before_after": [{"article": "제7조 제1항", "before": "변경 전", "after": "변경 후"}],
    "categories": list(CATEGORIES.keys()),
    "impact_level": "HIGH | MEDIUM | LOW",
    "impact_reason": "영향도 근거",
    "effective_date": "YYYY-MM-DD 또는 null",
    "parameters": [{"code": "|".join(PARAM_CODES.keys()), "old": "숫자 문자열 또는 null",
                    "new": "숫자 문자열", "effective_date": "YYYY-MM-DD"}],
    "conditions": {"min_employee_count": "정수 또는 null", "max_employee_count": "정수 또는 null",
                   "industries": ["KSIC 코드 접두어"], "employment_types": ["ALL|정규직|기간제|단시간"]},
    "citations": [{"article": "제7조", "quote": "근거 문구"}],
    "required_actions": ["고객사가 해야 할 조치"],
    "confidence": "0~1 실수",
}


class AIError(Exception):
    pass


def llm_available():
    return bool(current_app.config.get("ANTHROPIC_API_KEY"))


def call_llm(system, prompt, purpose, ref_table=None, ref_id=None, expect_json=True, retries=2):
    """Claude API 호출. JSON 기대 시 파싱 실패하면 최대 retries 회 재요청."""
    import anthropic
    client = anthropic.Anthropic(api_key=current_app.config["ANTHROPIC_API_KEY"], timeout=120)
    model = current_app.config["AI_MODEL"]
    messages = [{"role": "user", "content": prompt}]
    last_err = None
    for attempt in range(retries + 1):
        t0 = time.time()
        log = AiCallLog(purpose=purpose, ref_table=ref_table, ref_id=ref_id, model_name=model,
                        prompt_version=PROMPT_VERSION)
        try:
            resp = client.messages.create(model=model, max_tokens=current_app.config["AI_MAX_TOKENS"],
                                          system=system, messages=messages)
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
            log.input_tokens = resp.usage.input_tokens
            log.output_tokens = resp.usage.output_tokens
            log.latency_ms = int((time.time() - t0) * 1000)
            if not expect_json:
                log.success = True
                db.session.add(log)
                return text
            data = extract_json(text)
            log.success = True
            db.session.add(log)
            return data
        except Exception as e:  # noqa: BLE001
            last_err = e
            log.success = False
            log.error_message = str(e)[:1000]
            log.latency_ms = int((time.time() - t0) * 1000)
            db.session.add(log)
            messages = [{"role": "user", "content": prompt + "\n\n주의: 이전 응답을 JSON으로 해석할 수 없었습니다. "
                                                              "설명 없이 JSON 객체 하나만 출력하세요."}]
    raise AIError(str(last_err))


def extract_json(text):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    else:
        s, e = text.find("{"), text.rfind("}")
        if s >= 0 and e > s:
            text = text[s:e + 1]
    return json.loads(text)


# ---------------- 검증 ----------------
def validate_analysis(d):
    """AI 출력 스키마 검증 및 정규화. 문제가 있으면 ValueError."""
    if not isinstance(d, dict):
        raise ValueError("JSON 객체가 아님")
    if not d.get("summary"):
        raise ValueError("summary 누락")
    cats = [c for c in (d.get("categories") or []) if c in CATEGORIES] or ["ETC"]
    lvl = str(d.get("impact_level", "LOW")).upper()
    if lvl not in ("HIGH", "MEDIUM", "LOW"):
        raise ValueError("impact_level 값 오류")
    params = []
    for p in d.get("parameters") or []:
        if p.get("code") in PARAM_CODES and p.get("new") not in (None, ""):
            try:
                float(str(p["new"]).replace(",", ""))
            except ValueError:
                continue
            params.append({"code": p["code"], "old": _num(p.get("old")), "new": _num(p["new"]),
                           "effective_date": p.get("effective_date")})
    cond = d.get("conditions") or {}
    if not isinstance(cond, dict):
        cond = {}
    return dict(
        summary=str(d["summary"]).strip(),
        before_after=d.get("before_after") if isinstance(d.get("before_after"), list) else [],
        categories=cats, impact_level=lvl, impact_reason=d.get("impact_reason") or "",
        effective_date=parse_date(d.get("effective_date")),
        parameters=params, conditions=cond,
        citations=d.get("citations") if isinstance(d.get("citations"), list) else [],
        required_actions=d.get("required_actions") or [],
        confidence=float(d.get("confidence") or 0.5),
    )


def _num(v):
    if v in (None, "", "null"):
        return None
    return str(v).replace(",", "").strip()


# ---------------- 규칙 기반 분석 (AI 미사용 시) ----------------
KEYWORDS = {
    "WAGE_MIN": ["최저임금"],
    "WAGE_ORDINARY": ["통상임금", "평균임금"],
    "WORK_HOURS": ["연장근로", "야간근로", "휴일근로", "근로시간", "가산"],
    "LEAVE": ["연차", "휴가", "휴일", "육아휴직", "출산전후"],
    "SOCIAL_INS": ["국민연금", "건강보험", "고용보험", "산재보험", "산업재해", "장기요양", "보험료율"],
    "TAX": ["소득세", "비과세", "원천징수", "간이세액", "세액공제"],
    "RETIREMENT": ["퇴직급여", "퇴직금", "퇴직연금"],
    "ALLOWANCE": ["수당", "출산지원금", "복리후생"],
    "EMPLOYMENT": ["기간제", "단시간", "파견", "근로계약"],
    "REPORTING": ["신고", "서식", "제출"],
}

PARAM_PATTERNS = [
    ("MIN_WAGE_HOURLY", r"최저임금[^0-9]{0,40}?(?:시간급\s*)?([0-9]{1,2},?[0-9]{3})\s*원", 1),
    ("NPS_RATE", r"(?:국민)?연금[^0-9]{0,30}?보험료율[^0-9]{0,20}?([0-9]{1,2}(?:\.[0-9]+)?)\s*%", 1),
    ("NHI_RATE", r"건강보험료율[^0-9]{0,20}?([0-9]{1,2}\.[0-9]+)\s*%", 1),
    ("EI_RATE_EMP", r"고용보험[^0-9]{0,30}?근로자[^0-9]{0,20}?([0-9]\.[0-9]+)\s*%", 1),
    ("MEAL_NONTAX_LIMIT", r"식대[^0-9]{0,40}?([0-9]{1,3})\s*만\s*원", 10000),
    ("CHILDCARE_NONTAX_LIMIT", r"보육[^0-9]{0,40}?([0-9]{1,3})\s*만\s*원", 10000),
]

PAYROLL_CATS = {"WAGE_MIN", "WAGE_ORDINARY", "WORK_HOURS", "SOCIAL_INS", "TAX", "RETIREMENT", "ALLOWANCE"}


def current_param(code, on=None):
    on = on or date.today()
    p = (LegalParameter.query.filter(LegalParameter.code == code, LegalParameter.effective_from <= on)
         .order_by(LegalParameter.effective_from.desc()).first())
    return p.value if p else None


def rule_based_analysis(lc):
    text = f"{lc.title or ''}\n{lc.raw_text or ''}\n{lc.diff_text or ''}"
    cats = [c for c, kws in KEYWORDS.items() if any(k in text for k in kws)] or ["ETC"]
    eff = lc.effective_date
    if not eff:
        m = re.search(r"(20[0-9]{2})\s*[년.\-]\s*([0-9]{1,2})\s*[월.\-]\s*([0-9]{1,2})\s*일?\s*부터", text)
        if m:
            eff = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    params = []
    for code, pat, mult in PARAM_PATTERNS:
        m = re.search(pat, text)
        if m:
            val = float(m.group(1).replace(",", "")) * mult
            new = str(int(val)) if mult != 1 or val == int(val) else str(val)
            params.append({"code": code, "old": current_param(code, eff), "new": new,
                           "effective_date": eff.isoformat() if eff else None})
    cond = {}
    m = re.search(r"상시\s*(?:근로자\s*)?([0-9]+)\s*(?:명|인)\s*이상", text)
    if m:
        cond["min_employee_count"] = int(m.group(1))
    m = re.search(r"([0-9]+)\s*(?:명|인)\s*미만", text)
    if m:
        cond["max_employee_count"] = int(m.group(1)) - 1
    cites = []
    for a in dict.fromkeys(re.findall(r"제[0-9]+조(?:의[0-9]+)?", text)):
        cites.append({"article": a, "quote": ""})
        if len(cites) >= 5:
            break
    if params and set(cats) & {"WAGE_MIN", "SOCIAL_INS", "TAX"}:
        lvl = "HIGH"
    elif set(cats) & PAYROLL_CATS:
        lvl = "MEDIUM"
    else:
        lvl = "LOW"
    body = re.sub(r"\s+", " ", (lc.raw_text or lc.title or "")).strip()
    summary = body[:400] + ("…" if len(body) > 400 else "")
    return dict(
        summary=summary or (lc.title or ""), before_after=[], categories=cats, impact_level=lvl,
        impact_reason="[규칙 기반] 키워드·수치 패턴으로 자동 판단했습니다. 검토자가 확인해야 합니다.",
        effective_date=eff, parameters=params, conditions=cond, citations=cites,
        required_actions=[], confidence=0.4,
    )


# ---------------- 법령 분석 실행 ----------------
def analyze_law_change(lc, force_rule=False):
    lc.status = "ANALYZING"
    db.session.flush()
    model_name = "rule-based"
    try:
        if llm_available() and not force_rule:
            src = (lc.raw_text or "")[:60000]
            diff = (lc.diff_text or "")[:30000]
            prompt = (
                f"다음 법령 개정 사항을 분석해 JSON으로 답하세요.\n\n"
                f"[JSON 형식]\n{json.dumps(LAW_SCHEMA_HINT, ensure_ascii=False, indent=1)}\n\n"
                f"[규칙]\n- categories는 위 코드 중 해당하는 것 모두.\n"
                f"- parameters는 급여 계산에 직접 쓰이는 수치가 원문에 명시된 경우에만 넣으세요.\n"
                f"- citations에는 근거 조문과 짧은 인용을 넣으세요.\n\n"
                f"[법령명] {lc.law_name}\n[구분] {lc.change_type}\n[공포일] {lc.promulgation_date}\n"
                f"[시행일] {lc.effective_date}\n[제목] {lc.title}\n\n[본문]\n{src}\n\n[신구조문/개정문]\n{diff}"
            )
            data = call_llm(SYSTEM_LAW, prompt, "LAW_ANALYSIS", "law_changes", lc.id)
            res = validate_analysis(data)
            model_name = current_app.config["AI_MODEL"]
        else:
            res = rule_based_analysis(lc)
    except (AIError, ValueError) as e:
        try:
            res = rule_based_analysis(lc)
            res["impact_reason"] = f"[AI 실패 → 규칙 기반 대체] {e}\n" + res["impact_reason"]
        except Exception:  # noqa: BLE001
            lc.status = "NEEDS_MANUAL"
            db.session.commit()
            return None
    ver = (lc.latest_analysis.version + 1) if lc.latest_analysis else 1
    actions = res.pop("required_actions", [])
    a = LawAnalysis(law_change_id=lc.id, version=ver, model_name=model_name, prompt_version=PROMPT_VERSION, **res)
    if actions:
        a.conditions = dict(a.conditions or {}, required_actions=actions)
    if not a.effective_date:
        a.effective_date = lc.effective_date
    db.session.add(a)
    lc.status = "ANALYZED" if model_name != "rule-based" or res["confidence"] >= 0.4 else "NEEDS_MANUAL"
    db.session.commit()
    return a


# ---------------- 고객사 관련 AI 문장 ----------------
def _client_alias(client):
    return "고객사A" if current_app.config.get("AI_PSEUDONYMIZE_CLIENT") else client.name


def impact_comment(client, analysis, facts):
    """M4-04 정성적 영향 설명. facts: 집계값 dict (개인정보 없음)."""
    if not llm_available():
        return None
    rule = client.current_rule
    prompt = (
        f"아래 법령 개정이 {_client_alias(client)}에 미치는 정성적 영향을 5줄 이내로 설명하고, "
        f"취업규칙/급여규정 개정이 필요한지 판단하세요. 일반 텍스트로 답하세요.\n\n"
        f"[개정 요약] {analysis.summary}\n[분류] {analysis.categories}\n[시행일] {analysis.effective_date}\n"
        f"[고객사] 업종 {client.industry_name or client.industry_code}, 상시근로자 {client.employee_count}명, "
        f"포괄임금제 {'예' if rule and rule.is_inclusive_wage else '아니오'}\n"
        f"[집계] {json.dumps(facts, ensure_ascii=False)}\n"
        f"[급여규정 발췌] {(rule.rule_text or '')[:4000] if rule else ''}"
    )
    try:
        return call_llm(SYSTEM_LAW, prompt, "IMPACT", "clients", client.id, expect_json=False)
    except AIError:
        return None


def response_options(client, assessments, sim_summary=None):
    """M6-01 대응 방안 2~3개 제안. 반환: [{title, description, pros, cons, cost, procedure}]"""
    cats = set()
    for ia in assessments:
        cats.update(ia.analysis.categories or [])
    if llm_available():
        facts = [{"law": ia.analysis.law_change.law_name, "summary": ia.analysis.summary[:500],
                  "impact": ia.impact_level, "affected": ia.affected_count, "actions": ia.required_actions}
                 for ia in assessments]
        prompt = (
            f"{_client_alias(client)}의 법령 개정 대응 방안을 2~3개 제안하세요. JSON으로만 답하세요: "
            '{"options":[{"title":"","description":"","pros":[""],"cons":[""],"cost":"","procedure":[""]}]}\n'
            f"- 취업규칙 불이익 변경 시 근로자 과반 동의 등 절차를 procedure에 포함.\n"
            f"[영향 분석] {json.dumps(facts, ensure_ascii=False)}\n"
            f"[인건비 시뮬레이션 요약] {json.dumps(sim_summary or {}, ensure_ascii=False)}"
        )
        try:
            data = call_llm(SYSTEM_LAW, prompt, "DOC_GEN", "clients", client.id)
            opts = data.get("options") or []
            if opts:
                return opts[:3]
        except AIError:
            pass
    return default_options(cats, sim_summary)


def default_options(cats, sim_summary=None):
    cost = ""
    if sim_summary:
        cost = f"월 인건비 {int(float(sim_summary.get('diff_cost', 0))):,}원 증감 (시뮬레이션 기준)"
    opts = []
    if "WAGE_MIN" in cats:
        opts += [
            {"title": "기본급 인상으로 최저임금 충족", "description": "미달 인원의 기본급을 새 최저임금 이상으로 조정합니다.",
             "pros": ["구조가 단순하고 법 위반 위험이 가장 낮음"], "cons": ["통상임금 상승으로 연장수당·퇴직금 연쇄 증가"],
             "cost": cost, "procedure": ["급여 테이블 수정", "ERP 기본급·최저임금 기준값 변경", "근로자 안내"]},
            {"title": "최저임금 산입 수당 통합", "description": "정기 지급 고정수당을 기본급으로 통합해 산입 범위를 넓힙니다.",
             "pros": ["총액 증가를 최소화"], "cons": ["취업규칙 변경 필요, 불이익 변경이면 근로자 과반 동의 필요"],
             "cost": "통합 범위에 따라 다름", "procedure": ["수당 구조 검토", "취업규칙 변경안 작성", "근로자 의견청취/동의", "고용노동부 신고"]},
        ]
    if "SOCIAL_INS" in cats or "TAX" in cats:
        opts.append({"title": "요율·세액표 기준값 갱신", "description": "ERP의 4대보험 요율과 간이세액표를 시행일에 맞춰 갱신합니다.",
                     "pros": ["추가 비용 없음"], "cons": ["시행월 급여부터 정확히 반영해야 함"],
                     "cost": cost, "procedure": ["ERP 요율 테이블 갱신", "시행월 급여 검증", "근로자 공제액 변경 안내"]})
    if not opts:
        opts = [
            {"title": "규정 정비 및 안내", "description": "개정 내용을 취업규칙·내부 지침에 반영하고 담당자에게 안내합니다.",
             "pros": ["준수 리스크 해소"], "cons": ["규정 개정 절차 필요"], "cost": cost,
             "procedure": ["규정 변경안 작성", "근로자 의견청취", "시행 및 안내"]},
            {"title": "현행 유지 + 모니터링", "description": "직접 영향이 적으면 현행을 유지하고 후속 지침을 모니터링합니다.",
             "pros": ["추가 비용 없음"], "cons": ["후속 고시 시 대응 지연 가능"], "cost": "없음", "procedure": ["모니터링 등록"]},
        ]
    return opts[:3]


def extract_pay_rules(text):
    """M3-04 취업규칙 텍스트에서 급여 규정·임금 항목 추출 (AI 필요)."""
    if not llm_available():
        raise AIError("AI 키가 설정되지 않아 자동 추출을 사용할 수 없습니다.")
    prompt = (
        "다음 취업규칙/급여규정에서 급여 설정을 추출해 JSON으로만 답하세요:\n"
        '{"pay_day":25,"pay_period":"","wage_type":"MONTHLY|HOURLY|ANNUAL","weekly_hours":40,'
        '"monthly_base_hours":209,"is_inclusive_wage":false,"shift_type":"",'
        '"wage_items":[{"code":"영문대문자","name":"","is_fixed":true,"in_ordinary_wage":true,'
        '"in_min_wage":true,"taxable":true,"nontax_type":"MEAL|CHILDCARE|null","is_base":false}]}\n\n'
        + text[:60000]
    )
    return call_llm(SYSTEM_LAW, prompt, "RULE_EXTRACT")


def apply_analysis_parameters(analysis):
    """승인된 분석의 정량 파라미터를 legal_parameters 에 반영."""
    n = 0
    for p in analysis.parameters or []:
        eff = parse_date(p.get("effective_date")) or analysis.effective_date
        if not eff or p.get("new") in (None, ""):
            continue
        row = LegalParameter.query.filter_by(code=p["code"], effective_from=eff).first()
        if row:
            row.value, row.law_analysis_id = str(p["new"]), analysis.id
        else:
            db.session.add(LegalParameter(code=p["code"], value=str(p["new"]), effective_from=eff,
                                          law_analysis_id=analysis.id,
                                          note=f"{analysis.law_change.law_name} 분석 승인 반영"))
        n += 1
    return n


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M")
