"""초기 데이터 및 CLI 명령.

  flask --app run seed          : 기본 데이터 + 데모 데이터 생성
  flask --app run seed --base   : 기본 데이터(사용자/파라미터/수집원/템플릿)만
  flask --app run collect       : 수집 즉시 실행
  flask --app run notify        : 알림 생성
  flask --app run backup        : DB 백업
  flask --app run create-admin EMAIL NAME PASSWORD
"""
import os
import random
from datetime import date

import click

from .extensions import db
from .models import (User, LegalParameter, LawSource, DocTemplate, Client, PayRule, WageItem, ErpProfile,
                     PayrollSnapshot, EmployeePayRecord, LawChange)
from .services.payroll import DEFAULT_PARAMS
from .services.docgen import DEFAULT_TEMPLATES

# 로컬 개발/데모용 계정 (운영 전 반드시 비밀번호 변경)
DEMO_USERS = [
    ("admin@paylaw.local", "관리자", "ADMIN", "Admin1234!"),
    ("consultant@paylaw.local", "김컨설턴트", "CONSULTANT", "Consult1234!"),
    ("consultant2@paylaw.local", "이컨설턴트", "CONSULTANT", "Consult1234!"),
    ("reviewer@paylaw.local", "박노무사", "REVIEWER", "Review1234!"),
    ("viewer@paylaw.local", "최조회", "VIEWER", "Viewer1234!"),
]

LAW_TARGETS = ["근로기준법", "최저임금법", "소득세법", "국민연금법", "국민건강보험법", "고용보험법",
               "산업재해보상보험법", "근로자퇴직급여 보장법", "남녀고용평등과 일·가정 양립 지원에 관한 법률",
               "기간제 및 단시간근로자 보호 등에 관한 법률"]


def seed_base():
    for email, name, role, pw in DEMO_USERS:
        if not User.query.filter_by(email=email).first():
            u = User(email=email, name=name, role=role)
            u.set_password(pw)
            db.session.add(u)
    for code, val in DEFAULT_PARAMS.items():
        if not LegalParameter.query.filter_by(code=code, effective_from=date(2026, 1, 1)).first():
            db.session.add(LegalParameter(code=code, value=val, effective_from=date(2026, 1, 1),
                                          note="seed 예시값 - 최신 고시로 확인 필요"))
    if not LawSource.query.first():
        for name in LAW_TARGETS:
            db.session.add(LawSource(name=f"국가법령정보센터-{name}", source_type="LAW_API", search_query=name, is_active=True))
        db.session.add(LawSource(name="정책브리핑-고용노동부 RSS", source_type="RSS",
                                 endpoint="https://www.korea.kr/rss/dept_moel.xml",
                                 search_query="최저임금,임금,근로시간,고용보험,산재,퇴직,육아휴직", is_active=False))
        db.session.add(LawSource(name="수동 등록", source_type="MANUAL", is_active=True))
    for code, (name, audience, body) in DEFAULT_TEMPLATES.items():
        if not DocTemplate.query.filter_by(code=code).first():
            db.session.add(DocTemplate(code=code, name=name, audience=audience, body=body))
    db.session.commit()


DEMO_CLIENTS = [
    dict(name="(주)한빛정밀 [데모]", biz_reg_no="000-00-00001", industry_code="C29", industry_name="기계 제조업",
         employee_count=60, region="경기 화성", depts=["생산1팀", "생산2팀", "품질팀", "관리팀"], n=60,
         base_range=(1910000, 3600000), shift="2조2교대", erp=("더존 iCUBE", "2024")),
    dict(name="그린마트 [데모]", biz_reg_no="000-00-00002", industry_code="G47", industry_name="소매업",
         employee_count=35, region="서울 강서", depts=["매장운영", "물류", "본사"], n=35,
         base_range=(1960000, 2600000), shift=None, erp=("더존 Smart A", "")),
    dict(name="스마트IT솔루션 [데모]", biz_reg_no="000-00-00003", industry_code="J62", industry_name="소프트웨어 개발",
         employee_count=4, region="서울 강남", depts=["개발팀", "경영지원"], n=4,
         base_range=(3200000, 5500000), shift=None, erp=("자체개발", "")),
]

DEMO_LAWS = [
    dict(law_name="최저임금 고시 [데모 예시]", change_type="고시", title="2027년 적용 최저임금 고시 (데모용 가상 수치)",
         effective_date=date(2027, 1, 1), promulgation_date=date(2026, 8, 5),
         raw_text=("[데모용 예시 데이터 - 실제 고시 수치가 아닙니다]\n"
                   "최저임금법 제10조에 따라 2027년 적용 최저임금을 다음과 같이 고시한다.\n"
                   "1. 최저임금액: 2027년 적용 최저임금은 시간급 10,700원으로 한다. (월 환산액 209시간 기준)\n"
                   "2. 적용 대상: 근로자를 사용하는 모든 사업 또는 사업장\n"
                   "3. 효력 발생: 2027년 1월 1일부터 2027년 12월 31일까지")),
    dict(law_name="국민연금법 시행령 [데모 예시]", change_type="일부개정", title="연금보험료율 단계적 인상에 따른 보험료율 변경 (데모)",
         effective_date=date(2027, 1, 1), promulgation_date=date(2026, 9, 1),
         raw_text=("[데모용 예시 데이터]\n국민연금법 제88조 및 같은 법 시행령 개정에 따라 "
                   "연금보험료율은 기준소득월액의 10% (종전 9.5%)로 한다. 사용자와 근로자가 각각 절반씩 부담한다.\n"
                   "이 영은 2027년 1월 1일부터 시행한다.")),
    dict(law_name="남녀고용평등법 [데모 예시]", change_type="일부개정", title="배우자 출산휴가 및 육아기 근로시간 단축 확대 (데모)",
         effective_date=date(2027, 2, 23), promulgation_date=date(2026, 10, 20),
         raw_text=("[데모용 예시 데이터]\n제18조의2(배우자 출산휴가)를 개정하여 휴가 사용 기간과 분할 사용 횟수를 확대한다.\n"
                   "제19조의2(육아기 근로시간 단축) 대상 자녀 연령을 확대한다.\n"
                   "상시 5명 이상 근로자를 사용하는 사업장에 적용한다.\n"
                   "이 법은 2027년 2월 23일부터 시행한다.")),
]


def make_employees(cfg, rng):
    rows = []
    for i in range(cfg["n"]):
        lo, hi = cfg["base_range"]
        # 30%는 신입 급여 구간(최저임금 인상 시 영향받는 층)
        base = rng.randrange(lo, lo + 100000, 10000) if rng.random() < 0.3 else rng.randrange(lo, hi, 10000)
        grade = rng.choice(["사원", "사원", "사원", "주임", "대리", "과장"])
        items = {"BASE": base, "MEAL": 200000}
        if grade in ("대리", "과장"):
            items["POS_ALW"] = 100000 if grade == "대리" else 200000
        if cfg["shift"]:
            items["SHIFT_ALW"] = 50000
        if rng.random() < 0.25:
            items["CHILD_ALW"] = 100000
        parttime = cfg["name"].startswith("그린마트") and rng.random() < 0.2
        rows.append(dict(
            emp_key=f"E{1000 + i}", department=rng.choice(cfg["depts"]), job_grade=grade,
            employment_type="단시간" if parttime else "정규직", weekly_hours=30 if parttime else 40,
            ot_hours=rng.choice([0, 0, 4, 8, 12, 16]) if cfg["shift"] else rng.choice([0, 0, 2, 4]),
            night_hours=rng.choice([0, 0, 8, 16]) if cfg["shift"] else 0,
            holiday_hours=rng.choice([0, 0, 0, 8]), dependents=rng.choice([1, 1, 2, 3, 4]),
            items={k: str(int(v * (0.75 if parttime and k == "BASE" else 1))) for k, v in items.items()},
        ))
    return rows


def seed_demo(app):
    from .services.ai import analyze_law_change, apply_analysis_parameters
    from .services import impact, payroll
    from .models import Simulation
    rng = random.Random(42)
    consultants = User.query.filter_by(role="CONSULTANT").all()
    reviewer = User.query.filter_by(role="REVIEWER").first()
    for idx, cfg in enumerate(DEMO_CLIENTS):
        if Client.query.filter_by(biz_reg_no=cfg["biz_reg_no"]).first():
            continue
        c = Client(name=cfg["name"], biz_reg_no=cfg["biz_reg_no"], industry_code=cfg["industry_code"],
                   industry_name=cfg["industry_name"], employee_count=cfg["employee_count"], region=cfg["region"],
                   memo="데모 데이터입니다.")
        c.consultants = [consultants[idx % len(consultants)]] if consultants else []
        db.session.add(c)
        db.session.flush()
        db.session.add(PayRule(client_id=c.id, effective_from=date(2026, 1, 1), shift_type=cfg["shift"],
                               rule_text="제20조(임금의 구성) 임금은 기본급, 식대, 직책수당, 교대수당, 자녀수당으로 구성한다.\n"
                                         "제21조(지급일) 임금은 매월 25일에 지급한다."))
        items = [("BASE", "기본급", True, True, True, None, True), ("MEAL", "식대", True, True, True, "MEAL", False),
                 ("POS_ALW", "직책수당", True, True, True, None, False), ("SHIFT_ALW", "교대수당", True, True, True, None, False),
                 ("CHILD_ALW", "자녀수당", True, False, False, None, False)]
        for i, (code, name, fixed, ordi, minw, nt, base) in enumerate(items):
            db.session.add(WageItem(client_id=c.id, code=code, name=name, is_fixed=fixed, in_ordinary_wage=ordi,
                                    in_min_wage=minw, taxable=nt is None, nontax_type=nt, is_base=base, sort_order=i))
        db.session.add(ErpProfile(client_id=c.id, erp_vendor=cfg["erp"][0], erp_version=cfg["erp"][1],
                                  integration_type="EXCEL", column_mapping={}))
        snap = PayrollSnapshot(client_id=c.id, base_month="2026-11", file_name="(데모 생성)", row_count=cfg["n"])
        db.session.add(snap)
        db.session.flush()
        for r in make_employees(cfg, rng):
            db.session.add(EmployeePayRecord(snapshot_id=snap.id, **r))
    db.session.commit()

    from .services.collectors import content_hash
    manual = LawSource.query.filter_by(source_type="MANUAL").first()
    created = []
    for d in DEMO_LAWS:
        h = content_hash("demo", d["law_name"], d["title"])
        if LawChange.query.filter_by(content_hash=h).first():
            continue
        lc = LawChange(source_id=manual.id if manual else None, content_hash=h, **d)
        db.session.add(lc)
        db.session.flush()
        created.append(lc)
    db.session.commit()
    for lc in created:
        analyze_law_change(lc, force_rule=True)
    # 앞의 2건은 승인 처리 → 영향 분석·조치 생성 (마지막 1건은 검토 대기로 남김)
    from datetime import datetime
    for lc in created[:2]:
        a = lc.latest_analysis
        if not a:
            continue
        a.review_status, a.reviewed_by, a.reviewed_at = "APPROVED", reviewer.id if reviewer else None, datetime.now()
        a.review_note = "데모 자동 승인"
        lc.status = "REVIEWED"
        apply_analysis_parameters(a)
        db.session.commit()
        impact.run_for_analysis(a, use_ai=False)
    # 데모 시뮬레이션
    c = Client.query.filter_by(biz_reg_no="000-00-00001").first()
    if created and c and not Simulation.query.filter_by(client_id=c.id).first():
        ids = [lc.latest_analysis.id for lc in created[:2] if lc.latest_analysis]
        sim = Simulation(client_id=c.id, snapshot_id=c.latest_snapshot.id, name="2027 최저임금·연금요율 반영 [데모]",
                         scenario={"analysis_ids": ids, "strategy": "raise_base", "before_date": "2026-12-01"},
                         status="RUNNING")
        db.session.add(sim)
        db.session.flush()
        payroll.run_simulation(sim)
    write_sample_file(app)


def write_sample_file(app):
    from openpyxl import Workbook
    path = os.path.join(app.config["STORAGE_DIR"], "samples", "sample_payroll.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.append(["사번", "부서", "직급", "고용형태", "주소정근로시간", "기본급", "식대", "직책수당", "교대수당", "자녀수당",
               "연장시간", "야간시간", "휴일시간", "부양가족수"])
    rng = random.Random(7)
    for i in range(20):
        ws.append([f"S{100 + i}", rng.choice(["영업팀", "생산팀"]), rng.choice(["사원", "대리"]), "정규직", 40,
                   rng.randrange(2000000, 3500000, 10000), 200000, 0, 0, 0, rng.choice([0, 4, 8]), 0, 0, rng.choice([1, 2, 3])])
    wb.save(path)
    return path


def register_cli(app):
    @app.cli.command("seed")
    @click.option("--base", is_flag=True, help="기본 데이터만 생성 (데모 고객사/법령 제외)")
    def seed_cmd(base):
        seed_base()
        if not base:
            seed_demo(app)
        click.echo("seed 완료")

    @app.cli.command("collect")
    def collect_cmd():
        from .services.collectors import run_all
        runs, new = run_all(analyze=True)
        for r in runs:
            click.echo(f"{r.source.name}: {r.status} 신규 {r.new_count} {r.error_message or ''}")
        click.echo(f"신규 합계 {len(new)}건")

    @app.cli.command("notify")
    def notify_cmd():
        from .services.notify import generate_notifications
        click.echo(f"알림 {len(generate_notifications())}건 생성")

    @app.cli.command("backup")
    def backup_cmd():
        from .scheduler import backup_db
        click.echo(f"백업: {backup_db(app)}")

    @app.cli.command("create-admin")
    @click.argument("email")
    @click.argument("name")
    @click.argument("password")
    def create_admin(email, name, password):
        u = User.query.filter_by(email=email.lower()).first() or User(email=email.lower(), name=name, role="ADMIN")
        u.name, u.role, u.active = name, "ADMIN", True
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        click.echo("관리자 계정 저장 완료")
