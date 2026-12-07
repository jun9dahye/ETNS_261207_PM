# 개발요청서 (PRD)
# 법령 개정 기반 고객사 급여 영향 분석 시스템 (가칭: **PayLaw Radar**)

| 항목 | 내용 |
|---|---|
| 문서 버전 | v1.0 |
| 작성일 | 2026-12-07 |
| 기술 스택 | Python 3.11+ / Flask 3.x / SQLite 3 |
| 문서 상태 | 초안 (검토 요청) |

---

## 1. 개요

### 1.1 배경
급여 아웃소싱·HR 컨설팅 업무에서는 근로기준법, 최저임금법, 소득세법, 4대보험 관련 법령, 고시·지침 등이 수시로 개정된다. 현재는 담당자가 개정 사항을 직접 찾아보고, 고객사별 급여 규정과 비교하고, 영향을 엑셀로 계산하고, 안내 문서를 따로 작성한다. 이 과정은 다음과 같은 문제가 있다.

- 개정 사항을 **놓치거나 늦게 인지**함
- 고객사마다 급여 체계가 달라 **영향 분석에 시간이 많이 듦**
- 담당자 역량에 따라 **분석 품질이 다름**
- 대응 조치의 **진행 상황을 추적하기 어려움**

### 1.2 목적
법령 개정 수집 → AI 분석·분류 → 고객사별 영향 판단 → 인건비 시뮬레이션 → 대응 문서 생성 → 조치 이력 관리까지 **한 시스템에서 처리**한다.

### 1.3 목표 (KPI)
| 지표 | 현재(추정) | 목표 |
|---|---|---|
| 개정 법령 인지까지 걸리는 시간 | 수일 ~ 수주 | 수집 주기 내 (1일 이내) |
| 고객사 1곳 영향 분석 시간 | 2~4시간 | 10분 이내 |
| 대응 안내문 작성 시간 | 1~2시간 | 5분 이내 (검토 시간 제외) |
| 조치 누락 건수 | 파악 불가 | 0건 (대시보드에서 추적) |

---

## 2. 사용자 및 권한

| 역할 | 설명 | 주요 권한 |
|---|---|---|
| 관리자 (ADMIN) | 시스템 운영자 | 사용자·수집원·AI 설정 관리, 전체 데이터 접근 |
| 컨설턴트 (CONSULTANT) | 고객사 담당자 | 담당 고객사 등록·수정, 영향 분석, 시뮬레이션, 문서 생성, 조치 관리 |
| 검토자 (REVIEWER) | 법무/노무 전문가 | AI 분석 결과 검토·승인·수정 |
| 조회자 (VIEWER) | 경영진, 고객사 담당자 등 | 대시보드·보고서 조회만 가능 |

- 컨설턴트는 **본인에게 배정된 고객사만** 접근한다.
- 모든 수정 작업은 감사 로그(audit_logs)에 남긴다.

---

## 3. 범위

### 3.1 포함 (In Scope)
1. 법령 개정사항 자동 수집
2. AI 기반 법령 분석 및 분류
3. 고객사별 급여 규정 및 ERP 정보 등록
4. 고객사별 법령 영향 분석
5. 급여 및 인건비 영향 시뮬레이션
6. 고객사별 대응 방안 및 문서 자동 생성
7. 대시보드 및 조치 현황 관리

### 3.2 제외 (Out of Scope, 1차)
- ERP 시스템에 직접 값을 쓰는 양방향 연동 (1차는 **읽기/파일 업로드**만)
- 실제 급여 계산·지급 처리 (본 시스템은 **영향 분석·시뮬레이션** 용도)
- 모바일 앱 (반응형 웹으로 대응)
- 법률 자문 효력 (AI 결과는 참고용이며 검토자 승인을 거쳐야 함)

---

## 4. 시스템 구성

### 4.1 기술 스택
| 구분 | 선택 | 비고 |
|---|---|---|
| 언어 | Python 3.11+ | |
| 웹 프레임워크 | Flask 3.x | Blueprint로 모듈 분리 |
| DB | SQLite 3 | WAL 모드 사용, 추후 PostgreSQL 이전 고려해 SQLAlchemy 사용 |
| ORM / 마이그레이션 | Flask-SQLAlchemy, Flask-Migrate(Alembic) | |
| 인증 | Flask-Login + Werkzeug 비밀번호 해시 | |
| 폼/검증 | Flask-WTF (CSRF 보호 포함) | |
| 스케줄러 | APScheduler | 법령 수집 정기 실행 |
| 수집 | requests, BeautifulSoup4, feedparser | |
| AI | LLM API (예: Anthropic Claude API) | 모델명은 설정 파일로 관리 |
| 문서 생성 | python-docx, openpyxl, WeasyPrint 또는 xhtml2pdf | DOCX / XLSX / PDF |
| 화면 | Jinja2 + Bootstrap 5 + Chart.js | |
| 엑셀 업로드 | pandas, openpyxl | ERP 데이터 import |
| 테스트 | pytest, pytest-flask | |

### 4.2 아키텍처 개요

```
[외부 소스]                [Flask App]                              [저장소]
 국가법령정보센터 API ─┐
 입법예고/관보        ─┼─> Collector(APScheduler) ─> law_changes ─┐
 고용노동부 보도자료  ─┘                                            │
                                                                    ▼
                           AI Analyzer ──(LLM API)──> law_analyses  SQLite
                                                                    │  (app.db)
 [사용자 입력/엑셀/ERP] ─> Client Registry ─> clients, pay_rules,   │
                                             erp_profiles, employees│
                                                                    ▼
                           Impact Engine ──> impact_assessments
                           Simulator     ──> simulations, sim_results
                           Doc Generator ──> generated_documents ──> /storage/docs
                           Action Tracker──> action_items
                           Dashboard (조회)
```

### 4.3 디렉터리 구조 (제안)

```
paylaw_radar/
├─ app/
│  ├─ __init__.py            # create_app()
│  ├─ config.py
│  ├─ extensions.py          # db, login_manager, scheduler
│  ├─ models/                # SQLAlchemy 모델
│  ├─ collectors/            # 수집기 (소스별 클래스)
│  │   ├─ base.py
│  │   ├─ law_go_kr.py
│  │   ├─ moel_press.py
│  │   └─ lawmaking.py
│  ├─ ai/
│  │   ├─ client.py          # LLM 호출 래퍼 (재시도, 타임아웃, 비용 기록)
│  │   ├─ prompts/           # 프롬프트 템플릿 (.j2)
│  │   └─ schemas.py         # AI 출력 JSON 스키마
│  ├─ services/
│  │   ├─ impact_engine.py
│  │   ├─ simulator.py
│  │   └─ doc_generator.py
│  ├─ blueprints/
│  │   ├─ auth/  laws/  clients/  impacts/
│  │   ├─ simulations/  documents/  actions/  dashboard/  admin/
│  │   └─ api/               # JSON REST API
│  ├─ templates/
│  └─ static/
├─ doc_templates/            # DOCX/HTML 문서 템플릿
├─ storage/                  # 생성 문서, 업로드 파일
├─ migrations/
├─ tests/
├─ .env.example
├─ requirements.txt
└─ run.py
```

---

## 5. 기능 요구사항

> 우선순위: **P0** = 1차 필수, **P1** = 1차 권장, **P2** = 2차

### 5.1 [M1] 법령 개정사항 자동 수집

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M1-01 | 국가법령정보센터 Open API(law.go.kr)에서 지정 법령의 개정 이력·시행일·개정문·신구조문 대비표를 수집한다. | P0 |
| M1-02 | 수집 대상 법령 목록을 관리자가 등록/수정한다. 기본값: 근로기준법, 최저임금법, 소득세법(시행령·시행규칙), 국민연금법, 국민건강보험법, 고용보험법, 산업재해보상보험법, 근로자퇴직급여 보장법, 남녀고용평등법, 기간제법 등 | P0 |
| M1-03 | 입법예고(국민참여입법센터), 고용노동부·보건복지부 보도자료, 고시(최저임금 고시, 4대보험 요율 고시)를 RSS/웹에서 수집한다. | P1 |
| M1-04 | APScheduler로 정기 수집한다 (기본: 매일 06:00). 관리자가 화면에서 수동 실행할 수 있다. | P0 |
| M1-05 | 같은 개정 건은 중복 저장하지 않는다 (법령ID + 공포번호 + 시행일, 또는 원문 해시 기준). | P0 |
| M1-06 | 수집 결과(성공/실패/신규 건수/오류 메시지)를 collection_runs에 남긴다. 연속 3회 실패하면 관리자에게 알린다. | P0 |
| M1-07 | 원문(HTML/텍스트)과 첨부파일 링크를 저장하고, 화면에서 원문을 볼 수 있다. | P0 |
| M1-08 | 사용자가 URL이나 텍스트를 붙여 넣어 개정 사항을 수동 등록할 수 있다. | P1 |
| M1-09 | 신규 수집 건은 자동으로 AI 분석 대기열(M2)에 넣는다. | P0 |

**수집 상태 흐름**: `NEW → ANALYZING → ANALYZED → REVIEWED(승인) / REJECTED(해당 없음)`

### 5.2 [M2] AI 기반 법령 분석 및 분류

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M2-01 | 개정 건마다 LLM으로 **요약**(3~5줄), **변경 전/후 핵심 비교**, **시행일**, **적용 대상**을 만든다. | P0 |
| M2-02 | 아래 분류 체계로 **카테고리(복수 선택)**를 지정한다. | P0 |
| M2-03 | **영향도**(상/중/하)와 그 근거를 만든다. | P0 |
| M2-04 | 급여 계산에 영향을 주는 **정량 파라미터**를 구조화된 JSON으로 뽑는다. 예: `{"param":"MIN_WAGE_HOURLY","old":10030,"new":10320,"effective_date":"2026-01-01"}` | P0 |
| M2-05 | **적용 조건**을 구조화해서 뽑는다 (사업장 규모, 업종, 고용형태, 근로자 연령 등). M4 영향 판단의 규칙으로 쓴다. | P0 |
| M2-06 | AI 출력은 JSON 스키마로 검증하고, 검증에 실패하면 최대 2회 다시 요청한다. 그래도 실패하면 `NEEDS_MANUAL` 상태로 둔다. | P0 |
| M2-07 | 검토자가 AI 결과를 수정·승인한다. 승인된 결과만 M4 이후 단계에서 쓴다. 수정 전/후 내용은 이력으로 남긴다. | P0 |
| M2-08 | AI가 만든 결과에는 출처 조문(조·항·호)을 함께 표시해서 사람이 원문과 대조할 수 있게 한다. | P0 |
| M2-09 | 사용한 모델명, 프롬프트 버전, 토큰 사용량, 비용, 응답 시간을 저장한다. | P1 |
| M2-10 | 법령 키워드 검색과 카테고리·영향도·시행일 필터를 제공한다. | P0 |

**분류 체계 (category 코드)**

| 코드 | 이름 | 예시 |
|---|---|---|
| WAGE_MIN | 최저임금 | 최저임금 고시 |
| WAGE_ORDINARY | 통상임금·평균임금 | 통상임금 범위 변경 |
| WORK_HOURS | 근로시간·연장/야간/휴일근로 | 가산율, 주 52시간 |
| LEAVE | 휴가·휴일 | 연차, 대체공휴일, 육아휴직 |
| SOCIAL_INS | 4대보험 | 요율, 상·하한액 |
| TAX | 소득세·비과세 | 간이세액표, 식대 비과세 한도 |
| RETIREMENT | 퇴직급여 | DB/DC, 퇴직금 산정 |
| ALLOWANCE | 수당·복리후생 | 출산지원금, 육아수당 |
| EMPLOYMENT | 고용형태·계약 | 기간제, 단시간 |
| REPORTING | 신고·서식·제출 의무 | 원천징수 신고 서식 |
| ETC | 기타 | |

**정량 파라미터 코드 (초기 목록, 관리자 화면에서 추가 가능)**

| 코드 | 설명 | 단위 |
|---|---|---|
| MIN_WAGE_HOURLY | 최저시급 | 원 |
| NPS_RATE / NPS_CAP_UPPER / NPS_CAP_LOWER | 국민연금 요율 / 기준소득월액 상·하한 | % / 원 |
| NHI_RATE / LTC_RATE | 건강보험 / 장기요양보험 요율 | % |
| EI_RATE_EMP / EI_RATE_ER | 고용보험 근로자 / 사업주 요율 | % |
| IACI_RATE | 산재보험 요율(업종별) | % |
| OT_PREMIUM / NIGHT_PREMIUM / HOLIDAY_PREMIUM | 연장·야간·휴일 가산율 | % |
| MEAL_NONTAX_LIMIT | 식대 비과세 한도 | 원/월 |
| CHILDCARE_NONTAX_LIMIT | 보육수당 비과세 한도 | 원/월 |

### 5.3 [M3] 고객사별 급여 규정 및 ERP 정보 등록

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M3-01 | 고객사 기본정보를 등록한다: 회사명, 사업자번호, 업종(표준산업분류), 상시근로자 수, 사업장 소재지, 담당 컨설턴트, 계약 상태 | P0 |
| M3-02 | 급여 규정을 등록한다: 급여 지급일, 임금 산정 기간, 임금 형태(월급/시급/연봉), 소정근로시간, 포괄임금제 여부, 교대제 여부 | P0 |
| M3-03 | 임금 항목(수당) 마스터를 등록한다: 항목명, 고정/변동, 통상임금 포함 여부, 최저임금 산입 여부, 과세/비과세, 지급 조건 | P0 |
| M3-04 | 취업규칙·급여규정 원문(PDF/DOCX/HWP 변환 텍스트)을 업로드하면 AI가 주요 조항을 뽑아 M3-02, M3-03 입력을 미리 채운다 (사용자 확인 필수). | P1 |
| M3-05 | ERP 정보를 등록한다: ERP 종류(더존 iCUBE/Smart A, SAP, 영림원, 자체개발 등), 버전, 급여 모듈 담당자, 데이터 연동 방식(엑셀/CSV/API) | P0 |
| M3-06 | 직원 급여 데이터를 엑셀/CSV로 업로드한다. 컬럼 매핑 템플릿을 ERP별로 저장해 다시 쓸 수 있다. 개인 식별 정보는 **사번 또는 가명 ID**로만 저장한다. | P0 |
| M3-07 | 업로드한 데이터를 검증한다 (필수 컬럼, 숫자 형식, 음수, 중복 사번). 오류 행을 보여주고 정상 행만 반영할지 선택하게 한다. | P0 |
| M3-08 | 급여 규정과 직원 데이터는 **기준월 스냅샷**으로 버전을 관리한다 (시뮬레이션 재현성 확보). | P1 |
| M3-09 | 고객사 목록에서 검색·필터(업종, 규모, 담당자)를 제공한다. | P0 |

### 5.4 [M4] 고객사별 법령 영향 분석

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M4-01 | 승인된 법령 분석 결과(M2)가 생기면 모든 활성 고객사를 대상으로 영향 여부를 자동 판단한다. | P0 |
| M4-02 | **1단계 규칙 판단**: M2-05 적용 조건(규모, 업종 등)을 고객사 정보와 비교해 `해당 / 비해당 / 판단필요`로 나눈다. | P0 |
| M4-03 | **2단계 데이터 판단**: 정량 파라미터가 있으면 직원 데이터와 비교해 영향받는 인원 수를 계산한다. 예: 새 최저시급보다 시급 환산액이 낮은 직원 수 | P0 |
| M4-04 | **3단계 AI 판단**(선택): 규정 원문과 개정 내용을 LLM에 넘겨 정성적 영향(취업규칙 개정 필요 여부 등)을 설명하게 한다. | P1 |
| M4-05 | 결과로 영향도(상/중/하/없음), 영향 인원, 관련 임금 항목, 필요 조치, 조치 기한(시행일 기준)을 저장한다. | P0 |
| M4-06 | 고객사 × 법령 매트릭스 화면을 제공한다 (행: 고객사, 열: 개정 법령, 셀: 영향도 색상). | P0 |
| M4-07 | 컨설턴트가 판단 결과를 직접 수정할 수 있고 사유를 남긴다. | P0 |
| M4-08 | 고객사 정보나 직원 데이터가 바뀌면 관련 영향 분석을 "재분석 필요"로 표시한다. | P1 |

**최저임금 위반 판단 예시 로직**
```
월 환산 기준시간 = (주 소정근로시간 + 주휴시간) × 365 / 7 / 12   # 주40시간이면 209시간
최저임금 산입 임금 = Σ(최저임금 산입 대상 항목)
시급 환산액 = 최저임금 산입 임금 / 월 환산 기준시간
if 시급 환산액 < 새 최저시급: 영향 대상
```

### 5.5 [M5] 급여 및 인건비 영향 시뮬레이션

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M5-01 | 고객사, 기준월 스냅샷, 적용할 법령 개정(복수 선택)을 고르면 **개정 전/후** 급여를 계산한다. | P0 |
| M5-02 | 계산 항목: 기본급 조정액, 통상시급, 연장·야간·휴일 수당, 4대보험(근로자/사업주 부담), 근로소득세·지방소득세(간이세액표), 퇴직급여 충당액 | P0 |
| M5-03 | 결과를 직원별, 부서별, 직급별, 고객사 전체로 집계한다. **월간·연간 인건비 증감액과 증감률**을 보여준다. | P0 |
| M5-04 | 시나리오 비교: 대응 방안별(예: 기본급 인상 vs 수당 통합 vs 고정OT 조정)로 여러 시나리오를 만들어 비교한다. | P1 |
| M5-05 | 사용자가 파라미터 값을 바꿔 가정 분석(What-if)을 할 수 있다 (예: 최저임금 인상률 3% / 5% / 7%). | P1 |
| M5-06 | 계산식과 사용한 파라미터 값을 결과와 함께 저장해 나중에 같은 결과를 다시 만들 수 있게 한다. | P0 |
| M5-07 | 결과를 차트(증감 막대, 항목별 비중)와 표로 보여주고 엑셀로 내려받을 수 있다. | P0 |
| M5-08 | 계산 엔진은 순수 Python 함수로 만들고 단위 테스트 커버리지 90% 이상을 확보한다. 금액은 `Decimal`로 계산하고 원 단위 절사 규칙을 설정할 수 있게 한다. | P0 |
| M5-09 | 직원 1,000명 기준 시뮬레이션 1회가 10초 안에 끝나야 한다. 오래 걸리면 백그라운드 작업으로 돌리고 진행률을 보여준다. | P1 |

**주요 계산식 (예시, 파라미터는 DB에서 조회)**
```
통상시급 = 통상임금 합계 / 월 소정근로시간(예: 209)
연장수당 = 통상시급 × 연장시간 × (1 + OT_PREMIUM)
국민연금(근로자) = clamp(기준소득월액, 하한, 상한) × NPS_RATE / 2
건강보험(근로자) = 보수월액 × NHI_RATE / 2
장기요양(근로자) = 건강보험료 × LTC_RATE / NHI_RATE    # 고시 기준에 맞게 설정
고용보험(근로자) = 보수월액 × EI_RATE_EMP
사업주 부담 = 연금·건강·장기요양 사업주분 + 고용보험(사업주, 규모별) + 산재보험
월 인건비 = 총지급액 + 사업주 부담 4대보험 + 퇴직급여 충당액(총지급액/12 근사)
```
> 실제 요율·상하한·절사 규칙은 고시 기준으로 parameter 테이블에 연도별로 관리한다. 코드에 하드코딩하지 않는다.

### 5.6 [M6] 고객사별 대응 방안 및 문서 자동 생성

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M6-01 | 영향 분석(M4)과 시뮬레이션(M5) 결과를 바탕으로 AI가 **대응 방안 2~3개**를 제안한다. 각 방안에는 장단점, 예상 비용(M5 결과 연결), 필요한 절차(취업규칙 변경 시 근로자 과반 동의 등)를 포함한다. | P0 |
| M6-02 | 문서 유형별 템플릿을 관리한다. | P0 |
| M6-03 | 템플릿 + 고객사 데이터 + AI 문장을 합쳐 문서를 만든다. 형식: DOCX(편집용), PDF(배포용), XLSX(수치 상세) | P0 |
| M6-04 | 생성된 문서는 `초안 → 검토중 → 승인 → 발송완료` 상태로 관리하고, 승인 전에는 "초안" 워터마크를 넣는다. | P0 |
| M6-05 | 문서 버전 이력을 남기고, 웹 화면에서 본문을 수정한 뒤 다시 생성할 수 있다. | P1 |
| M6-06 | 같은 개정 건에 대해 여러 고객사 문서를 한 번에 만든다 (일괄 생성). | P1 |
| M6-07 | 모든 AI 생성 문서 하단에 "본 문서는 참고용이며 최종 판단은 전문가 검토를 거쳐야 합니다" 문구를 넣는다. | P0 |
| M6-08 | 이메일 발송 기능 (SMTP). 발송 전 수신자·첨부를 확인하는 화면을 반드시 거친다. | P2 |

**문서 템플릿 (초기)**
| 코드 | 문서명 | 대상 |
|---|---|---|
| DOC_NOTICE | 법령 개정 안내문 | 고객사 인사담당자 |
| DOC_IMPACT | 영향 분석 보고서 | 고객사 경영진 |
| DOC_SIM | 인건비 시뮬레이션 보고서 | 고객사 경영진/재무 |
| DOC_RULE_DIFF | 취업규칙(급여규정) 개정안 신구대조표 | 고객사 인사담당자 |
| DOC_CHECKLIST | ERP 급여 설정 변경 체크리스트 | 고객사 ERP 담당자 |
| DOC_EMP_NOTICE | 근로자 안내문 | 고객사 직원 |

### 5.7 [M7] 대시보드 및 조치 현황 관리

| ID | 요구사항 | 우선순위 |
|---|---|---|
| M7-01 | 메인 대시보드 위젯 | P0 |
| | - 이번 주 신규 개정 건수 / 분석 대기 / 검토 대기 | |
| | - 시행일 임박(D-30, D-7) 개정 목록 | |
| | - 영향도 '상' 고객사 수 | |
| | - 조치 진행률 (전체/고객사별/담당자별) | |
| | - 기한 초과 조치 목록 | |
| | - 카테고리별 개정 추이 (월별 차트) | |
| M7-02 | 조치 항목(action item)을 등록한다: 고객사, 관련 법령, 조치 내용, 담당자, 기한, 우선순위, 상태(`미착수/진행중/완료/보류/해당없음`) | P0 |
| M7-03 | 영향 분석에서 "필요 조치"가 나오면 조치 항목 초안을 자동으로 만든다. | P0 |
| M7-04 | 조치 항목에 코멘트·첨부파일·상태 변경 이력을 남긴다. | P0 |
| M7-05 | 알림: 시행일 D-30/D-7, 조치 기한 D-3, 기한 초과 시 화면 알림(벨 아이콘). 이메일·메신저(Slack/Teams 웹훅) 알림은 P1 | P0 |
| M7-06 | 고객사별 상세 대시보드: 해당 고객사에 적용되는 개정 목록, 영향도, 시뮬레이션 요약, 조치 현황, 생성 문서 | P0 |
| M7-07 | 칸반 보드 또는 목록 보기로 조치 항목을 관리한다. | P1 |
| M7-08 | 기간별 조치 현황 보고서를 엑셀로 내려받는다. | P1 |

---

## 6. 데이터 모델 (SQLite)

### 6.1 ERD 요약
```
users ─< client_assignments >─ clients ─┬─< pay_rules
                                        ├─< wage_items
                                        ├─< erp_profiles
                                        ├─< payroll_snapshots ─< employee_pay_records
                                        ├─< impact_assessments >─ law_analyses ─ law_changes >─ law_sources
                                        ├─< simulations ─< simulation_results
                                        ├─< generated_documents >─ doc_templates
                                        └─< action_items ─< action_comments
legal_parameters (연도별 요율/한도)
collection_runs, ai_call_logs, notifications, audit_logs
```

### 6.2 주요 테이블 정의

```sql
-- 사용자
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('ADMIN','CONSULTANT','REVIEWER','VIEWER')),
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 수집원
CREATE TABLE law_sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,                 -- 예: 국가법령정보센터-근로기준법
  source_type TEXT NOT NULL,          -- LAW_API / RSS / WEB / MANUAL
  endpoint TEXT,
  law_id TEXT,                        -- 법령 ID(법령정보센터)
  schedule_cron TEXT DEFAULT '0 6 * * *',
  is_active INTEGER NOT NULL DEFAULT 1
);

-- 수집 실행 이력
CREATE TABLE collection_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id INTEGER REFERENCES law_sources(id),
  started_at TEXT, finished_at TEXT,
  status TEXT,                        -- SUCCESS / FAILED / PARTIAL
  new_count INTEGER DEFAULT 0,
  error_message TEXT
);

-- 법령 개정 건
CREATE TABLE law_changes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id INTEGER REFERENCES law_sources(id),
  law_name TEXT NOT NULL,
  change_type TEXT,                   -- 제정/일부개정/전부개정/고시/입법예고
  promulgation_no TEXT,
  promulgation_date TEXT,
  effective_date TEXT,
  title TEXT,
  raw_text TEXT,
  diff_text TEXT,                     -- 신구조문 대비
  source_url TEXT,
  content_hash TEXT UNIQUE,           -- 중복 방지
  status TEXT NOT NULL DEFAULT 'NEW', -- NEW/ANALYZING/ANALYZED/NEEDS_MANUAL/REVIEWED/REJECTED
  collected_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- AI 분석 결과
CREATE TABLE law_analyses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  law_change_id INTEGER NOT NULL REFERENCES law_changes(id),
  version INTEGER NOT NULL DEFAULT 1,
  summary TEXT,
  before_after TEXT,                  -- JSON
  categories TEXT,                    -- JSON 배열 ["WAGE_MIN", ...]
  impact_level TEXT,                  -- HIGH/MEDIUM/LOW
  impact_reason TEXT,
  parameters TEXT,                    -- JSON (M2-04)
  conditions TEXT,                    -- JSON (M2-05)
  citations TEXT,                     -- JSON (조문 근거)
  model_name TEXT, prompt_version TEXT,
  review_status TEXT DEFAULT 'PENDING', -- PENDING/APPROVED/MODIFIED/REJECTED
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- 연도별 법정 파라미터
CREATE TABLE legal_parameters (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL,                 -- MIN_WAGE_HOURLY 등
  value TEXT NOT NULL,                -- Decimal 문자열
  unit TEXT,
  effective_from TEXT NOT NULL,
  effective_to TEXT,
  condition TEXT,                     -- JSON (예: 규모별 고용보험 사업주 요율)
  law_analysis_id INTEGER REFERENCES law_analyses(id),
  UNIQUE(code, effective_from, condition)
);

-- 고객사
CREATE TABLE clients (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  biz_reg_no TEXT UNIQUE,
  industry_code TEXT,                 -- KSIC
  employee_count INTEGER,
  region TEXT,
  status TEXT DEFAULT 'ACTIVE',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE client_assignments (
  user_id INTEGER REFERENCES users(id),
  client_id INTEGER REFERENCES clients(id),
  PRIMARY KEY (user_id, client_id)
);

-- 급여 규정
CREATE TABLE pay_rules (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  effective_from TEXT NOT NULL,
  pay_day INTEGER,
  pay_period TEXT,                    -- 예: 전월 1일~말일
  wage_type TEXT,                     -- MONTHLY/HOURLY/ANNUAL
  weekly_hours REAL DEFAULT 40,
  monthly_base_hours REAL DEFAULT 209,
  is_inclusive_wage INTEGER DEFAULT 0, -- 포괄임금제
  shift_type TEXT,
  rule_document_path TEXT,
  extra TEXT                          -- JSON
);

-- 임금 항목 마스터
CREATE TABLE wage_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  is_fixed INTEGER,
  in_ordinary_wage INTEGER,           -- 통상임금 포함
  in_min_wage INTEGER,                -- 최저임금 산입
  taxable INTEGER,
  nontax_type TEXT,                   -- 식대/보육 등
  UNIQUE(client_id, code)
);

-- ERP 정보
CREATE TABLE erp_profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  erp_vendor TEXT, erp_version TEXT,
  integration_type TEXT,              -- EXCEL/CSV/API
  column_mapping TEXT,                -- JSON (업로드 컬럼 → 시스템 필드)
  contact_name TEXT, contact_email TEXT
);

-- 급여 스냅샷 (기준월)
CREATE TABLE payroll_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  base_month TEXT NOT NULL,           -- YYYY-MM
  uploaded_by INTEGER REFERENCES users(id),
  file_path TEXT,
  row_count INTEGER,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(client_id, base_month)
);

-- 직원별 급여 (가명 처리)
CREATE TABLE employee_pay_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  snapshot_id INTEGER NOT NULL REFERENCES payroll_snapshots(id),
  emp_key TEXT NOT NULL,              -- 사번 또는 가명 ID
  department TEXT, job_grade TEXT,
  employment_type TEXT,               -- 정규/기간제/단시간
  weekly_hours REAL,
  items TEXT NOT NULL,                -- JSON {wage_item_code: amount}
  ot_hours REAL DEFAULT 0, night_hours REAL DEFAULT 0, holiday_hours REAL DEFAULT 0,
  dependents INTEGER DEFAULT 1
);

-- 영향 분석
CREATE TABLE impact_assessments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  law_analysis_id INTEGER NOT NULL REFERENCES law_analyses(id),
  applicability TEXT,                 -- APPLICABLE/NOT_APPLICABLE/NEEDS_REVIEW
  impact_level TEXT,                  -- HIGH/MEDIUM/LOW/NONE
  affected_count INTEGER,
  affected_items TEXT,                -- JSON
  required_actions TEXT,              -- JSON
  due_date TEXT,
  ai_comment TEXT,
  override_reason TEXT,
  is_stale INTEGER DEFAULT 0,         -- 재분석 필요
  updated_by INTEGER REFERENCES users(id),
  updated_at TEXT,
  UNIQUE(client_id, law_analysis_id)
);

-- 시뮬레이션
CREATE TABLE simulations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  snapshot_id INTEGER NOT NULL REFERENCES payroll_snapshots(id),
  name TEXT,
  scenario TEXT,                      -- JSON (적용 법령, 파라미터 override, 대응안)
  status TEXT DEFAULT 'PENDING',      -- PENDING/RUNNING/DONE/FAILED
  summary TEXT,                       -- JSON (전/후 합계, 증감)
  engine_version TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE simulation_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  simulation_id INTEGER NOT NULL REFERENCES simulations(id),
  emp_key TEXT,
  before_json TEXT, after_json TEXT,  -- 항목별 금액
  diff_total TEXT                     -- Decimal 문자열
);

-- 문서
CREATE TABLE doc_templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  file_path TEXT,
  prompt_template TEXT,
  version INTEGER DEFAULT 1
);

CREATE TABLE generated_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  template_id INTEGER REFERENCES doc_templates(id),
  law_analysis_id INTEGER REFERENCES law_analyses(id),
  simulation_id INTEGER REFERENCES simulations(id),
  title TEXT,
  content TEXT,                       -- 편집 가능한 본문(HTML/Markdown)
  file_docx TEXT, file_pdf TEXT, file_xlsx TEXT,
  status TEXT DEFAULT 'DRAFT',        -- DRAFT/IN_REVIEW/APPROVED/SENT
  version INTEGER DEFAULT 1,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- 조치 항목
CREATE TABLE action_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  impact_assessment_id INTEGER REFERENCES impact_assessments(id),
  title TEXT NOT NULL,
  description TEXT,
  assignee_id INTEGER REFERENCES users(id),
  priority TEXT DEFAULT 'MEDIUM',
  due_date TEXT,
  status TEXT DEFAULT 'TODO',         -- TODO/IN_PROGRESS/DONE/ON_HOLD/NOT_APPLICABLE
  completed_at TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE action_comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action_item_id INTEGER NOT NULL REFERENCES action_items(id),
  user_id INTEGER REFERENCES users(id),
  body TEXT, attachment_path TEXT,
  status_from TEXT, status_to TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- 공통
CREATE TABLE ai_call_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  purpose TEXT,                       -- LAW_ANALYSIS/IMPACT/DOC_GEN/RULE_EXTRACT
  ref_table TEXT, ref_id INTEGER,
  model_name TEXT, prompt_version TEXT,
  input_tokens INTEGER, output_tokens INTEGER,
  latency_ms INTEGER, success INTEGER, error_message TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER REFERENCES users(id),
  type TEXT, message TEXT, link TEXT,
  is_read INTEGER DEFAULT 0,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE audit_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER, action TEXT,
  table_name TEXT, record_id INTEGER,
  before_json TEXT, after_json TEXT,
  ip TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

### 6.3 SQLite 운영 규칙
- `PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`을 연결할 때마다 설정한다.
- 금액은 부동소수점 오차를 피하려고 **TEXT(Decimal 문자열)** 또는 **INTEGER(원 단위)**로 저장한다.
- 자주 조회하는 컬럼에 인덱스를 둔다: `law_changes(effective_date, status)`, `impact_assessments(client_id, impact_level)`, `action_items(status, due_date, assignee_id)`.
- 매일 새벽 DB 파일을 백업한다 (`sqlite3 .backup`), 30일 보관.
- 동시 쓰기가 많아지면 PostgreSQL로 옮길 수 있도록 SQLAlchemy만 사용하고 SQLite 전용 문법은 피한다.

---

## 7. 화면 목록

| 화면 ID | 화면명 | 주요 내용 | 모듈 |
|---|---|---|---|
| SCR-001 | 로그인 | 이메일/비밀번호 | 공통 |
| SCR-010 | 메인 대시보드 | M7-01 위젯 | M7 |
| SCR-020 | 법령 개정 목록 | 검색·필터, 상태 배지 | M1/M2 |
| SCR-021 | 법령 개정 상세 | 원문, 신구대비, AI 분석, 검토·승인 | M1/M2 |
| SCR-022 | 수집원 관리 | 수집 대상 등록, 수동 실행, 실행 이력 | M1 |
| SCR-030 | 고객사 목록 | 검색·필터 | M3 |
| SCR-031 | 고객사 등록/수정 | 기본정보, 급여규정, 임금항목, ERP 탭 | M3 |
| SCR-032 | 급여 데이터 업로드 | 파일 업로드, 컬럼 매핑, 검증 결과 | M3 |
| SCR-040 | 영향 분석 매트릭스 | 고객사 × 법령 히트맵 | M4 |
| SCR-041 | 영향 분석 상세 | 판단 근거, 영향 인원, 수정 | M4 |
| SCR-050 | 시뮬레이션 설정 | 스냅샷·법령·시나리오 선택 | M5 |
| SCR-051 | 시뮬레이션 결과 | 차트, 집계표, 직원별 상세, 시나리오 비교 | M5 |
| SCR-060 | 문서 생성 | 템플릿 선택, 대응 방안 선택, 미리보기 | M6 |
| SCR-061 | 문서 목록/편집 | 상태 관리, 버전, 다운로드 | M6 |
| SCR-070 | 조치 현황 | 목록/칸반, 필터 | M7 |
| SCR-071 | 고객사 대시보드 | 고객사별 종합 현황 | M7 |
| SCR-090 | 관리자 설정 | 사용자, 파라미터, 분류 코드, AI 설정, 템플릿 | 공통 |

---

## 8. API 명세 (REST, JSON)

> 화면은 Jinja2 서버 렌더링이 기본이며, 비동기 처리·차트 데이터·외부 연동용으로 아래 API를 제공한다. 모든 API는 로그인 세션 또는 API 토큰 인증이 필요하다.

| Method | Endpoint | 설명 |
|---|---|---|
| POST | /api/collect/run | 수집 수동 실행 (source_id 선택) |
| GET | /api/laws | 개정 목록 (필터: category, impact, from, to, status) |
| GET | /api/laws/{id} | 개정 상세 + 분석 결과 |
| POST | /api/laws/{id}/analyze | AI 분석 (재)실행 |
| PUT | /api/laws/{id}/analysis | 분석 결과 수정·승인 |
| GET/POST | /api/clients | 고객사 목록 / 등록 |
| GET/PUT | /api/clients/{id} | 고객사 상세 / 수정 |
| POST | /api/clients/{id}/payroll-upload | 급여 데이터 업로드 |
| POST | /api/impacts/run | 영향 분석 실행 (law_analysis_id 또는 client_id) |
| GET | /api/impacts/matrix | 매트릭스 데이터 |
| PUT | /api/impacts/{id} | 판단 수정 |
| POST | /api/simulations | 시뮬레이션 생성·실행 |
| GET | /api/simulations/{id} | 결과 조회 |
| GET | /api/simulations/{id}/export | 엑셀 다운로드 |
| POST | /api/documents/generate | 문서 생성 (단건/일괄) |
| PUT | /api/documents/{id}/status | 문서 상태 변경 |
| GET/POST | /api/actions | 조치 목록 / 등록 |
| PATCH | /api/actions/{id} | 조치 상태·담당자 변경 |
| GET | /api/dashboard/summary | 대시보드 위젯 데이터 |

**응답 형식 (공통)**
```json
{ "success": true, "data": { ... }, "error": null }
{ "success": false, "data": null, "error": { "code": "VALIDATION_ERROR", "message": "..." } }
```

---

## 9. AI 처리 상세

### 9.1 호출 원칙
- LLM 호출은 `app/ai/client.py` 한 곳에서만 한다. 모델명, 최대 토큰, 온도, 타임아웃은 `.env`/설정에서 바꾼다.
- 프롬프트는 `app/ai/prompts/*.j2` 파일로 버전 관리한다 (`prompt_version` 저장).
- 출력은 **JSON 스키마를 지정한 구조화 출력**으로 받고, 서버에서 다시 검증한다 (pydantic).
- 장문 법령은 조문 단위로 나눠 처리하고 결과를 합친다.
- API 키는 `.env`에만 두고 저장소에 올리지 않는다.

### 9.2 개인정보 보호
- LLM에 **직원 개인 데이터(이름, 주민번호, 계좌 등)를 보내지 않는다.** 시뮬레이션 계산은 서버에서 Python으로만 한다.
- LLM에는 집계값(영향 인원 수, 증감액 합계)과 규정 텍스트만 보낸다.
- 고객사명은 필요하면 가명으로 바꿔서 보낼 수 있게 옵션을 둔다.

### 9.3 법령 분석 출력 스키마 (예시)
```json
{
  "summary": "string",
  "before_after": [{"article": "제7조 제1항", "before": "string", "after": "string"}],
  "categories": ["WAGE_MIN"],
  "impact_level": "HIGH",
  "impact_reason": "string",
  "effective_date": "2027-01-01",
  "parameters": [{"code": "MIN_WAGE_HOURLY", "old": "10320", "new": "10700", "unit": "KRW", "effective_date": "2027-01-01"}],
  "conditions": {"min_employee_count": 1, "industries": [], "employment_types": ["ALL"]},
  "citations": [{"article": "제7조", "quote": "string"}],
  "confidence": 0.0
}
```
> 위 수치는 형식 예시이며 실제 값이 아니다.

---

## 10. 비기능 요구사항

| 구분 | 요구사항 |
|---|---|
| 성능 | 일반 화면 응답 2초 이내, 대시보드 3초 이내, 시뮬레이션 1,000명 10초 이내 |
| 동시 사용자 | 20명 (SQLite WAL 기준) |
| 보안 | 비밀번호 해시(pbkdf2/scrypt), CSRF 보호, 세션 만료 30분, 역할 기반 접근 제어, 업로드 파일 확장자·크기 제한(20MB), SQL 인젝션 방지(ORM 바인딩) |
| 개인정보 | 직원 데이터 가명 처리, 민감 컬럼 업로드 차단(주민번호 패턴 감지 시 거부), 개인정보 접근 로그 |
| 감사 | 법령 분석 승인, 영향 판단 수정, 문서 승인·발송, 데이터 업로드를 audit_logs에 기록 |
| 가용성 | 수집·AI 호출 실패가 웹 화면 사용을 막지 않도록 분리 처리 |
| 로깅 | 애플리케이션 로그 파일 회전(일 단위, 30일 보관) |
| 호환성 | Chrome/Edge 최신 버전, 1280px 이상 해상도 기준, 태블릿 반응형 |
| 유지보수 | PEP8, 타입 힌트, 서비스 계층 단위 테스트, 계산 엔진 커버리지 90% |
| 배포 | Windows Server 또는 Linux, Waitress/Gunicorn + Nginx(선택), `.env` 기반 설정 |

---

## 11. 외부 연동

| 대상 | 용도 | 방식 | 비고 |
|---|---|---|---|
| 국가법령정보센터 Open API | 법령 본문·개정이력·신구조문 | REST (XML/JSON) | 사전 OC(인증키) 발급 필요 |
| 국민참여입법센터 | 입법예고 | 웹/RSS | 이용약관 확인 |
| 고용노동부·보건복지부 등 | 보도자료·고시 | RSS/웹 | robots.txt 준수, 요청 간격 제한 |
| LLM API | 분석·문서 생성 | HTTPS | 비용 한도 설정 |
| SMTP | 문서 발송·알림 | SMTP | P2 |
| Slack/Teams | 알림 | Webhook | P1 |
| ERP | 급여 데이터 | 1차 엑셀/CSV 업로드 | API 연동은 2차 |

---

## 12. 개발 일정 (제안, 총 12주)

| 단계 | 기간 | 내용 | 산출물 |
|---|---|---|---|
| 1. 설계 | 1~2주 | 상세 설계, DB 확정, 화면 설계, 프롬프트 초안 | 설계서, 와이어프레임 |
| 2. 기반 | 3주 | 프로젝트 구조, 인증·권한, 공통 레이아웃, DB 마이그레이션 | 로그인·관리자 화면 |
| 3. M1·M2 | 4~5주 | 수집기, 스케줄러, AI 분석, 검토 화면 | 개정 목록·상세 |
| 4. M3 | 6주 | 고객사·급여규정·ERP 등록, 업로드·검증 | 고객사 관리 |
| 5. M4·M5 | 7~9주 | 영향 분석 엔진, 시뮬레이션 엔진, 결과 화면 | 매트릭스, 시뮬레이션 |
| 6. M6 | 10주 | 문서 템플릿, 생성, 상태 관리 | 문서 6종 |
| 7. M7 | 11주 | 대시보드, 조치 관리, 알림 | 대시보드 |
| 8. 안정화 | 12주 | 통합 테스트, 실데이터 검증, 사용자 교육 | 테스트 보고서, 매뉴얼 |

---

## 13. 인수 기준 (Acceptance Criteria)

1. 등록된 수집원에서 정기 수집이 동작하고, 같은 개정 건이 중복 저장되지 않는다.
2. 신규 개정 건이 자동으로 AI 분석되고, 결과가 스키마 검증을 통과하며, 검토자가 승인할 수 있다.
3. 고객사 1곳을 등록하고 급여 엑셀(100명 이상)을 올리면 검증 결과가 표시되고 정상 행이 저장된다.
4. 최저임금 개정 건을 승인하면 해당 고객사의 영향 인원이 **수작업 계산 결과와 일치**한다 (테스트 데이터 3세트).
5. 시뮬레이션 결과(4대보험, 수당, 총 인건비)가 검증용 엑셀 계산과 **원 단위까지 일치**한다.
6. 문서 6종이 DOCX/PDF로 생성되고, 고객사명·수치·시행일이 올바르게 들어간다.
7. 대시보드에서 기한 초과 조치가 표시되고, 시행일 D-7 알림이 생성된다.
8. VIEWER 역할은 데이터를 수정할 수 없고, CONSULTANT는 배정되지 않은 고객사에 접근할 수 없다.
9. LLM 호출 로그에 직원 개인 식별 정보가 포함되지 않는다.

---

## 14. 리스크 및 대응

| 리스크 | 영향 | 대응 |
|---|---|---|
| AI 분석 오류(환각) | 잘못된 안내 | 검토자 승인 필수, 조문 인용 표시, 신뢰도 낮으면 수동 검토 |
| 수집 대상 사이트 구조 변경 | 수집 중단 | 소스별 수집기 분리, 실패 알림, 수동 등록 기능 |
| 법정 파라미터 해석 차이 | 시뮬레이션 오차 | 파라미터를 DB로 관리, 검토자 승인 후 반영, 계산식 공개 |
| 고객사 급여 데이터 형식 다양 | 업로드 실패 | ERP별 매핑 템플릿, 검증·오류 리포트 |
| SQLite 동시 쓰기 한계 | 성능 저하 | WAL, 긴 작업 백그라운드 처리, PostgreSQL 이전 경로 확보 |
| LLM 비용 증가 | 운영비 | 호출 로그·월 한도, 변경 조문만 분석, 결과 캐시 |
| 개인정보 유출 | 법적 책임 | 가명 처리, LLM 전송 차단, 접근 로그, 암호화 백업 |

---

## 15. 용어 정의

| 용어 | 설명 |
|---|---|
| 개정 건 | 수집된 법령·고시·입법예고 1건 |
| 정량 파라미터 | 요율·한도·금액처럼 급여 계산에 바로 쓰이는 값 |
| 영향 분석 | 개정 건이 특정 고객사에 적용되는지, 얼마나 영향을 주는지 판단하는 것 |
| 스냅샷 | 특정 기준월의 고객사 급여 데이터 묶음 |
| 시나리오 | 시뮬레이션에 적용하는 법령·파라미터·대응안 조합 |
| 조치 항목 | 고객사가 개정에 맞춰 해야 할 구체적인 작업 |

---

## 16. 추후 검토 사항 (2차)
- ERP API 직접 연동 (더존, SAP 등)
- 판례·행정해석(질의회시) 수집 및 분석
- 고객사 담당자용 포털 (조회·승인 전용)
- 문서 전자서명 연동
- 다국어(영문) 보고서
- PostgreSQL 이전 및 다중 서버 구성
