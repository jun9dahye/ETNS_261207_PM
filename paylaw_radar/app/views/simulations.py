import os
from decimal import Decimal

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file, current_app
from flask_login import login_required, current_user

from ..extensions import db
from ..models import Simulation, PayrollSnapshot, PARAM_CODES, Client
from ..services import payroll
from ..services.docgen import build_sim_xlsx, safe_name
from ..views.impacts import approved_analyses
from ..utils import audit, get_client_or_403, visible_clients_query, can_edit

bp = Blueprint("simulations", __name__, url_prefix="/simulations")


@bp.route("/")
@login_required
def index():
    ids = [c.id for c in visible_clients_query()]
    q = Simulation.query.filter(Simulation.client_id.in_(ids))
    if request.args.get("client_id"):
        q = q.filter(Simulation.client_id == int(request.args["client_id"]))
    return render_template("simulations/list.html", sims=q.order_by(Simulation.created_at.desc()).all(),
                           clients=visible_clients_query().order_by(Client.name).all())


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if not can_edit():
        abort(403)
    cid = request.values.get("client_id", type=int)
    client = get_client_or_403(cid) if cid else None
    if request.method == "POST" and client:
        f = request.form
        snap = PayrollSnapshot.query.filter_by(id=f.get("snapshot_id", type=int), client_id=client.id).first()
        if not snap:
            flash("급여 스냅샷을 선택하세요. (먼저 급여 데이터를 업로드해야 합니다)", "danger")
            return redirect(url_for("simulations.new", client_id=client.id))
        overrides = {k: f.get(f"ov_{k}") for k in PARAM_CODES if f.get(f"ov_{k}")}
        scenario = dict(analysis_ids=[int(i) for i in f.getlist("analysis_ids")], overrides=overrides,
                        strategy=f.get("strategy", "raise_base"), before_date=f.get("before_date") or None,
                        after_date=f.get("after_date") or None,
                        min_wage_increase_pct=f.get("min_wage_increase_pct") or None)
        sims = []
        pcts = [p.strip() for p in (f.get("whatif_pcts") or "").split(",") if p.strip()]
        variants = [(f.get("name") or "시뮬레이션", scenario)]
        if pcts:  # What-if: 인상률 여러 개 → 시나리오 여러 개
            variants = [(f"{f.get('name') or '가정분석'} (최저임금 +{p}%)", dict(scenario, min_wage_increase_pct=p))
                        for p in pcts]
        for name, sc in variants:
            sim = Simulation(client_id=client.id, snapshot_id=snap.id, name=name, scenario=sc, status="RUNNING",
                             created_by=current_user.id)
            db.session.add(sim)
            db.session.flush()
            try:
                payroll.run_simulation(sim)
            except Exception as e:  # noqa: BLE001
                db.session.rollback()
                sim = db.session.get(Simulation, sim.id) or sim
                sim.status, sim.error_message = "FAILED", str(e)[:1000]
                db.session.add(sim)
                db.session.commit()
                flash(f"시뮬레이션 실패: {e}", "danger")
            audit("SIMULATION_RUN", sim)
            db.session.commit()
            sims.append(sim)
        if len(sims) > 1:
            return redirect(url_for("simulations.compare", ids=",".join(str(s.id) for s in sims)))
        return redirect(url_for("simulations.detail", sid=sims[0].id))
    params_now = payroll.load_params()
    return render_template("simulations/new.html", client=client,
                           clients=visible_clients_query().order_by(Client.name).all(),
                           analyses=approved_analyses(), params_now=params_now)


@bp.route("/<int:sid>")
@login_required
def detail(sid):
    sim = db.session.get(Simulation, sid) or abort(404)
    get_client_or_403(sim.client_id)
    results = sorted(sim.results, key=lambda r: Decimal(r.diff_total or 0), reverse=True)
    return render_template("simulations/detail.html", sim=sim, s=sim.summary or {}, results=results,
                           keys=payroll.RESULT_KEYS)


@bp.route("/<int:sid>/rerun", methods=["POST"])
@login_required
def rerun(sid):
    if not can_edit():
        abort(403)
    sim = db.session.get(Simulation, sid) or abort(404)
    get_client_or_403(sim.client_id)
    payroll.run_simulation(sim)
    flash("현재 파라미터로 다시 계산했습니다.", "success")
    return redirect(url_for("simulations.detail", sid=sid))


@bp.route("/<int:sid>/export")
@login_required
def export(sid):
    sim = db.session.get(Simulation, sid) or abort(404)
    get_client_or_403(sim.client_id)
    path = os.path.join(current_app.config["STORAGE_DIR"], "exports", f"sim_{sim.id}.xlsx")
    build_sim_xlsx(sim, path)
    return send_file(path, as_attachment=True, download_name=safe_name(f"{sim.client.name}_{sim.name}") + ".xlsx")


@bp.route("/compare")
@login_required
def compare():
    ids = [int(i) for i in (request.args.get("ids") or "").split(",") if i.strip().isdigit()]
    if not ids:
        ids = [int(i) for i in request.args.getlist("id")]
    sims = [db.session.get(Simulation, i) for i in ids]
    sims = [s for s in sims if s and s.status == "DONE"]
    for s in sims:
        get_client_or_403(s.client_id)
    return render_template("simulations/compare.html", sims=sims, keys=payroll.RESULT_KEYS)


@bp.route("/<int:sid>/delete", methods=["POST"])
@login_required
def delete(sid):
    if not can_edit():
        abort(403)
    sim = db.session.get(Simulation, sid) or abort(404)
    get_client_or_403(sim.client_id)
    from ..models import GeneratedDocument
    if GeneratedDocument.query.filter_by(simulation_id=sid).count():
        flash("이 시뮬레이션을 참조하는 문서가 있어 삭제할 수 없습니다.", "warning")
        return redirect(url_for("simulations.detail", sid=sid))
    audit("DELETE", sim)
    db.session.delete(sim)
    db.session.commit()
    return redirect(url_for("simulations.index"))
