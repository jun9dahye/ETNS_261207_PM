"""M6 대응 방안 및 문서 자동 생성 (DOCX / XLSX / 인쇄용 HTML → PDF 저장)."""
import os
import re
from datetime import date
from decimal import Decimal

from flask import current_app
from jinja2 import Environment, BaseLoader
from markupsafe import escape

from .payroll import RESULT_KEYS
from ..models import PARAM_CODES, CATEGORIES, IMPACT_LABELS

DISCLAIMER = "※ 본 문서는 참고용이며 최종 판단은 전문가 검토를 거쳐야 합니다."

_env = Environment(loader=BaseLoader(), trim_blocks=True, lstrip_blocks=True)
_env.filters["won"] = lambda v: f"{int(Decimal(str(v or 0))):,}"
_env.filters["cat"] = lambda cs: ", ".join(CATEGORIES.get(c, c) for c in (cs or []))
_env.filters["lvl"] = lambda v: IMPACT_LABELS.get(v, v or "-")
_env.filters["pname"] = lambda c: PARAM_CODES.get(c, (c,))[0]

# 문서 템플릿 본문 (간이 마크업: # 제목, ## 소제목, - 목록, | 표 |)
DEFAULT_TEMPLATES = {
    "DOC_NOTICE": ("법령 개정 안내문", "고객사 인사담당자", """# {{ law.law_name }} 개정 안내
수신: {{ client.name }} 인사담당자 귀하
작성일: {{ today }}

## 1. 개정 개요
- 법령: {{ law.law_name }} ({{ law.change_type or '-' }})
- 공포일: {{ law.promulgation_date or '-' }} / 시행일: {{ analysis.effective_date or law.effective_date or '-' }}
- 분류: {{ analysis.categories | cat }}

## 2. 주요 내용
{{ analysis.summary }}
{% if analysis.parameters %}

## 3. 변경 수치
| 항목 | 변경 전 | 변경 후 | 시행일 |
{% for p in analysis.parameters %}
| {{ p.code | pname }} | {{ p.old or '-' }} | {{ p.new }} | {{ p.effective_date or '-' }} |
{% endfor %}
{% endif %}

## 귀사 영향 요약
{% if impact %}
- 영향도: {{ impact.impact_level | lvl }} / 영향 인원: {{ impact.affected_count }}명 (전체 {{ impact.total_count }}명)
{% for r in impact.reasons %}
- {{ r }}
{% endfor %}
{% else %}
- 영향 분석 결과가 아직 없습니다.
{% endif %}

## 요청 사항
{% for a in (impact.required_actions if impact else []) %}
- {{ a }}
{% else %}
- 별도 조치 사항 없음
{% endfor %}
"""),
    "DOC_IMPACT": ("영향 분석 보고서", "고객사 경영진", """# {{ client.name }} 법령 개정 영향 분석 보고서
작성일: {{ today }}

## 1. 대상 법령
- {{ law.law_name }} / 시행일 {{ analysis.effective_date or '-' }}
- 분류: {{ analysis.categories | cat }} / 법령 영향도: {{ analysis.impact_level | lvl }}

## 2. 개정 요약
{{ analysis.summary }}

## 3. 귀사 영향 판단
{% if impact %}
| 구분 | 내용 |
| 적용 여부 | {{ {'APPLICABLE':'해당','NOT_APPLICABLE':'비해당','NEEDS_REVIEW':'판단필요'}.get(impact.applicability, '-') }} |
| 영향도 | {{ impact.impact_level | lvl }} |
| 영향 인원 | {{ impact.affected_count }}명 / 전체 {{ impact.total_count }}명 |
| 관련 임금 항목 | {{ (impact.affected_items or []) | join(', ') or '-' }} |
| 조치 기한 | {{ impact.due_date or '-' }} |

판단 근거:
{% for r in impact.reasons %}
- {{ r }}
{% endfor %}
{% if impact.ai_comment %}

AI 의견:
{{ impact.ai_comment }}
{% endif %}
{% endif %}
{% if sim %}

## 4. 인건비 영향 (시뮬레이션)
| 구분 | 변경 전 | 변경 후 | 증감 |
| 월 인건비 | {{ sim.before.employer_cost | won }} | {{ sim.after.employer_cost | won }} | {{ sim.diff_cost | won }} |
| 연간 증감 |  |  | {{ sim.diff_cost_annual | won }} |
{% endif %}

## 5. 대응 방안
{% for o in options %}
### 방안 {{ loop.index }}. {{ o.title }}
{{ o.description }}
- 장점: {{ (o.pros or []) | join(', ') }}
- 단점: {{ (o.cons or []) | join(', ') }}
- 예상 비용: {{ o.cost or '-' }}
- 절차: {{ (o.procedure or []) | join(' → ') }}
{% endfor %}
"""),
    "DOC_SIM": ("인건비 시뮬레이션 보고서", "고객사 경영진/재무", """# {{ client.name }} 인건비 시뮬레이션 보고서
작성일: {{ today }}
{% if sim %}
- 시뮬레이션: {{ simulation.name }} / 기준월 {{ simulation.snapshot.base_month }} / 대상 {{ sim.headcount }}명
- 비교 기준일: {{ sim.before_date }} → {{ sim.after_date }}
- 최저임금 미달 인원: 조정 전 {{ sim.violations_before }}명, 조정 대상 {{ sim.adjusted_count }}명

## 1. 총괄
| 항목 | 변경 전 | 변경 후 | 증감 |
{% for k, label in keys %}
| {{ label }} | {{ sim.before[k] | won }} | {{ sim.after[k] | won }} | {{ (sim.after[k]|float - sim.before[k]|float) | won }} |
{% endfor %}

- 월 인건비 증감: {{ sim.diff_cost | won }}원 ({{ sim.diff_pct }}%)
- 연간 인건비 증감: {{ sim.diff_cost_annual | won }}원

## 2. 부서별 월 인건비
| 부서 | 변경 전 | 변경 후 | 증감 |
{% for d, v in sim.by_department.items() %}
| {{ d }} | {{ v.before | won }} | {{ v.after | won }} | {{ v.diff | won }} |
{% endfor %}

## 3. 적용 파라미터
| 항목 | 변경 전 | 변경 후 |
{% for k, v in sim.params_after.items() %}
{% if v != sim.params_before.get(k) %}
| {{ k | pname }} | {{ sim.params_before.get(k) }} | {{ v }} |
{% endif %}
{% endfor %}

※ 근로소득세는 간이세액표 근사치입니다.
{% else %}
시뮬레이션 결과가 선택되지 않았습니다.
{% endif %}
"""),
    "DOC_RULE_DIFF": ("취업규칙 개정안 신구대조표", "고객사 인사담당자", """# {{ client.name }} 취업규칙(급여규정) 개정안 신구대조표
작성일: {{ today }} / 근거: {{ law.law_name }} (시행 {{ analysis.effective_date or '-' }})

## 1. 신구대조
| 조문 | 현행 | 개정안 |
{% for b in analysis.before_after %}
| {{ b.article }} | {{ b.before }} | {{ b.after }} |
{% else %}
| (작성 필요) | 현행 규정 문구 | 개정 문구 |
{% endfor %}

## 2. 개정 절차 안내
- 근로자에게 불리한 변경이면 근로자 과반수(또는 과반수 노조)의 동의가 필요합니다.
- 불리하지 않은 변경은 근로자 과반수 의견 청취로 충분합니다.
- 상시 10명 이상 사업장은 변경 취업규칙을 관할 고용노동지청에 신고해야 합니다.
"""),
    "DOC_CHECKLIST": ("ERP 급여 설정 변경 체크리스트", "고객사 ERP 담당자", """# ERP 급여 설정 변경 체크리스트
고객사: {{ client.name }} / ERP: {{ erp.erp_vendor if erp else '-' }} {{ erp.erp_version if erp else '' }}
근거 법령: {{ law.law_name }} (시행 {{ analysis.effective_date or '-' }})

## 1. 기준값 변경
{% for p in analysis.parameters %}
- [ ] {{ p.code | pname }}: {{ p.old or '-' }} → {{ p.new }} (적용일 {{ p.effective_date or '-' }})
{% else %}
- [ ] 변경 수치 없음 (규정·설정 점검만 필요)
{% endfor %}

## 2. 점검 항목
{% for a in (impact.required_actions if impact else []) %}
- [ ] {{ a }}
{% endfor %}
- [ ] 시행월 급여 테스트 계산 및 전월 대비 검증
- [ ] 변경 내역 백업 및 변경 이력 기록
"""),
    "DOC_EMP_NOTICE": ("근로자 안내문", "고객사 직원", """# 임직원 안내: {{ law.law_name }} 개정에 따른 급여 변경
{{ client.name }} 임직원 여러분께

{{ analysis.effective_date or '시행일' }}부터 {{ law.law_name }} 개정 사항이 시행됩니다.

## 주요 내용
{{ analysis.summary }}

## 급여 반영
{% for p in analysis.parameters %}
- {{ p.code | pname }}: {{ p.old or '-' }} → {{ p.new }}
{% else %}
- 개정 내용에 따라 관련 규정이 정비됩니다.
{% endfor %}

문의: 인사팀
"""),
}


def render_content(template_body, ctx):
    ctx = dict(ctx, today=date.today().isoformat(), keys=RESULT_KEYS)
    body = _env.from_string(template_body).render(**ctx).strip()
    return body + "\n\n" + DISCLAIMER


# ---------------- 마크업 → HTML ----------------
def content_to_html(text):
    out, in_table, in_list = [], False, False
    for line in text.splitlines():
        s = line.rstrip()
        if not s.startswith("|") and in_table:
            out.append("</tbody></table>")
            in_table = False
        if not s.startswith("- ") and in_list:
            out.append("</ul>")
            in_list = False
        if s.startswith("### "):
            out.append(f"<h4>{escape(s[4:])}</h4>")
        elif s.startswith("## "):
            out.append(f"<h3>{escape(s[3:])}</h3>")
        elif s.startswith("# "):
            out.append(f"<h2>{escape(s[2:])}</h2>")
        elif s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if not in_table:
                out.append('<table class="table table-sm table-bordered"><thead><tr>'
                           + "".join(f"<th>{escape(c)}</th>" for c in cells) + "</tr></thead><tbody>")
                in_table = True
            else:
                out.append("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in cells) + "</tr>")
        elif s.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{escape(s[2:])}</li>")
        elif s:
            out.append(f"<p>{escape(s)}</p>")
    if in_table:
        out.append("</tbody></table>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


# ---------------- DOCX ----------------
def build_docx(doc, path):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    d = Document()
    st = d.styles["Normal"]
    st.font.name = "맑은 고딕"
    st.font.size = Pt(10)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    if doc.status not in ("APPROVED", "SENT"):
        hp = d.sections[0].header.paragraphs[0]
        run = hp.add_run("[초안] 검토 전 문서 - 외부 배포 금지")
        run.font.color.rgb = RGBColor(0xC0, 0x00, 0x00)
        run.bold = True
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    table_rows = []

    def flush_table():
        if not table_rows:
            return
        cols = max(len(r) for r in table_rows)
        t = d.add_table(rows=len(table_rows), cols=cols)
        t.style = "Table Grid"
        for i, r in enumerate(table_rows):
            for j in range(cols):
                t.cell(i, j).text = r[j] if j < len(r) else ""
                if i == 0:
                    for p in t.cell(i, j).paragraphs:
                        for rn in p.runs:
                            rn.bold = True
        table_rows.clear()

    for line in (doc.content or "").splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            table_rows.append([c.strip() for c in s.strip("|").split("|")])
            continue
        flush_table()
        if s.startswith("### "):
            d.add_heading(s[4:], level=3)
        elif s.startswith("## "):
            d.add_heading(s[3:], level=2)
        elif s.startswith("# "):
            d.add_heading(s[2:], level=1)
        elif s.startswith("- "):
            d.add_paragraph(s[2:], style="List Bullet")
        elif s:
            d.add_paragraph(s)
    flush_table()
    d.save(path)
    return path


# ---------------- XLSX ----------------
def build_sim_xlsx(sim, path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "총괄"
    s = sim.summary or {}
    bold = Font(bold=True)
    fill = PatternFill("solid", fgColor="DDE7F5")
    ws.append([f"{sim.client.name} 인건비 시뮬레이션 - {sim.name}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"기준월 {sim.snapshot.base_month}, 인원 {s.get('headcount')}명, 비교 {s.get('before_date')} → {s.get('after_date')}"])
    ws.append([])
    ws.append(["항목", "변경 전", "변경 후", "증감"])
    for c in ws[4]:
        c.font, c.fill = bold, fill
    for k, label in RESULT_KEYS:
        b, a = Decimal(s["before"].get(k, "0")), Decimal(s["after"].get(k, "0"))
        ws.append([label, int(b), int(a), int(a - b)])
    ws.append([])
    ws.append(["연간 인건비 증감", "", "", int(Decimal(s.get("diff_cost_annual", "0")))])

    ws2 = wb.create_sheet("부서별")
    ws2.append(["부서", "변경 전", "변경 후", "증감"])
    for k, v in (s.get("by_department") or {}).items():
        ws2.append([k, int(Decimal(v["before"])), int(Decimal(v["after"])), int(Decimal(v["diff"]))])

    ws3 = wb.create_sheet("직원별")
    keys = ["gross", "taxable", "deductions", "net_pay", "er_insurance", "employer_cost"]
    hdr = ["사번", "부서", "직급", "시급환산(전)", "시급환산(후)", "최저임금 조정액"]
    for k in keys:
        lbl = dict(RESULT_KEYS)[k]
        hdr += [f"{lbl}(전)", f"{lbl}(후)"]
    hdr.append("인건비 증감")
    ws3.append(hdr)
    for r in sim.results:
        b, a = r.before_json, r.after_json
        row = [r.emp_key, r.department, r.job_grade, float(b["hourly_min"]), float(a["hourly_min"]),
               int(Decimal(a["min_wage_adjust"]))]
        for k in keys:
            row += [int(Decimal(b[k])), int(Decimal(a[k]))]
        row.append(int(Decimal(r.diff_total)))
        ws3.append(row)
    ws4 = wb.create_sheet("파라미터")
    ws4.append(["코드", "항목", "변경 전", "변경 후"])
    for k, v in (s.get("params_after") or {}).items():
        ws4.append([k, PARAM_CODES.get(k, (k,))[0], s["params_before"].get(k), v])
    for w in wb.worksheets:
        for col in w.columns:
            w.column_dimensions[col[0].column_letter].width = 16
    wb.save(path)
    return path


def doc_dir():
    p = os.path.join(current_app.config["STORAGE_DIR"], "docs")
    os.makedirs(p, exist_ok=True)
    return p


def safe_name(s):
    return re.sub(r"[^\w가-힣.-]+", "_", s)[:80]
