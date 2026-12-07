# PayLaw Radar — 법령 개정 기반 고객사 급여 영향 분석 시스템

PRD(`../PRD_법령개정_급여영향분석시스템.md`)를 기준으로 만든 Flask + SQLite 애플리케이션입니다.

## 빠른 시작 (Windows PowerShell)

```powershell
cd C:\Users\ETNERS\Desktop\개발요청\paylaw_radar
pip install -r requirements.txt
copy .env.example .env          # 필요 시 키 입력
python -m flask --app run seed  # 기본 + 데모 데이터 생성 (기본만: seed --base)
python run.py                   # http://127.0.0.1:5050 (포트 변경: $env:PORT=8000)
```

### 데모 계정 (로컬 개발용 — 운영 전 반드시 변경/삭제)

| 역할 | 이메일 | 비밀번호 |
|---|---|---|
| 관리자 | admin@paylaw.local | Admin1234! |
| 컨설턴트 | consultant@paylaw.local | Consult1234! |
| 컨설턴트 | consultant2@paylaw.local | Consult1234! |
| 검토자 | reviewer@paylaw.local | Review1234! |
| 조회자 | viewer@paylaw.local | Viewer1234! |

운영 관리자 생성: `python -m flask --app run create-admin 이메일 이름 비밀번호`

## 설정 (.env)

| 키 | 설명 |
|---|---|
| `SECRET_KEY` | 세션 암호화 키 (긴 랜덤 문자열) |
| `LAW_GO_KR_OC` | 국가법령정보센터 Open API 인증키. 없으면 LAW_API 수집이 실패로 기록됨 |
| `ANTHROPIC_API_KEY` | Claude API 키. **없으면 규칙 기반 분석**(키워드·수치 패턴)으로 동작 |
| `AI_MODEL` | 사용할 모델 (기본 `claude-opus-5-5`) |
| `AI_PSEUDONYMIZE_CLIENT` | 1이면 AI에 고객사명을 '고객사A'로 보냄 |
| `SCHEDULER_ENABLED`, `COLLECT_HOUR` | 정기 수집(기본 06시), 알림(07시), DB 백업(03시) |
| `WEBHOOK_URL` | Slack/Teams 웹훅 알림 (선택) |

## 기능과 화면 (PRD 모듈 대응)

| 모듈 | 화면 | 구현 내용 |
|---|---|---|
| M1 법령 수집 | 관리 › 수집원, 법령 개정 › 수동 등록 | 국가법령정보센터 API·RSS 수집, 해시 기반 중복 방지, 실행 이력, 3회 연속 실패 시 관리자 알림, URL/텍스트 수동 등록, 신규 건 자동 분석 |
| M2 AI 분석 | 법령 개정 상세 | 요약·분류(11종)·영향도·정량 파라미터·적용 조건·근거 조문 추출, JSON 검증 후 최대 2회 재요청, 실패 시 규칙 기반 대체, 검토자 수정·승인·반려 + 이력, 승인 시 법정 파라미터 반영 |
| M3 고객사 등록 | 고객사 › 상세 탭 | 기본정보·담당자 배정, 급여 규정(버전), 임금 항목(통상임금/최저임금 산입/비과세), ERP 정보, 엑셀/CSV 업로드(컬럼 매핑 저장, 검증, 주민번호 등 개인정보 차단), 기준월 스냅샷, AI 취업규칙 추출 |
| M4 영향 분석 | 영향 분석 매트릭스/상세 | 규칙(규모·업종) → 데이터(최저임금 미달 인원 등) → AI 의견 3단계, 수동 수정(사유 필수), 고객사 변경 시 '재분석 필요' 표시, 필요 조치 → 조치 항목 자동 생성 |
| M5 시뮬레이션 | 시뮬레이션 | 개정 전/후 급여·4대보험·세금·퇴직충당·인건비 계산(Decimal), 부서/직급/전체 집계, 대응 방식 선택, What-if(인상률 여러 개 → 비교), 파라미터 직접 지정, 엑셀 내보내기 |
| M6 문서 생성 | 문서 | 템플릿 6종(안내문, 영향 보고서, 시뮬레이션 보고서, 신구대조표, ERP 체크리스트, 근로자 안내문), 대응 방안 2~3개 제안, DOCX/XLSX/인쇄용 HTML(PDF 저장), 초안 워터마크, 상태(초안→검토→승인→발송), 버전 이력, 일괄 생성 |
| M7 대시보드·조치 | 대시보드, 조치 현황 | KPI, 시행일 임박, 기한 초과, 진행률(고객사/담당자), 카테고리 추이 차트, 조치 목록/칸반(드래그로 상태 변경), 코멘트·첨부·이력, 알림(D-30/D-7, 기한 D-3, 초과), 엑셀 보고서 |

공통: 역할 기반 권한(관리자/컨설턴트/검토자/조회자, 컨설턴트는 배정 고객사만), CSRF 보호, 세션 30분, 감사 로그, AI 호출 로그(토큰·지연), SQLite WAL + 외래키, 일일 백업(30일 보관), REST API(`/api/...`).

## 계산 기준과 한계 (중요)

- **법정 파라미터의 seed 값은 예시입니다.** 관리 › 법정 파라미터에서 최신 고시값으로 확인·수정하세요.
- 데모 법령 3건(`[데모 예시]`)의 수치는 **가상 데이터**입니다.
- 근로소득세는 간이세액표를 연간 환산 공식으로 **근사**합니다. 실제 원천징수액과 다를 수 있습니다.
- 장기요양보험료는 `건강보험료 × LTC_RATE%`로 계산합니다.
- PDF는 문서 '인쇄 / PDF' 화면에서 브라우저의 'PDF로 저장'을 사용합니다 (한글 폰트 문제로 서버 PDF 생성 미사용).
- 이메일 발송(P2)은 구현하지 않았습니다. '발송 완료 처리'는 상태만 기록합니다.
- AI 결과는 참고용이며 검토자 승인을 거쳐야 영향 분석에 쓰입니다. 직원 개인 데이터는 AI로 보내지 않습니다.

## 테스트

```powershell
python -m pytest -q
```

계산 엔진 단위 테스트, 전체 화면 렌더링, 권한, 업로드 검증, 시뮬레이션·문서 생성, 검토·조치·알림 흐름을 검사합니다.

## CLI

```powershell
python -m flask --app run collect   # 수집 즉시 실행
python -m flask --app run notify    # 알림 생성
python -m flask --app run backup    # DB 백업 (instance/backups)
```

## 폴더 구조

```
app/
  models.py            데이터 모델 (PRD 6장)
  services/            collectors(M1) ai(M2) impact(M4) payroll(M5) docgen(M6) notify(M7)
  views/               화면 라우트 + api.py(REST)
  templates/, static/
  scheduler.py         APScheduler 정기 작업
  seed.py              초기/데모 데이터, CLI
instance/app.db        SQLite DB
storage/               생성 문서, 업로드, 내보내기, 첨부
tests/
```
