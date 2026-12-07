import json
from datetime import datetime

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from sqlalchemy import or_

from ..extensions import db
from ..models import LawChange, LawAnalysis, LawSource, CollectionRun, CATEGORIES, PARAM_CODES
from ..services import collectors, impact
from ..services.ai import analyze_law_change, apply_analysis_parameters
from ..utils import role_required, audit, parse_date, snapshot, can_review

bp = Blueprint("laws", __name__, url_prefix="/laws")


@bp.route("/")
@login_required
def index():
    q = LawChange.query
    f = request.args
    if f.get("q"):
        like = f"%{f['q']}%"
        q = q.filter(or_(LawChange.law_name.like(like), LawChange.title.like(like), LawChange.raw_text.like(like)))
    if f.get("status"):
        q = q.filter(LawChange.status == f["status"])
    if f.get("from"):
        q = q.filter(LawChange.effective_date >= parse_date(f["from"]))
    if f.get("to"):
        q = q.filter(LawChange.effective_date <= parse_date(f["to"]))
    items = q.order_by(LawChange.collected_at.desc()).limit(500).all()
    if f.get("category"):
        items = [i for i in items if i.latest_analysis and f["category"] in (i.latest_analysis.categories or [])]
    if f.get("impact"):
        items = [i for i in items if i.latest_analysis and i.latest_analysis.impact_level == f["impact"]]
    return render_template("laws/list.html", items=items, f=f)


@bp.route("/<int:lid>")
@login_required
def detail(lid):
    lc = db.session.get(LawChange, lid) or abort(404)
    return render_template("laws/detail.html", lc=lc, a=lc.latest_analysis,
                           impacts=lc.approved_analysis and impact_list(lc.approved_analysis))


def impact_list(analysis):
    from ..models import ImpactAssessment
    return ImpactAssessment.query.filter_by(law_analysis_id=analysis.id).all()


@bp.route("/new", methods=["GET", "POST"])
@login_required
@role_required("ADMIN", "CONSULTANT", "REVIEWER")
def new():
    if request.method == "POST":
        f = request.form
        if not f.get("law_name") or not (f.get("raw_text") or f.get("source_url")):
            flash("법령명과 본문(또는 URL)은 필수입니다.", "danger")
            return render_template("laws/new.html", f=f)
        raw = f.get("raw_text", "")
        if not raw and f.get("source_url"):
            raw = fetch_url_text(f["source_url"])
        lc = LawChange(law_name=f["law_name"], change_type=f.get("change_type") or "수동등록", title=f.get("title") or f["law_name"],
                       promulgation_date=parse_date(f.get("promulgation_date")),
                       effective_date=parse_date(f.get("effective_date")), raw_text=raw,
                       diff_text=f.get("diff_text"), source_url=f.get("source_url"),
                       content_hash=collectors.content_hash("manual", f["law_name"], f.get("title"), raw[:2000]))
        if LawChange.query.filter_by(content_hash=lc.content_hash).first():
            flash("이미 등록된 개정 건입니다.", "warning")
            return render_template("laws/new.html", f=f)
        db.session.add(lc)
        audit("CREATE", lc)
        db.session.commit()
        analyze_law_change(lc)
        flash("등록하고 분석을 실행했습니다.", "success")
        return redirect(url_for("laws.detail", lid=lc.id))
    return render_template("laws/new.html", f={})


def fetch_url_text(url):
    import requests
    from bs4 import BeautifulSoup
    try:
        r = requests.get(url, headers=collectors.UA, timeout=20)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser").get_text("\n", strip=True)[:50000]
    except Exception as e:  # noqa: BLE001
        return f"(URL 본문을 가져오지 못했습니다: {e})"


@bp.route("/<int:lid>/analyze", methods=["POST"])
@login_required
@role_required("ADMIN", "CONSULTANT", "REVIEWER")
def analyze(lid):
    lc = db.session.get(LawChange, lid) or abort(404)
    a = analyze_law_change(lc, force_rule=request.form.get("rule") == "1")
    flash("분석을 완료했습니다." if a else "분석에 실패해 수동 검토가 필요합니다.", "success" if a else "warning")
    return redirect(url_for("laws.detail", lid=lid))


@bp.route("/analysis/<int:aid>/review", methods=["POST"])
@login_required
def review(aid):
    if not can_review():
        abort(403)
    a = db.session.get(LawAnalysis, aid) or abort(404)
    lc = a.law_change
    f = request.form
    before = snapshot(a, ["summary", "categories", "impact_level", "effective_date", "parameters", "conditions", "impact_reason"])
    if f.get("decision") == "reject":
        a.review_status, lc.status = "REJECTED", "REJECTED"
        a.review_note = f.get("review_note")
        a.reviewed_by, a.reviewed_at = current_user.id, datetime.now()
        audit("REVIEW_REJECT", a, before=before)
        db.session.commit()
        flash("'해당 없음'으로 처리했습니다.", "info")
        return redirect(url_for("laws.detail", lid=lc.id))
    try:
        params = json.loads(f.get("parameters") or "[]")
        conds = json.loads(f.get("conditions") or "{}")
        bad = [p for p in params if p.get("code") not in PARAM_CODES]
        if bad:
            raise ValueError(f"알 수 없는 파라미터 코드: {[p.get('code') for p in bad]}")
    except (ValueError, json.JSONDecodeError) as e:
        flash(f"파라미터/조건 JSON 형식 오류: {e}", "danger")
        return redirect(url_for("laws.detail", lid=lc.id))
    a.summary = f.get("summary") or a.summary
    a.categories = [c for c in f.getlist("categories") if c in CATEGORIES] or a.categories
    a.impact_level = f.get("impact_level") or a.impact_level
    a.impact_reason = f.get("impact_reason")
    a.effective_date = parse_date(f.get("effective_date")) or a.effective_date
    a.parameters, a.conditions = params, conds
    after = snapshot(a, list(before.keys()))
    a.review_status = "APPROVED" if after == before else "MODIFIED"
    a.review_note = f.get("review_note")
    a.reviewed_by, a.reviewed_at = current_user.id, datetime.now()
    lc.status = "REVIEWED"
    audit("REVIEW_APPROVE", a, before=before, after=after)
    n = apply_analysis_parameters(a)
    db.session.commit()
    res = impact.run_for_analysis(a, use_ai=True, user_id=current_user.id)
    hit = sum(1 for r in res if r.impact_level not in ("NONE", None))
    flash(f"승인했습니다. 파라미터 {n}건 반영, 고객사 {len(res)}곳 영향 분석 완료(영향 있음 {hit}곳).", "success")
    return redirect(url_for("laws.detail", lid=lc.id))


# ---------------- 수집원 ----------------
@bp.route("/sources", methods=["GET", "POST"])
@login_required
@role_required("ADMIN")
def sources():
    if request.method == "POST":
        f = request.form
        s = LawSource(name=f["name"], source_type=f["source_type"], endpoint=f.get("endpoint") or None,
                      search_query=f.get("query") or None, is_active=True)
        db.session.add(s)
        audit("CREATE", s)
        db.session.commit()
        flash("수집원을 추가했습니다.", "success")
        return redirect(url_for("laws.sources"))
    runs = CollectionRun.query.order_by(CollectionRun.started_at.desc()).limit(50).all()
    return render_template("laws/sources.html", sources=LawSource.query.order_by(LawSource.id).all(), runs=runs)


@bp.route("/sources/<int:sid>/toggle", methods=["POST"])
@login_required
@role_required("ADMIN")
def toggle_source(sid):
    s = db.session.get(LawSource, sid) or abort(404)
    s.is_active = not s.is_active
    db.session.commit()
    return redirect(url_for("laws.sources"))


@bp.route("/sources/<int:sid>/delete", methods=["POST"])
@login_required
@role_required("ADMIN")
def delete_source(sid):
    s = db.session.get(LawSource, sid) or abort(404)
    if LawChange.query.filter_by(source_id=sid).count():
        s.is_active = False
        flash("수집된 이력이 있어 삭제 대신 비활성화했습니다.", "info")
    else:
        CollectionRun.query.filter_by(source_id=sid).delete()
        db.session.delete(s)
    db.session.commit()
    return redirect(url_for("laws.sources"))


@bp.route("/sources/run", methods=["POST"])
@login_required
@role_required("ADMIN")
def run_sources():
    sid = request.form.get("source_id")
    if sid:
        s = db.session.get(LawSource, int(sid)) or abort(404)
        run, new = collectors.run_source(s)
        for lc in new:
            analyze_law_change(lc)
        runs = [run]
    else:
        runs, new = collectors.run_all(analyze=True)
    ok = sum(1 for r in runs if r.status == "SUCCESS")
    flash(f"수집 실행: {len(runs)}개 수집원 중 {ok}개 성공, 신규 {len(new)}건 (신규 건은 자동 분석됨)",
          "success" if ok == len(runs) else "warning")
    return redirect(url_for("laws.sources"))
