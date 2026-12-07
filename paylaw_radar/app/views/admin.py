from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user

from ..extensions import db
from ..models import User, LegalParameter, DocTemplate, AiCallLog, AuditLog, ROLES, PARAM_CODES
from ..utils import role_required, audit, parse_date, to_dec

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@login_required
@role_required("ADMIN")
def _guard():
    pass


@bp.route("/users", methods=["GET", "POST"])
def users():
    if request.method == "POST":
        f = request.form
        uid = f.get("id", type=int)
        u = db.session.get(User, uid) if uid else User()
        email = (f.get("email") or "").strip().lower()
        if not email or not f.get("name") or f.get("role") not in ROLES:
            flash("이메일·이름·역할은 필수입니다.", "danger")
            return redirect(url_for("admin.users"))
        if User.query.filter(User.email == email, User.id != (u.id or 0)).first():
            flash("이미 사용 중인 이메일입니다.", "danger")
            return redirect(url_for("admin.users"))
        u.email, u.name, u.role = email, f["name"], f["role"]
        u.active = bool(f.get("active")) if uid else True
        if f.get("password"):
            if len(f["password"]) < 8:
                flash("비밀번호는 8자 이상이어야 합니다.", "danger")
                return redirect(url_for("admin.users"))
            u.set_password(f["password"])
        elif not uid:
            flash("새 사용자는 비밀번호가 필요합니다.", "danger")
            return redirect(url_for("admin.users"))
        if u.id == current_user.id and (u.role != "ADMIN" or not u.active):
            flash("본인의 관리자 권한/활성 상태는 바꿀 수 없습니다.", "danger")
            db.session.rollback()
            return redirect(url_for("admin.users"))
        db.session.add(u)
        audit("USER_SAVE", u, after={"email": u.email, "role": u.role, "active": u.active})
        db.session.commit()
        flash("저장했습니다.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/users.html", users=User.query.order_by(User.id).all(), roles=ROLES)


@bp.route("/params", methods=["GET", "POST"])
def params():
    if request.method == "POST":
        f = request.form
        if f.get("delete_id"):
            p = db.session.get(LegalParameter, int(f["delete_id"])) or abort(404)
            audit("DELETE", p, before={"code": p.code, "value": p.value})
            db.session.delete(p)
        else:
            code, eff = f.get("code"), parse_date(f.get("effective_from"))
            if code not in PARAM_CODES or not eff or not f.get("value"):
                flash("코드·적용일·값을 확인하세요.", "danger")
                return redirect(url_for("admin.params"))
            val = str(to_dec(f["value"]))
            p = LegalParameter.query.filter_by(code=code, effective_from=eff).first() or \
                LegalParameter(code=code, effective_from=eff)
            p.value, p.note = val, f.get("note")
            db.session.add(p)
            audit("PARAM_SAVE", p, after={"code": code, "value": val, "from": eff.isoformat()})
        db.session.commit()
        flash("저장했습니다.", "success")
        return redirect(url_for("admin.params"))
    rows = LegalParameter.query.order_by(LegalParameter.code, LegalParameter.effective_from.desc()).all()
    return render_template("admin/params.html", rows=rows, codes=PARAM_CODES)


@bp.route("/templates", methods=["GET", "POST"])
def templates():
    if request.method == "POST":
        t = db.session.get(DocTemplate, request.form.get("id", type=int)) or abort(404)
        from jinja2 import TemplateSyntaxError
        from ..services.docgen import _env
        try:
            _env.from_string(request.form["body"])
        except TemplateSyntaxError as e:
            flash(f"템플릿 문법 오류: {e}", "danger")
            return redirect(url_for("admin.templates", edit=t.id))
        t.name, t.audience, t.body = request.form["name"], request.form.get("audience"), request.form["body"]
        t.version += 1
        audit("TEMPLATE_SAVE", t, after={"version": t.version})
        db.session.commit()
        flash("템플릿을 저장했습니다.", "success")
        return redirect(url_for("admin.templates"))
    edit = db.session.get(DocTemplate, request.args.get("edit", type=int)) if request.args.get("edit") else None
    return render_template("admin/templates.html", templates=DocTemplate.query.all(), edit=edit)


@bp.route("/logs")
def logs():
    ai = AiCallLog.query.order_by(AiCallLog.created_at.desc()).limit(200).all()
    au = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(300).all()
    names = {u.id: u.name for u in User.query.all()}
    tok = db.session.query(db.func.sum(AiCallLog.input_tokens), db.func.sum(AiCallLog.output_tokens)).first()
    return render_template("admin/logs.html", ai=ai, audit_rows=au, names=names, tok=tok,
                           model=current_app.config["AI_MODEL"])


@bp.route("/backup", methods=["POST"])
def backup():
    from ..scheduler import backup_db
    p = backup_db(current_app._get_current_object())
    flash(f"백업 완료: {p}" if p else "SQLite 파일 DB가 아니어서 백업하지 않았습니다.", "info")
    return redirect(url_for("admin.logs"))
