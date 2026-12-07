"""M7-05 알림 생성 (시행일 D-30/D-7, 조치 기한 D-3, 기한 초과)."""
import logging
from datetime import date, timedelta

import requests
from flask import current_app

from ..extensions import db
from ..models import Notification, ActionItem, ImpactAssessment, User, AppState

log = logging.getLogger(__name__)


def _notify(user_id, ntype, message, link, key):
    if Notification.query.filter_by(user_id=user_id, dedupe_key=key).first():
        return False
    db.session.add(Notification(user_id=user_id, type=ntype, message=message, link=link, dedupe_key=key))
    return True


def _webhook(text):
    url = current_app.config.get("WEBHOOK_URL")
    if not url:
        return
    try:
        requests.post(url, json={"text": text}, timeout=10)
    except Exception as e:  # noqa: BLE001
        log.warning("webhook failed: %s", e)


def generate_notifications():
    today = date.today()
    created = []
    # 1) 시행일 임박 (영향 있는 고객사 담당자에게)
    for days in (30, 7):
        target = today + timedelta(days=days)
        for ia in ImpactAssessment.query.filter(ImpactAssessment.due_date == target,
                                                ImpactAssessment.impact_level.in_(["HIGH", "MEDIUM", "LOW"])):
            law = ia.analysis.law_change.law_name
            users = ia.client.consultants or User.query.filter_by(role="ADMIN").all()
            for u in users:
                msg = f"[D-{days}] {ia.client.name}: {law} 시행 ({ia.due_date})"
                if _notify(u.id, f"EFFECTIVE_D{days}", msg, f"/impacts/{ia.id}", f"eff:{ia.id}:{days}"):
                    created.append(msg)
    # 2) 조치 기한 D-3 / 기한 초과
    open_q = ActionItem.query.filter(ActionItem.status.in_(["TODO", "IN_PROGRESS", "ON_HOLD"]),
                                     ActionItem.due_date.isnot(None))
    for a in open_q:
        if not a.assignee_id:
            continue
        if a.due_date == today + timedelta(days=3):
            msg = f"[기한 D-3] {a.client.name}: {a.title} ({a.due_date})"
            if _notify(a.assignee_id, "ACTION_D3", msg, f"/actions/{a.id}", f"act3:{a.id}"):
                created.append(msg)
        elif a.due_date < today:
            msg = f"[기한 초과] {a.client.name}: {a.title} (기한 {a.due_date})"
            if _notify(a.assignee_id, "ACTION_OVERDUE", msg, f"/actions/{a.id}", f"actov:{a.id}:{today}"):
                created.append(msg)
    db.session.commit()
    if created:
        _webhook("PayLaw Radar 알림\n" + "\n".join(created[:30]))
    return created


def generate_once_per_day():
    st = db.session.get(AppState, "notify_date")
    today = date.today().isoformat()
    if st and st.value == today:
        return []
    if not st:
        st = AppState(key="notify_date")
        db.session.add(st)
    st.value = today
    db.session.commit()
    return generate_notifications()
