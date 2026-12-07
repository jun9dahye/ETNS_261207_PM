"""REST API (JSON). 로그인 세션 인증. PRD 8장."""
from flask import Blueprint, jsonify, request, abort
from flask_login import login_required, current_user

from ..extensions import db
from ..models import LawChange, Simulation, ActionItem, ImpactAssessment, Client
from ..services import collectors, impact
from ..services.ai import analyze_law_change
from ..utils import get_client_or_403, visible_clients_query, parse_date, can_edit, audit
from .dashboard import dashboard_data
from .impacts import matrix_data

bp = Blueprint("api", __name__, url_prefix="/api")


def ok(data):
    return jsonify({"success": True, "data": data, "error": None})


def err(code, msg, status=400):
    return jsonify({"success": False, "data": None, "error": {"code": code, "message": msg}}), status


@bp.errorhandler(403)
def _403(e):
    return err("FORBIDDEN", "권한이 없습니다.", 403)


@bp.errorhandler(404)
def _404(e):
    return err("NOT_FOUND", "대상을 찾을 수 없습니다.", 404)


def law_json(lc, full=False):
    a = lc.latest_analysis
    d = dict(id=lc.id, law_name=lc.law_name, title=lc.title, change_type=lc.change_type, status=lc.status,
             effective_date=lc.effective_date.isoformat() if lc.effective_date else None,
             categories=a.categories if a else [], impact_level=a.impact_level if a else None)
    if full:
        d.update(raw_text=lc.raw_text, source_url=lc.source_url,
                 analysis=None if not a else dict(id=a.id, version=a.version, summary=a.summary, parameters=a.parameters,
                                                  conditions=a.conditions, citations=a.citations,
                                                  review_status=a.review_status, model=a.model_name))
    return d


@bp.get("/laws")
@login_required
def laws():
    q = LawChange.query
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    if request.args.get("from"):
        q = q.filter(LawChange.effective_date >= parse_date(request.args["from"]))
    if request.args.get("to"):
        q = q.filter(LawChange.effective_date <= parse_date(request.args["to"]))
    items = [law_json(x) for x in q.order_by(LawChange.collected_at.desc()).limit(500)]
    if request.args.get("category"):
        items = [i for i in items if request.args["category"] in i["categories"]]
    if request.args.get("impact"):
        items = [i for i in items if i["impact_level"] == request.args["impact"]]
    return ok(items)


@bp.get("/laws/<int:lid>")
@login_required
def law(lid):
    return ok(law_json(db.session.get(LawChange, lid) or abort(404), full=True))


@bp.post("/laws/<int:lid>/analyze")
@login_required
def law_analyze(lid):
    if current_user.role == "VIEWER":
        abort(403)
    a = analyze_law_change(db.session.get(LawChange, lid) or abort(404))
    return ok({"analysis_id": a.id if a else None})


@bp.post("/collect/run")
@login_required
def collect_run():
    if current_user.role != "ADMIN":
        abort(403)
    runs, new = collectors.run_all(analyze=True)
    return ok({"runs": [{"source": r.source.name, "status": r.status, "new": r.new_count, "error": r.error_message}
                        for r in runs], "new_count": len(new)})


@bp.get("/clients")
@login_required
def clients():
    return ok([dict(id=c.id, name=c.name, industry_code=c.industry_code, employee_count=c.employee_count,
                    status=c.status) for c in visible_clients_query().order_by(Client.name)])


@bp.get("/impacts/matrix")
@login_required
def matrix():
    cs, ans, cells = matrix_data()
    return ok({"clients": [{"id": c.id, "name": c.name} for c in cs],
               "laws": [{"analysis_id": a.id, "law_name": a.law_change.law_name,
                         "effective_date": a.effective_date.isoformat() if a.effective_date else None} for a in ans],
               "cells": [{"client_id": k[0], "analysis_id": k[1], "impact_level": v.impact_level,
                          "affected": v.affected_count, "id": v.id} for k, v in cells.items()]})


@bp.post("/impacts/run")
@login_required
def impacts_run():
    if not can_edit():
        abort(403)
    body = request.get_json(silent=True) or {}
    if body.get("client_id"):
        res = impact.run_for_client(get_client_or_403(int(body["client_id"])), use_ai=False, user_id=current_user.id)
    else:
        res = []
        for c in visible_clients_query().filter_by(status="ACTIVE"):
            res += impact.run_for_client(c, use_ai=False, user_id=current_user.id)
    return ok({"count": len(res)})


@bp.get("/simulations/<int:sid>")
@login_required
def simulation(sid):
    s = db.session.get(Simulation, sid) or abort(404)
    get_client_or_403(s.client_id)
    return ok({"id": s.id, "name": s.name, "status": s.status, "scenario": s.scenario, "summary": s.summary})


@bp.get("/actions")
@login_required
def actions():
    ids = [c.id for c in visible_clients_query()]
    q = ActionItem.query.filter(ActionItem.client_id.in_(ids))
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    return ok([dict(id=a.id, client=a.client.name, title=a.title, status=a.status, priority=a.priority,
                    due_date=a.due_date.isoformat() if a.due_date else None, overdue=bool(a.is_overdue),
                    assignee=a.assignee.name if a.assignee else None) for a in q])


@bp.patch("/actions/<int:aid>")
@login_required
def action_patch(aid):
    if not can_edit():
        abort(403)
    a = db.session.get(ActionItem, aid) or abort(404)
    get_client_or_403(a.client_id)
    body = request.get_json(silent=True) or {}
    from .actions import change_status
    if "assignee_id" in body:
        a.assignee_id = body["assignee_id"]
    if body.get("status"):
        change_status(a, body["status"], body.get("comment"))
    db.session.commit()
    return ok({"id": a.id, "status": a.status})


@bp.get("/dashboard/summary")
@login_required
def summary():
    d = dashboard_data()
    return ok(dict(new_week=d["new_week"], pending_analysis=d["pending_analysis"], pending_review=d["pending_review"],
                   high_client_count=d["high_client_count"], action_total=d["action_total"],
                   action_done=d["action_done"], progress=d["progress"], overdue_count=len(d["overdue"]),
                   upcoming=[{"law": a.law_change.law_name, "effective_date": a.effective_date.isoformat()}
                             for a in d["upcoming"]], months=d["months"], trend=d["trend_series"]))


_ = (ImpactAssessment, audit)  # noqa
