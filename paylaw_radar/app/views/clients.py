import csv
import io
import os
import re
import uuid

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user
from sqlalchemy import or_

from ..extensions import db
from ..models import (Client, PayRule, WageItem, ErpProfile, PayrollSnapshot, EmployeePayRecord, User,
                      ImpactAssessment, Simulation, GeneratedDocument, ActionItem)
from ..services import impact
from ..services.ai import extract_pay_rules, AIError
from ..utils import role_required, audit, get_client_or_403, visible_clients_query, parse_date, snapshot, can_edit

bp = Blueprint("clients", __name__, url_prefix="/clients")

FIXED_FIELDS = {
    "emp_key": ["사번", "사원번호", "직원번호", "emp_key", "ID"],
    "department": ["부서", "부서명", "department"],
    "job_grade": ["직급", "직위", "job_grade"],
    "employment_type": ["고용형태", "employment_type"],
    "weekly_hours": ["주소정근로시간", "주근로시간", "weekly_hours"],
    "ot_hours": ["연장시간", "연장근로시간", "ot_hours"],
    "night_hours": ["야간시간", "야간근로시간", "night_hours"],
    "holiday_hours": ["휴일시간", "휴일근로시간", "holiday_hours"],
    "dependents": ["부양가족수", "공제대상가족수", "dependents"],
}
FIXED_LABELS = {"emp_key": "사번(필수)", "department": "부서", "job_grade": "직급", "employment_type": "고용형태",
                "weekly_hours": "주 소정근로시간", "ot_hours": "월 연장근로시간", "night_hours": "월 야간근로시간",
                "holiday_hours": "월 휴일근로시간", "dependents": "부양가족 수"}
RRN = re.compile(r"\b\d{6}-?[1-4]\d{6}\b")
BLOCKED_HEADERS = ["주민", "계좌", "주소", "전화", "휴대폰", "이메일"]


def require_edit():
    if not can_edit():
        abort(403)


@bp.route("/")
@login_required
def index():
    q = visible_clients_query()
    f = request.args
    if f.get("q"):
        q = q.filter(or_(Client.name.like(f"%{f['q']}%"), Client.biz_reg_no.like(f"%{f['q']}%")))
    if f.get("industry"):
        q = q.filter(Client.industry_code.like(f"{f['industry']}%"))
    if f.get("size") == "S":
        q = q.filter(Client.employee_count < 50)
    elif f.get("size") == "M":
        q = q.filter(Client.employee_count.between(50, 299))
    elif f.get("size") == "L":
        q = q.filter(Client.employee_count >= 300)
    if f.get("consultant"):
        q = q.filter(Client.consultants.any(id=int(f["consultant"])))
    clients = q.order_by(Client.name).all()
    levels = {}
    for c in clients:
        levels[c.id] = impact.max_level([ia.impact_level for ia in ImpactAssessment.query.filter_by(client_id=c.id)])
    return render_template("clients/list.html", clients=clients, f=f, levels=levels,
                           consultants=User.query.filter_by(role="CONSULTANT").all())


@bp.route("/new", methods=["GET", "POST"])
@login_required
@role_required("ADMIN", "CONSULTANT")
def new():
    return edit(None)


@bp.route("/<int:cid>/edit", methods=["GET", "POST"])
@login_required
@role_required("ADMIN", "CONSULTANT")
def edit(cid):
    c = get_client_or_403(cid) if cid else Client()
    if request.method == "POST":
        f = request.form
        before = snapshot(c) if cid else None
        biz = (f.get("biz_reg_no") or "").strip() or None
        dup = Client.query.filter(Client.biz_reg_no == biz, Client.id != (c.id or 0)).first() if biz else None
        if not f.get("name") or dup:
            flash("회사명은 필수이며, 사업자번호는 중복될 수 없습니다.", "danger")
            return render_template("clients/form.html", c=c, users=User.query.filter_by(role="CONSULTANT").all())
        c.name, c.biz_reg_no = f["name"].strip(), biz
        c.industry_code, c.industry_name = f.get("industry_code"), f.get("industry_name")
        c.employee_count = int(f.get("employee_count") or 0)
        c.region, c.status, c.memo = f.get("region"), f.get("status", "ACTIVE"), f.get("memo")
        if current_user.role == "ADMIN":
            ids = [int(i) for i in f.getlist("consultants")]
            c.consultants = User.query.filter(User.id.in_(ids)).all() if ids else []
        elif not cid:
            c.consultants = [current_user]
        if not cid:
            db.session.add(c)
            db.session.flush()
            db.session.add(PayRule(client_id=c.id))
            for i, (code, name, base, nt) in enumerate([("BASE", "기본급", True, None), ("MEAL", "식대", False, "MEAL")]):
                db.session.add(WageItem(client_id=c.id, code=code, name=name, is_base=base, sort_order=i,
                                        taxable=nt is None, nontax_type=nt))
        else:
            impact.mark_stale(c)
        audit("UPDATE" if cid else "CREATE", c, before=before, after=snapshot(c))
        db.session.commit()
        flash("저장했습니다.", "success")
        return redirect(url_for("clients.detail", cid=c.id))
    return render_template("clients/form.html", c=c, users=User.query.filter_by(role="CONSULTANT").all())


@bp.route("/<int:cid>")
@login_required
def detail(cid):
    c = get_client_or_403(cid)
    tab = request.args.get("tab", "overview")
    ias = (ImpactAssessment.query.filter_by(client_id=cid)
           .order_by(ImpactAssessment.due_date.desc()).all())
    sims = Simulation.query.filter_by(client_id=cid).order_by(Simulation.created_at.desc()).all()
    docs = GeneratedDocument.query.filter_by(client_id=cid).order_by(GeneratedDocument.created_at.desc()).all()
    acts = ActionItem.query.filter_by(client_id=cid).order_by(ActionItem.due_date).all()
    open_acts = [a for a in acts if a.status not in ("DONE", "NOT_APPLICABLE")]
    return render_template("clients/detail.html", c=c, tab=tab, ias=ias, sims=sims, docs=docs, acts=acts,
                           open_acts=open_acts, rule=c.current_rule or PayRule(), erp=c.erp_profile or ErpProfile())


@bp.route("/<int:cid>/rule", methods=["POST"])
@login_required
def save_rule(cid):
    require_edit()
    c = get_client_or_403(cid)
    f = request.form
    eff = parse_date(f.get("effective_from"))
    r = c.current_rule
    if not r or (eff and r.effective_from and eff > r.effective_from and f.get("new_version")):
        r = PayRule(client_id=c.id)
        db.session.add(r)
    before = snapshot(r) if r.id else None
    r.effective_from = eff or r.effective_from
    r.pay_day = int(f.get("pay_day") or 25)
    r.pay_period = f.get("pay_period")
    r.wage_type = f.get("wage_type", "MONTHLY")
    r.weekly_hours = float(f.get("weekly_hours") or 40)
    r.monthly_base_hours = float(f.get("monthly_base_hours") or 209)
    r.is_inclusive_wage = bool(f.get("is_inclusive_wage"))
    r.shift_type = f.get("shift_type")
    r.iaci_rate = f.get("iaci_rate") or None
    r.rounding_unit = int(f.get("rounding_unit") or 10)
    r.rule_text = f.get("rule_text")
    impact.mark_stale(c)
    audit("UPDATE", r, before=before, after=snapshot(r))
    db.session.commit()
    flash("급여 규정을 저장했습니다.", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="rule"))


@bp.route("/<int:cid>/rule/extract", methods=["POST"])
@login_required
def extract_rule(cid):
    require_edit()
    c = get_client_or_403(cid)
    text = request.form.get("rule_text") or (c.current_rule.rule_text if c.current_rule else "")
    up = request.files.get("rule_file")
    if up and up.filename:
        text = read_rule_file(up) or text
    if not text:
        flash("취업규칙 본문을 입력하거나 파일(.txt/.docx)을 올려 주세요.", "warning")
        return redirect(url_for("clients.detail", cid=cid, tab="rule"))
    try:
        data = extract_pay_rules(text)
    except AIError as e:
        flash(f"자동 추출 실패: {e}", "danger")
        return redirect(url_for("clients.detail", cid=cid, tab="rule"))
    db.session.commit()
    return render_template("clients/extract_preview.html", c=c, data=data, text=text)


def read_rule_file(up):
    name = up.filename.lower()
    raw = up.read()
    if name.endswith(".txt"):
        for enc in ("utf-8", "cp949"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
    if name.endswith(".docx"):
        from docx import Document
        return "\n".join(p.text for p in Document(io.BytesIO(raw)).paragraphs)
    flash("지원 형식: .txt, .docx (HWP/PDF는 텍스트로 변환 후 붙여넣기)", "warning")
    return None


@bp.route("/<int:cid>/rule/extract/apply", methods=["POST"])
@login_required
def apply_extract(cid):
    require_edit()
    c = get_client_or_403(cid)
    import json
    data = json.loads(request.form["data"])
    r = c.current_rule or PayRule(client_id=c.id)
    db.session.add(r)
    for k in ("pay_day", "pay_period", "wage_type", "weekly_hours", "monthly_base_hours", "is_inclusive_wage", "shift_type"):
        if data.get(k) not in (None, ""):
            setattr(r, k, data[k])
    r.rule_text = request.form.get("text") or r.rule_text
    existing = {w.code for w in c.wage_items}
    for i, w in enumerate(data.get("wage_items") or []):
        code = re.sub(r"[^A-Z0-9_]", "", str(w.get("code", "")).upper()) or f"ITEM{i}"
        if code in existing or not w.get("name"):
            continue
        db.session.add(WageItem(client_id=c.id, code=code, name=w["name"], is_fixed=bool(w.get("is_fixed", True)),
                                in_ordinary_wage=bool(w.get("in_ordinary_wage", True)),
                                in_min_wage=bool(w.get("in_min_wage", True)), taxable=bool(w.get("taxable", True)),
                                nontax_type=w.get("nontax_type") if w.get("nontax_type") in ("MEAL", "CHILDCARE") else None,
                                is_base=bool(w.get("is_base")), sort_order=len(existing) + i))
        existing.add(code)
    impact.mark_stale(c)
    audit("AI_RULE_APPLY", c)
    db.session.commit()
    flash("추출 결과를 반영했습니다. 내용을 꼭 확인하세요.", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="rule"))


@bp.route("/<int:cid>/wage-items", methods=["POST"])
@login_required
def save_wage_item(cid):
    require_edit()
    c = get_client_or_403(cid)
    f = request.form
    wid = f.get("id")
    w = db.session.get(WageItem, int(wid)) if wid else WageItem(client_id=c.id, sort_order=len(c.wage_items))
    if w.client_id != c.id:
        abort(403)
    code = re.sub(r"[^A-Z0-9_]", "", (f.get("code") or "").upper())
    if not code or not f.get("name"):
        flash("코드(영문 대문자)와 항목명은 필수입니다.", "danger")
        return redirect(url_for("clients.detail", cid=cid, tab="wage"))
    if WageItem.query.filter(WageItem.client_id == c.id, WageItem.code == code, WageItem.id != (w.id or 0)).first():
        flash("이미 있는 코드입니다.", "danger")
        return redirect(url_for("clients.detail", cid=cid, tab="wage"))
    w.code, w.name = code, f["name"]
    w.is_fixed = bool(f.get("is_fixed"))
    w.in_ordinary_wage = bool(f.get("in_ordinary_wage"))
    w.in_min_wage = bool(f.get("in_min_wage"))
    w.nontax_type = f.get("nontax_type") or None
    w.taxable = not bool(w.nontax_type) and not f.get("nontax_other")
    w.is_base = bool(f.get("is_base"))
    if w.is_base:
        for o in c.wage_items:
            if o is not w:
                o.is_base = False
    db.session.add(w)
    impact.mark_stale(c)
    audit("UPDATE" if wid else "CREATE", w)
    db.session.commit()
    flash("임금 항목을 저장했습니다.", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="wage"))


@bp.route("/<int:cid>/wage-items/<int:wid>/delete", methods=["POST"])
@login_required
def delete_wage_item(cid, wid):
    require_edit()
    c = get_client_or_403(cid)
    w = WageItem.query.filter_by(id=wid, client_id=c.id).first_or_404()
    audit("DELETE", w, before=snapshot(w))
    db.session.delete(w)
    impact.mark_stale(c)
    db.session.commit()
    return redirect(url_for("clients.detail", cid=cid, tab="wage"))


@bp.route("/<int:cid>/erp", methods=["POST"])
@login_required
def save_erp(cid):
    require_edit()
    c = get_client_or_403(cid)
    e = c.erp_profile or ErpProfile(client_id=c.id, column_mapping={})
    f = request.form
    e.erp_vendor, e.erp_version = f.get("erp_vendor"), f.get("erp_version")
    e.integration_type = f.get("integration_type", "EXCEL")
    e.contact_name, e.contact_email = f.get("contact_name"), f.get("contact_email")
    db.session.add(e)
    audit("UPDATE", e)
    db.session.commit()
    flash("ERP 정보를 저장했습니다.", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="erp"))


# ---------------- 급여 데이터 업로드 ----------------
def read_table(path):
    if path.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        rows = [list(r) for r in wb.active.iter_rows(values_only=True)]
        wb.close()
    else:
        raw = open(path, "rb").read()
        for enc in ("utf-8-sig", "cp949"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(v not in (None, "") for v in r)]
    if not rows:
        return [], []
    headers = [str(h).strip() if h is not None else "" for h in rows[0]]
    return headers, rows[1:]


def guess_mapping(headers, client, saved):
    m = {"fixed": {}, "items": {}}
    saved = saved or {}
    for field, names in FIXED_FIELDS.items():
        pref = saved.get("fixed", {}).get(field)
        m["fixed"][field] = pref if pref in headers else next((h for h in headers if h in names), "")
    for w in client.wage_items:
        pref = saved.get("items", {}).get(w.code)
        m["items"][w.code] = pref if pref in headers else next((h for h in headers if h in (w.name, w.code)), "")
    return m


@bp.route("/<int:cid>/upload", methods=["GET", "POST"])
@login_required
def upload(cid):
    require_edit()
    c = get_client_or_403(cid)
    if request.method == "POST" and "file" in request.files:
        up = request.files["file"]
        ext = os.path.splitext(up.filename or "")[1].lower()
        if ext not in (".xlsx", ".xlsm", ".csv"):
            flash("xlsx 또는 csv 파일만 업로드할 수 있습니다.", "danger")
            return redirect(url_for("clients.upload", cid=cid))
        token = uuid.uuid4().hex + ext
        path = os.path.join(current_app.config["STORAGE_DIR"], "uploads", token)
        up.save(path)
        headers, rows = read_table(path)
        blocked = [h for h in headers if any(b in h for b in BLOCKED_HEADERS)]
        if blocked or any(RRN.search(str(v)) for r in rows[:500] for v in r if v):
            os.remove(path)
            flash(f"개인정보(주민번호·계좌·연락처 등) 컬럼/값이 감지되어 업로드를 거부했습니다. {blocked}", "danger")
            return redirect(url_for("clients.upload", cid=cid))
        mapping = guess_mapping(headers, c, (c.erp_profile.column_mapping if c.erp_profile else {}))
        return render_template("clients/upload_map.html", c=c, headers=headers, preview=rows[:5], token=token,
                               mapping=mapping, filename=up.filename, row_count=len(rows),
                               fixed_labels=FIXED_LABELS, base_month=request.form.get("base_month"))
    return render_template("clients/upload.html", c=c)


@bp.route("/<int:cid>/upload/import", methods=["POST"])
@login_required
def upload_import(cid):
    require_edit()
    c = get_client_or_403(cid)
    f = request.form
    token = os.path.basename(f["token"])
    path = os.path.join(current_app.config["STORAGE_DIR"], "uploads", token)
    if not os.path.exists(path):
        flash("업로드 파일이 만료되었습니다. 다시 올려 주세요.", "danger")
        return redirect(url_for("clients.upload", cid=cid))
    base_month = f.get("base_month", "")
    if not re.fullmatch(r"\d{4}-\d{2}", base_month):
        flash("기준월은 YYYY-MM 형식이어야 합니다.", "danger")
        return redirect(url_for("clients.upload", cid=cid))
    mapping = {"fixed": {k: f.get(f"fixed_{k}", "") for k in FIXED_FIELDS},
               "items": {w.code: f.get(f"item_{w.code}", "") for w in c.wage_items}}
    if not mapping["fixed"]["emp_key"]:
        flash("사번 컬럼 매핑은 필수입니다.", "danger")
        return redirect(url_for("clients.upload", cid=cid))
    headers, rows = read_table(path)
    idx = {h: i for i, h in enumerate(headers)}
    records, errors, seen = [], [], set()

    def cell(row, col):
        if not col or col not in idx or idx[col] >= len(row):
            return None
        v = row[idx[col]]
        return None if v in ("", None) else v

    def num(v, label, rown, allow_none=True):
        if v is None:
            return None if allow_none else 0
        try:
            x = float(str(v).replace(",", ""))
        except ValueError:
            errors.append((rown, f"{label}: 숫자가 아님 ('{v}')"))
            return "ERR"
        if x < 0:
            errors.append((rown, f"{label}: 음수"))
            return "ERR"
        return x

    for n, row in enumerate(rows, start=2):
        ek = cell(row, mapping["fixed"]["emp_key"])
        if ek is None:
            errors.append((n, "사번 누락"))
            continue
        ek = str(ek).strip()
        if ek in seen:
            errors.append((n, f"중복 사번 {ek}"))
            continue
        items, bad = {}, False
        for code, col in mapping["items"].items():
            v = num(cell(row, col), code, n)
            if v == "ERR":
                bad = True
            elif v is not None:
                items[code] = str(int(v))
        vals = {}
        for k in ("weekly_hours", "ot_hours", "night_hours", "holiday_hours", "dependents"):
            v = num(cell(row, mapping["fixed"][k]), FIXED_LABELS[k], n)
            if v == "ERR":
                bad = True
            vals[k] = v
        if bad:
            continue
        if not items:
            errors.append((n, "임금 항목 값이 하나도 없음"))
            continue
        seen.add(ek)
        records.append(dict(emp_key=ek, department=cell(row, mapping["fixed"]["department"]),
                            job_grade=cell(row, mapping["fixed"]["job_grade"]),
                            employment_type=cell(row, mapping["fixed"]["employment_type"]) or "정규직",
                            weekly_hours=vals["weekly_hours"], ot_hours=vals["ot_hours"] or 0,
                            night_hours=vals["night_hours"] or 0, holiday_hours=vals["holiday_hours"] or 0,
                            dependents=int(vals["dependents"] or 1), items=items))
    if errors and not f.get("confirm"):
        return render_template("clients/upload_result.html", c=c, errors=errors, ok=len(records), form=f,
                               total=len(rows))
    if not records:
        flash("가져올 정상 행이 없습니다.", "danger")
        return redirect(url_for("clients.upload", cid=cid))
    snap = PayrollSnapshot.query.filter_by(client_id=c.id, base_month=base_month).first()
    if snap:
        EmployeePayRecord.query.filter_by(snapshot_id=snap.id).delete()
    else:
        snap = PayrollSnapshot(client_id=c.id, base_month=base_month)
        db.session.add(snap)
    snap.uploaded_by, snap.file_name, snap.row_count = current_user.id, f.get("filename"), len(records)
    db.session.flush()
    for r in records:
        db.session.add(EmployeePayRecord(snapshot_id=snap.id, **r))
    if f.get("save_mapping"):
        e = c.erp_profile or ErpProfile(client_id=c.id)
        e.column_mapping = mapping
        db.session.add(e)
    impact.mark_stale(c)
    audit("PAYROLL_UPLOAD", snap, after={"rows": len(records), "errors": len(errors), "base_month": base_month})
    db.session.commit()
    os.remove(path)
    flash(f"{base_month} 급여 데이터 {len(records)}건을 저장했습니다. (오류 {len(errors)}건 제외)", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="data"))


@bp.route("/<int:cid>/snapshots/<int:sid>")
@login_required
def snapshot_view(cid, sid):
    c = get_client_or_403(cid)
    s = PayrollSnapshot.query.filter_by(id=sid, client_id=c.id).first_or_404()
    return render_template("clients/snapshot.html", c=c, s=s)


@bp.route("/<int:cid>/snapshots/<int:sid>/delete", methods=["POST"])
@login_required
def snapshot_delete(cid, sid):
    require_edit()
    c = get_client_or_403(cid)
    s = PayrollSnapshot.query.filter_by(id=sid, client_id=c.id).first_or_404()
    if Simulation.query.filter_by(snapshot_id=s.id).count():
        flash("이 스냅샷을 사용한 시뮬레이션이 있어 삭제할 수 없습니다.", "warning")
    else:
        audit("DELETE", s, before={"base_month": s.base_month, "rows": s.row_count})
        db.session.delete(s)
        impact.mark_stale(c)
        db.session.commit()
        flash("삭제했습니다.", "info")
    return redirect(url_for("clients.detail", cid=cid, tab="data"))


@bp.route("/<int:cid>/reassess", methods=["POST"])
@login_required
def reassess(cid):
    require_edit()
    c = get_client_or_403(cid)
    res = impact.run_for_client(c, use_ai=True, user_id=current_user.id)
    flash(f"승인된 법령 {len(res)}건에 대해 영향 분석을 다시 실행했습니다.", "success")
    return redirect(url_for("clients.detail", cid=cid, tab="impact"))
