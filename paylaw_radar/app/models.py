"""데이터 모델 (SQLite / SQLAlchemy). PRD 6장 기준."""
from datetime import datetime, date

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from .extensions import db


def now():
    return datetime.now()


ROLES = ["ADMIN", "CONSULTANT", "REVIEWER", "VIEWER"]
ROLE_LABELS = {"ADMIN": "관리자", "CONSULTANT": "컨설턴트", "REVIEWER": "검토자", "VIEWER": "조회자"}

CATEGORIES = {
    "WAGE_MIN": "최저임금",
    "WAGE_ORDINARY": "통상임금·평균임금",
    "WORK_HOURS": "근로시간·가산수당",
    "LEAVE": "휴가·휴일",
    "SOCIAL_INS": "4대보험",
    "TAX": "소득세·비과세",
    "RETIREMENT": "퇴직급여",
    "ALLOWANCE": "수당·복리후생",
    "EMPLOYMENT": "고용형태·계약",
    "REPORTING": "신고·서식",
    "ETC": "기타",
}

PARAM_CODES = {
    "MIN_WAGE_HOURLY": ("최저시급", "원"),
    "NPS_RATE": ("국민연금 요율(합계)", "%"),
    "NPS_CAP_UPPER": ("국민연금 기준소득월액 상한", "원"),
    "NPS_CAP_LOWER": ("국민연금 기준소득월액 하한", "원"),
    "NHI_RATE": ("건강보험 요율(합계)", "%"),
    "LTC_RATE": ("장기요양보험료율(건강보험료 대비)", "%"),
    "EI_RATE_EMP": ("고용보험 근로자 요율", "%"),
    "EI_RATE_ER": ("고용보험 사업주 요율", "%"),
    "IACI_RATE": ("산재보험 요율", "%"),
    "OT_PREMIUM": ("연장근로 가산율", "%"),
    "NIGHT_PREMIUM": ("야간근로 가산율", "%"),
    "HOLIDAY_PREMIUM": ("휴일근로 가산율", "%"),
    "MEAL_NONTAX_LIMIT": ("식대 비과세 한도", "원"),
    "CHILDCARE_NONTAX_LIMIT": ("보육수당 비과세 한도", "원"),
}

IMPACT_LABELS = {"HIGH": "상", "MEDIUM": "중", "LOW": "하", "NONE": "없음"}
LAW_STATUS_LABELS = {
    "NEW": "신규", "ANALYZING": "분석중", "ANALYZED": "분석완료", "NEEDS_MANUAL": "수동검토필요",
    "REVIEWED": "승인", "REJECTED": "해당없음",
}
ACTION_STATUS_LABELS = {
    "TODO": "미착수", "IN_PROGRESS": "진행중", "DONE": "완료", "ON_HOLD": "보류", "NOT_APPLICABLE": "해당없음",
}
DOC_STATUS_LABELS = {"DRAFT": "초안", "IN_REVIEW": "검토중", "APPROVED": "승인", "SENT": "발송완료"}

client_assignments = db.Table(
    "client_assignments",
    db.Column("user_id", db.Integer, db.ForeignKey("users.id"), primary_key=True),
    db.Column("client_id", db.Integer, db.ForeignKey("clients.id"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(200), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    password_hash = db.Column(db.String(300), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="CONSULTANT")
    active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=now)
    clients = db.relationship("Client", secondary=client_assignments, back_populates="consultants")

    @property
    def is_active(self):
        return self.active

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    def has_role(self, *roles):
        return self.role in roles

    @property
    def role_label(self):
        return ROLE_LABELS.get(self.role, self.role)


# ---------------- M1 수집 ----------------
class LawSource(db.Model):
    __tablename__ = "law_sources"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    source_type = db.Column(db.String(20), nullable=False)  # LAW_API / RSS / MANUAL
    endpoint = db.Column(db.String(500))
    search_query = db.Column(db.String(200))  # 법령명(LAW_API) 또는 키워드 필터(RSS, 쉼표구분)
    is_active = db.Column(db.Boolean, default=True)
    fail_streak = db.Column(db.Integer, default=0)
    last_run_at = db.Column(db.DateTime)


class CollectionRun(db.Model):
    __tablename__ = "collection_runs"
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("law_sources.id"))
    started_at = db.Column(db.DateTime, default=now)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(20))
    new_count = db.Column(db.Integer, default=0)
    error_message = db.Column(db.Text)
    source = db.relationship("LawSource")


class LawChange(db.Model):
    __tablename__ = "law_changes"
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("law_sources.id"))
    law_name = db.Column(db.String(200), nullable=False)
    change_type = db.Column(db.String(50))
    promulgation_no = db.Column(db.String(50))
    promulgation_date = db.Column(db.Date)
    effective_date = db.Column(db.Date, index=True)
    title = db.Column(db.String(500))
    raw_text = db.Column(db.Text)
    diff_text = db.Column(db.Text)
    source_url = db.Column(db.String(1000))
    content_hash = db.Column(db.String(64), unique=True)
    status = db.Column(db.String(20), default="NEW", index=True)
    collected_at = db.Column(db.DateTime, default=now)
    source = db.relationship("LawSource")
    analyses = db.relationship("LawAnalysis", back_populates="law_change",
                               order_by="LawAnalysis.version.desc()", cascade="all, delete-orphan")

    @property
    def latest_analysis(self):
        return self.analyses[0] if self.analyses else None

    @property
    def approved_analysis(self):
        for a in self.analyses:
            if a.review_status in ("APPROVED", "MODIFIED"):
                return a
        return None


class LawAnalysis(db.Model):
    __tablename__ = "law_analyses"
    id = db.Column(db.Integer, primary_key=True)
    law_change_id = db.Column(db.Integer, db.ForeignKey("law_changes.id"), nullable=False)
    version = db.Column(db.Integer, default=1)
    summary = db.Column(db.Text)
    before_after = db.Column(db.JSON, default=list)
    categories = db.Column(db.JSON, default=list)
    impact_level = db.Column(db.String(10))
    impact_reason = db.Column(db.Text)
    effective_date = db.Column(db.Date)
    parameters = db.Column(db.JSON, default=list)
    conditions = db.Column(db.JSON, default=dict)
    citations = db.Column(db.JSON, default=list)
    confidence = db.Column(db.Float)
    model_name = db.Column(db.String(100))
    prompt_version = db.Column(db.String(20))
    review_status = db.Column(db.String(20), default="PENDING")
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    reviewed_at = db.Column(db.DateTime)
    review_note = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=now)
    law_change = db.relationship("LawChange", back_populates="analyses")
    reviewer = db.relationship("User")


class LegalParameter(db.Model):
    __tablename__ = "legal_parameters"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), nullable=False, index=True)
    value = db.Column(db.String(50), nullable=False)  # Decimal 문자열
    effective_from = db.Column(db.Date, nullable=False)
    note = db.Column(db.String(300))
    law_analysis_id = db.Column(db.Integer, db.ForeignKey("law_analyses.id"))
    __table_args__ = (db.UniqueConstraint("code", "effective_from"),)


# ---------------- M3 고객사 ----------------
class Client(db.Model):
    __tablename__ = "clients"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    biz_reg_no = db.Column(db.String(20), unique=True)
    industry_code = db.Column(db.String(10))   # KSIC 대분류/세분류 코드
    industry_name = db.Column(db.String(100))
    employee_count = db.Column(db.Integer, default=0)
    region = db.Column(db.String(100))
    status = db.Column(db.String(20), default="ACTIVE")
    memo = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=now)
    consultants = db.relationship("User", secondary=client_assignments, back_populates="clients")
    pay_rules = db.relationship("PayRule", back_populates="client", order_by="PayRule.effective_from.desc()",
                                cascade="all, delete-orphan")
    wage_items = db.relationship("WageItem", back_populates="client", order_by="WageItem.sort_order",
                                 cascade="all, delete-orphan")
    erp_profile = db.relationship("ErpProfile", back_populates="client", uselist=False, cascade="all, delete-orphan")
    snapshots = db.relationship("PayrollSnapshot", back_populates="client",
                                order_by="PayrollSnapshot.base_month.desc()", cascade="all, delete-orphan")

    @property
    def current_rule(self):
        return self.pay_rules[0] if self.pay_rules else None

    @property
    def latest_snapshot(self):
        return self.snapshots[0] if self.snapshots else None


class PayRule(db.Model):
    __tablename__ = "pay_rules"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    effective_from = db.Column(db.Date, default=date.today)
    pay_day = db.Column(db.Integer, default=25)
    pay_period = db.Column(db.String(100), default="전월 1일 ~ 말일")
    wage_type = db.Column(db.String(20), default="MONTHLY")
    weekly_hours = db.Column(db.Float, default=40)
    monthly_base_hours = db.Column(db.Float, default=209)
    is_inclusive_wage = db.Column(db.Boolean, default=False)
    shift_type = db.Column(db.String(50))
    iaci_rate = db.Column(db.String(10))      # 업종별 산재요율 (비우면 기본값)
    rounding_unit = db.Column(db.Integer, default=10)  # 원 단위 절사
    rule_text = db.Column(db.Text)           # 취업규칙/급여규정 원문
    client = db.relationship("Client", back_populates="pay_rules")


class WageItem(db.Model):
    __tablename__ = "wage_items"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    code = db.Column(db.String(30), nullable=False)
    name = db.Column(db.String(100), nullable=False)
    is_fixed = db.Column(db.Boolean, default=True)
    in_ordinary_wage = db.Column(db.Boolean, default=True)
    in_min_wage = db.Column(db.Boolean, default=True)
    taxable = db.Column(db.Boolean, default=True)
    nontax_type = db.Column(db.String(20))   # MEAL / CHILDCARE / None
    is_base = db.Column(db.Boolean, default=False)  # 기본급 (최저임금 미달 시 조정 대상)
    sort_order = db.Column(db.Integer, default=0)
    client = db.relationship("Client", back_populates="wage_items")
    __table_args__ = (db.UniqueConstraint("client_id", "code"),)


class ErpProfile(db.Model):
    __tablename__ = "erp_profiles"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, unique=True)
    erp_vendor = db.Column(db.String(100))
    erp_version = db.Column(db.String(50))
    integration_type = db.Column(db.String(20), default="EXCEL")
    column_mapping = db.Column(db.JSON, default=dict)
    contact_name = db.Column(db.String(100))
    contact_email = db.Column(db.String(200))
    client = db.relationship("Client", back_populates="erp_profile")


class PayrollSnapshot(db.Model):
    __tablename__ = "payroll_snapshots"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    base_month = db.Column(db.String(7), nullable=False)
    uploaded_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    file_name = db.Column(db.String(300))
    row_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=now)
    client = db.relationship("Client", back_populates="snapshots")
    records = db.relationship("EmployeePayRecord", back_populates="snapshot", cascade="all, delete-orphan")
    __table_args__ = (db.UniqueConstraint("client_id", "base_month"),)


class EmployeePayRecord(db.Model):
    __tablename__ = "employee_pay_records"
    id = db.Column(db.Integer, primary_key=True)
    snapshot_id = db.Column(db.Integer, db.ForeignKey("payroll_snapshots.id"), nullable=False)
    emp_key = db.Column(db.String(50), nullable=False)
    department = db.Column(db.String(100))
    job_grade = db.Column(db.String(50))
    employment_type = db.Column(db.String(20), default="정규직")
    weekly_hours = db.Column(db.Float)
    items = db.Column(db.JSON, nullable=False, default=dict)
    ot_hours = db.Column(db.Float, default=0)
    night_hours = db.Column(db.Float, default=0)
    holiday_hours = db.Column(db.Float, default=0)
    dependents = db.Column(db.Integer, default=1)
    snapshot = db.relationship("PayrollSnapshot", back_populates="records")


# ---------------- M4 영향 ----------------
class ImpactAssessment(db.Model):
    __tablename__ = "impact_assessments"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, index=True)
    law_analysis_id = db.Column(db.Integer, db.ForeignKey("law_analyses.id"), nullable=False)
    applicability = db.Column(db.String(20))
    impact_level = db.Column(db.String(10), index=True)
    affected_count = db.Column(db.Integer, default=0)
    total_count = db.Column(db.Integer, default=0)
    affected_items = db.Column(db.JSON, default=list)
    required_actions = db.Column(db.JSON, default=list)
    reasons = db.Column(db.JSON, default=list)
    due_date = db.Column(db.Date)
    ai_comment = db.Column(db.Text)
    override_reason = db.Column(db.Text)
    is_stale = db.Column(db.Boolean, default=False)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    client = db.relationship("Client")
    analysis = db.relationship("LawAnalysis")
    __table_args__ = (db.UniqueConstraint("client_id", "law_analysis_id"),)


# ---------------- M5 시뮬레이션 ----------------
class Simulation(db.Model):
    __tablename__ = "simulations"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    snapshot_id = db.Column(db.Integer, db.ForeignKey("payroll_snapshots.id"), nullable=False)
    name = db.Column(db.String(200))
    scenario = db.Column(db.JSON, default=dict)
    status = db.Column(db.String(20), default="PENDING")
    summary = db.Column(db.JSON, default=dict)
    engine_version = db.Column(db.String(20))
    error_message = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=now)
    client = db.relationship("Client")
    snapshot = db.relationship("PayrollSnapshot")
    results = db.relationship("SimulationResult", back_populates="simulation", cascade="all, delete-orphan")


class SimulationResult(db.Model):
    __tablename__ = "simulation_results"
    id = db.Column(db.Integer, primary_key=True)
    simulation_id = db.Column(db.Integer, db.ForeignKey("simulations.id"), nullable=False)
    emp_key = db.Column(db.String(50))
    department = db.Column(db.String(100))
    job_grade = db.Column(db.String(50))
    before_json = db.Column(db.JSON)
    after_json = db.Column(db.JSON)
    diff_total = db.Column(db.String(30))
    simulation = db.relationship("Simulation", back_populates="results")


# ---------------- M6 문서 ----------------
class DocTemplate(db.Model):
    __tablename__ = "doc_templates"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    audience = db.Column(db.String(100))
    body = db.Column(db.Text)   # Jinja2 템플릿 본문
    version = db.Column(db.Integer, default=1)


class GeneratedDocument(db.Model):
    __tablename__ = "generated_documents"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False)
    template_id = db.Column(db.Integer, db.ForeignKey("doc_templates.id"))
    law_analysis_id = db.Column(db.Integer, db.ForeignKey("law_analyses.id"))
    simulation_id = db.Column(db.Integer, db.ForeignKey("simulations.id"))
    title = db.Column(db.String(300))
    content = db.Column(db.Text)
    file_docx = db.Column(db.String(500))
    file_xlsx = db.Column(db.String(500))
    status = db.Column(db.String(20), default="DRAFT")
    version = db.Column(db.Integer, default=1)
    history = db.Column(db.JSON, default=list)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)
    client = db.relationship("Client")
    template = db.relationship("DocTemplate")
    analysis = db.relationship("LawAnalysis")
    simulation = db.relationship("Simulation")


# ---------------- M7 조치 ----------------
class ActionItem(db.Model):
    __tablename__ = "action_items"
    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, index=True)
    impact_assessment_id = db.Column(db.Integer, db.ForeignKey("impact_assessments.id"))
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text)
    assignee_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    priority = db.Column(db.String(10), default="MEDIUM")
    due_date = db.Column(db.Date, index=True)
    status = db.Column(db.String(20), default="TODO", index=True)
    completed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=now)
    client = db.relationship("Client")
    assignee = db.relationship("User")
    impact = db.relationship("ImpactAssessment")
    comments = db.relationship("ActionComment", back_populates="action", order_by="ActionComment.created_at",
                               cascade="all, delete-orphan")

    @property
    def is_overdue(self):
        return self.due_date and self.due_date < date.today() and self.status not in ("DONE", "NOT_APPLICABLE")


class ActionComment(db.Model):
    __tablename__ = "action_comments"
    id = db.Column(db.Integer, primary_key=True)
    action_item_id = db.Column(db.Integer, db.ForeignKey("action_items.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    body = db.Column(db.Text)
    attachment_path = db.Column(db.String(500))
    status_from = db.Column(db.String(20))
    status_to = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, default=now)
    action = db.relationship("ActionItem", back_populates="comments")
    user = db.relationship("User")


# ---------------- 공통 ----------------
class AiCallLog(db.Model):
    __tablename__ = "ai_call_logs"
    id = db.Column(db.Integer, primary_key=True)
    purpose = db.Column(db.String(30))
    ref_table = db.Column(db.String(50))
    ref_id = db.Column(db.Integer)
    model_name = db.Column(db.String(100))
    prompt_version = db.Column(db.String(20))
    input_tokens = db.Column(db.Integer)
    output_tokens = db.Column(db.Integer)
    latency_ms = db.Column(db.Integer)
    success = db.Column(db.Boolean)
    error_message = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=now)


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    type = db.Column(db.String(30))
    message = db.Column(db.String(500))
    link = db.Column(db.String(300))
    dedupe_key = db.Column(db.String(200), index=True)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=now)


class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer)
    action = db.Column(db.String(50))
    table_name = db.Column(db.String(50))
    record_id = db.Column(db.Integer)
    before_json = db.Column(db.JSON)
    after_json = db.Column(db.JSON)
    ip = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=now)


class AppState(db.Model):
    """간단한 키-값 저장 (예: 마지막 알림 생성일)."""
    __tablename__ = "app_state"
    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.String(500))
