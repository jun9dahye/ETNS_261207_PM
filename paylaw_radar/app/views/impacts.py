from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from ..extensions import db
from ..models import ImpactAssessment, LawAnalysis, LawChange
from ..services import impact
from ..utils import audit, get_client_or_403, visible_clients_query, parse_date, snapshot, can_edit

bp = Blueprint("impacts", __name__, url_prefix="/impacts")


def approved_analyses():
    rows = (LawAnalysis.query.join(LawChange)
            .filter(LawAnalysis.review_status.in_(["APPROVED", "MODIFIED"]), LawChange.status == "REVIEWED")
            .order_by(LawAnalysis.effective_date.desc()).all())
    return [a for a in rows if a.law_change.approved_analysis is a]


def matrix_data(level=None):
    clients = visible_clients_query().filter_by(status="ACTIVE").order_by("name").all()
    analyses = approved_analyses()
    cells = {}
    for ia in ImpactAssessment.query.filter(ImpactAssessment.client_id.in_([c.id for c in clients])):
        cells[(ia.client_id, ia.law_analysis_id)] = ia
    if level:
        clients = [c for c in clients if any(cells.get((c.id, a.id)) and cells[(c.id, a.id)].impact_level == level
                                             for a in analyses)]
    return clients, analyses, cells


@bp.route("/")
@login_required
def matrix():
    clients, analyses, cells = matrix_data(request.args.get("level"))
    return render_template("impacts/matrix.html", clients=clients, analyses=analyses, cells=cells,
                           level=request.args.get("level"))


@bp.route("/run", methods=["POST"])
@login_required
def run_all():
    if not can_edit():
        abort(403)
    n = 0
    for c in visible_clients_query().filter_by(status="ACTIVE"):
        n += len(impact.run_for_client(c, use_ai=False, user_id=current_user.id))
    flash(f"영향 분석 {n}건을 다시 계산했습니다. (AI 의견은 상세 화면에서 개별 실행)", "success")
    return redirect(url_for("impacts.matrix"))


@bp.route("/<int:iid>")
@login_required
def detail(iid):
    ia = db.session.get(ImpactAssessment, iid) or abort(404)
    get_client_or_403(ia.client_id)
    return render_template("impacts/detail.html", ia=ia, a=ia.analysis, lc=ia.analysis.law_change)


@bp.route("/<int:iid>/edit", methods=["POST"])
@login_required
def edit(iid):
    if not can_edit():
        abort(403)
    ia = db.session.get(ImpactAssessment, iid) or abort(404)
    get_client_or_403(ia.client_id)
    f = request.form
    if not f.get("override_reason"):
        flash("판단을 수정할 때는 사유를 입력해야 합니다.", "danger")
        return redirect(url_for("impacts.detail", iid=iid))
    before = snapshot(ia, ["applicability", "impact_level", "affected_count", "required_actions", "due_date"])
    ia.applicability = f.get("applicability")
    ia.impact_level = f.get("impact_level")
    ia.affected_count = int(f.get("affected_count") or 0)
    ia.required_actions = [s.strip() for s in (f.get("required_actions") or "").splitlines() if s.strip()]
    ia.due_date = parse_date(f.get("due_date"))
    ia.override_reason = f["override_reason"]
    ia.updated_by = current_user.id
    ia.is_stale = False
    impact.create_action_drafts(ia)
    audit("IMPACT_OVERRIDE", ia, before=before,
          after=snapshot(ia, ["applicability", "impact_level", "affected_count", "required_actions", "due_date"]))
    db.session.commit()
    flash("판단을 수정했습니다.", "success")
    return redirect(url_for("impacts.detail", iid=iid))


@bp.route("/<int:iid>/rerun", methods=["POST"])
@login_required
def rerun(iid):
    if not can_edit():
        abort(403)
    ia = db.session.get(ImpactAssessment, iid) or abort(404)
    c = get_client_or_403(ia.client_id)
    ia.override_reason = None  # 수동 판단 해제 후 재계산
    impact.assess(c, ia.analysis, use_ai=True, user_id=current_user.id)
    db.session.commit()
    flash("재분석했습니다.", "success")
    return redirect(url_for("impacts.detail", iid=iid))
