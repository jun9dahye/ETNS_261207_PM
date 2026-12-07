import os
from datetime import datetime

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import login_required, current_user
from markupsafe import Markup

from ..extensions import db
from ..models import (GeneratedDocument, DocTemplate, LawAnalysis, Simulation, ImpactAssessment, Client,
                      DOC_STATUS_LABELS)
from ..services import docgen
from ..services.ai import response_options
from ..views.impacts import approved_analyses
from ..utils import audit, get_client_or_403, visible_clients_query, can_edit, can_review

bp = Blueprint("documents", __name__, url_prefix="/documents")

TRANSITIONS = {"DRAFT": ["IN_REVIEW"], "IN_REVIEW": ["APPROVED", "DRAFT"], "APPROVED": ["SENT", "DRAFT"], "SENT": []}


def build_document(client, template, analysis=None, sim=None, user_id=None, options=None):
    ia = None
    if analysis:
        ia = ImpactAssessment.query.filter_by(client_id=client.id, law_analysis_id=analysis.id).first()
    if options is None and template.code in ("DOC_IMPACT",):
        options = response_options(client, [ia] if ia else [], sim.summary if sim else None)
    ctx = dict(client=client, analysis=analysis or _EmptyAnalysis(), law=analysis.law_change if analysis else _EmptyLaw(),
               impact=ia, sim=sim.summary if sim and sim.status == "DONE" else None, simulation=sim,
               options=options or [], erp=client.erp_profile)
    content = docgen.render_content(template.body, ctx)
    title = f"[{client.name}] {template.name}" + (f" - {analysis.law_change.law_name}" if analysis else "")
    doc = GeneratedDocument(client_id=client.id, template_id=template.id, law_analysis_id=analysis.id if analysis else None,
                            simulation_id=sim.id if sim else None, title=title, content=content, status="DRAFT",
                            created_by=user_id, history=[])
    db.session.add(doc)
    db.session.flush()
    write_files(doc)
    return doc


class _EmptyAnalysis:
    summary, categories, parameters, before_after, effective_date, impact_level = "", [], [], [], None, None


class _EmptyLaw:
    law_name, change_type, promulgation_date, effective_date = "(법령 미지정)", "", None, None


def write_files(doc):
    base = os.path.join(docgen.doc_dir(), f"doc_{doc.id}_v{doc.version}")
    doc.file_docx = docgen.build_docx(doc, base + ".docx")
    if doc.simulation_id and doc.simulation and doc.simulation.status == "DONE":
        doc.file_xlsx = docgen.build_sim_xlsx(doc.simulation, base + ".xlsx")


@bp.route("/")
@login_required
def index():
    ids = [c.id for c in visible_clients_query()]
    q = GeneratedDocument.query.filter(GeneratedDocument.client_id.in_(ids))
    if request.args.get("status"):
        q = q.filter_by(status=request.args["status"])
    if request.args.get("client_id"):
        q = q.filter_by(client_id=int(request.args["client_id"]))
    return render_template("documents/list.html", docs=q.order_by(GeneratedDocument.created_at.desc()).all(),
                           clients=visible_clients_query().order_by(Client.name).all(), f=request.args)


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if not can_edit():
        abort(403)
    cid = request.values.get("client_id", type=int)
    client = get_client_or_403(cid) if cid else None
    templates = DocTemplate.query.order_by(DocTemplate.id).all()
    if request.method == "POST":
        f = request.form
        tpl = db.session.get(DocTemplate, f.get("template_id", type=int)) or abort(400)
        analysis = db.session.get(LawAnalysis, f.get("analysis_id", type=int)) if f.get("analysis_id") else None
        if f.get("batch") and analysis:
            # M6-06 일괄 생성: 해당 개정의 영향 있는 모든 (접근 가능한) 고객사
            ids = {c.id for c in visible_clients_query()}
            targets = [ia.client for ia in ImpactAssessment.query.filter_by(law_analysis_id=analysis.id)
                       if ia.client_id in ids and ia.impact_level not in ("NONE", None)]
            for c in targets:
                build_document(c, tpl, analysis, None, current_user.id)
            audit("DOC_BATCH", table="generated_documents", after={"template": tpl.code, "count": len(targets)})
            db.session.commit()
            flash(f"{len(targets)}개 고객사 문서를 생성했습니다.", "success")
            return redirect(url_for("documents.index"))
        if not client:
            flash("고객사를 선택하세요.", "danger")
            return redirect(url_for("documents.new"))
        sim = Simulation.query.filter_by(id=f.get("simulation_id", type=int), client_id=client.id).first() \
            if f.get("simulation_id") else None
        doc = build_document(client, tpl, analysis, sim, current_user.id)
        audit("DOC_CREATE", doc)
        db.session.commit()
        flash("문서 초안을 생성했습니다. 내용을 검토하세요.", "success")
        return redirect(url_for("documents.detail", did=doc.id))
    sims = Simulation.query.filter_by(client_id=client.id, status="DONE").order_by(Simulation.created_at.desc()).all() \
        if client else []
    return render_template("documents/new.html", client=client, templates=templates, analyses=approved_analyses(),
                           sims=sims, clients=visible_clients_query().order_by(Client.name).all())


@bp.route("/<int:did>")
@login_required
def detail(did):
    doc = db.session.get(GeneratedDocument, did) or abort(404)
    get_client_or_403(doc.client_id)
    return render_template("documents/detail.html", doc=doc, html=Markup(docgen.content_to_html(doc.content or "")),
                           transitions=TRANSITIONS.get(doc.status, []))


@bp.route("/<int:did>/print")
@login_required
def print_view(did):
    doc = db.session.get(GeneratedDocument, did) or abort(404)
    get_client_or_403(doc.client_id)
    return render_template("documents/print.html", doc=doc, html=Markup(docgen.content_to_html(doc.content or "")))


@bp.route("/<int:did>/edit", methods=["POST"])
@login_required
def edit(did):
    if not can_edit():
        abort(403)
    doc = db.session.get(GeneratedDocument, did) or abort(404)
    get_client_or_403(doc.client_id)
    if doc.status in ("APPROVED", "SENT"):
        flash("승인/발송된 문서는 수정할 수 없습니다. 초안으로 되돌린 뒤 수정하세요.", "warning")
        return redirect(url_for("documents.detail", did=did))
    doc.history = (doc.history or []) + [{"version": doc.version, "content": doc.content,
                                          "at": datetime.now().isoformat(timespec="minutes"),
                                          "by": current_user.name}]
    doc.version += 1
    doc.content = request.form.get("content", doc.content)
    write_files(doc)
    audit("DOC_EDIT", doc, after={"version": doc.version})
    db.session.commit()
    flash(f"v{doc.version}으로 저장하고 파일을 다시 생성했습니다.", "success")
    return redirect(url_for("documents.detail", did=did))


@bp.route("/<int:did>/status", methods=["POST"])
@login_required
def status(did):
    doc = db.session.get(GeneratedDocument, did) or abort(404)
    get_client_or_403(doc.client_id)
    to = request.form.get("to")
    if to not in TRANSITIONS.get(doc.status, []):
        abort(400)
    if to == "APPROVED" and not can_review() and current_user.role != "ADMIN":
        flash("승인은 검토자/관리자만 할 수 있습니다.", "danger")
        return redirect(url_for("documents.detail", did=did))
    if not (can_edit() or can_review()):
        abort(403)
    frm = doc.status
    doc.status = to
    write_files(doc)  # 승인 시 '초안' 워터마크 제거
    audit("DOC_STATUS", doc, before={"status": frm}, after={"status": to})
    db.session.commit()
    flash(f"상태를 '{DOC_STATUS_LABELS[to]}'(으)로 변경했습니다.", "success")
    return redirect(url_for("documents.detail", did=did))


@bp.route("/<int:did>/download/<kind>")
@login_required
def download(did, kind):
    doc = db.session.get(GeneratedDocument, did) or abort(404)
    get_client_or_403(doc.client_id)
    path = doc.file_docx if kind == "docx" else doc.file_xlsx if kind == "xlsx" else None
    if not path or not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=docgen.safe_name(doc.title) + f"_v{doc.version}.{kind}")
