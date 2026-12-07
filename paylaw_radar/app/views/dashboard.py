from collections import defaultdict, Counter
from datetime import date, timedelta

from flask import Blueprint, render_template, redirect, url_for
from flask_login import login_required, current_user

from ..models import LawChange, LawAnalysis, ImpactAssessment, ActionItem, Client, CATEGORIES
from ..services.notify import generate_once_per_day
from ..utils import visible_clients_query

bp = Blueprint("dashboard", __name__)


def dashboard_data():
    today = date.today()
    week_ago = today - timedelta(days=7)
    client_ids = [c.id for c in visible_clients_query().all()]
    new_week = LawChange.query.filter(LawChange.collected_at >= week_ago).count()
    pending_analysis = LawChange.query.filter(LawChange.status.in_(["NEW", "ANALYZING", "NEEDS_MANUAL"])).count()
    pending_review = LawChange.query.filter(LawChange.status == "ANALYZED").count()

    upcoming = (LawAnalysis.query.join(LawChange)
                .filter(LawAnalysis.review_status.in_(["APPROVED", "MODIFIED"]),
                        LawAnalysis.effective_date >= today, LawAnalysis.effective_date <= today + timedelta(days=30))
                .order_by(LawAnalysis.effective_date).all())
    ia_q = ImpactAssessment.query.filter(ImpactAssessment.client_id.in_(client_ids))
    high_clients = {ia.client_id for ia in ia_q.filter(ImpactAssessment.impact_level == "HIGH")}

    acts = ActionItem.query.filter(ActionItem.client_id.in_(client_ids)).all()
    active = [a for a in acts if a.status != "NOT_APPLICABLE"]
    done = sum(1 for a in active if a.status == "DONE")
    overdue = sorted([a for a in acts if a.is_overdue], key=lambda a: a.due_date)
    by_client, by_user = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for a in active:
        by_client[a.client.name][1] += 1
        by_user[a.assignee.name if a.assignee else "미배정"][1] += 1
        if a.status == "DONE":
            by_client[a.client.name][0] += 1
            by_user[a.assignee.name if a.assignee else "미배정"][0] += 1

    # 카테고리별 월간 개정 추이 (최근 6개월)
    months = []
    d = today.replace(day=1)
    for _ in range(6):
        months.insert(0, d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    trend = defaultdict(Counter)
    for lc in LawChange.query.filter(LawChange.collected_at >= date.fromisoformat(months[0] + "-01")):
        a = lc.latest_analysis
        m = lc.collected_at.strftime("%Y-%m")
        for c in (a.categories if a else ["ETC"]):
            trend[c][m] += 1
    trend_series = {CATEGORIES.get(c, c): [cnt.get(m, 0) for m in months] for c, cnt in trend.items()}

    return dict(
        new_week=new_week, pending_analysis=pending_analysis, pending_review=pending_review,
        upcoming=upcoming, high_client_count=len(high_clients),
        action_total=len(active), action_done=done,
        progress=round(done / len(active) * 100, 1) if active else 0,
        overdue=overdue, by_client=dict(by_client), by_user=dict(by_user),
        months=months, trend_series=trend_series,
        my_actions=[a for a in acts if a.assignee_id == current_user.id and a.status in ("TODO", "IN_PROGRESS")],
    )


@bp.route("/")
@login_required
def index():
    generate_once_per_day()
    return render_template("dashboard.html", d=dashboard_data(), clients=visible_clients_query().count())


@bp.route("/home")
def home():
    return redirect(url_for("dashboard.index"))


_ = Client  # noqa
