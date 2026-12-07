import os
import uuid
from datetime import datetime

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file, current_app, Response
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models import ActionItem, ActionComment, User, Client, ACTION_STATUS_LABELS
from ..utils import audit, get_client_or_403, visible_clients_query, parse_date, can_edit

bp = Blueprint("actions", __name__, url_prefix="/actions")


def filtered():
    ids = [c.id for c in visible_clients_query()]
    q = ActionItem.query.filter(ActionItem.client_id.in_(ids))
    f = request.args
    if f.get("status"):
        q = q.filter_by(status=f["status"])
    if f.get("client_id"):
        q = q.filter_by(client_id=int(f["client_id"]))
    if f.get("assignee"):
        q = q.filter_by(assignee_id=current_user.id if f["assignee"] == "me" else int(f["assignee"]))
    if f.get("priority"):
        q = q.filter_by(priority=f["priority"])
    items = q.order_by(ActionItem.due_date.is_(None), ActionItem.due_date).all()
    if f.get("overdue"):
        items = [a for a in items if a.is_overdue]
    return items


@bp.route("/")
@login_required
def index():
    view = request.args.get("view", "list")
    return render_template("actions/list.html", items=filtered(), view=view, f=request.args,
                           clients=visible_clients_query().order_by(Client.name).all(),
                           users=User.query.filter(User.role.in_(["ADMIN", "CONSULTANT"])).all())


@bp.route("/export")
@login_required
def export():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "조치현황"
    ws.append(["ID", "고객사", "조치", "담당자", "우선순위", "기한", "상태", "완료일", "기한초과"])
    for a in filtered():
        ws.append([a.id, a.client.name, a.title, a.assignee.name if a.assignee else "", a.priority,
                   a.due_date.isoformat() if a.due_date else "", ACTION_STATUS_LABELS.get(a.status),
                   a.completed_at.strftime("%Y-%m-%d") if a.completed_at else "", "Y" if a.is_overdue else ""])
    path = os.path.join(current_app.config["STORAGE_DIR"], "exports", f"actions_{uuid.uuid4().hex[:8]}.xlsx")
    wb.save(path)
    return send_file(path, as_attachment=True, download_name=f"조치현황_{datetime.now():%Y%m%d}.xlsx")


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    if not can_edit():
        abort(403)
    if request.method == "POST":
        f = request.form
        c = get_client_or_403(f.get("client_id", type=int))
        a = ActionItem(client_id=c.id, title=f["title"], description=f.get("description"),
                       assignee_id=f.get("assignee_id", type=int), priority=f.get("priority", "MEDIUM"),
                       due_date=parse_date(f.get("due_date")), status="TODO")
        db.session.add(a)
        audit("CREATE", a)
        db.session.commit()
        return redirect(url_for("actions.detail", aid=a.id))
    return render_template("actions/new.html", clients=visible_clients_query().order_by(Client.name).all(),
                           users=User.query.filter(User.role.in_(["ADMIN", "CONSULTANT"])).all(),
                           client_id=request.args.get("client_id", type=int))


@bp.route("/<int:aid>")
@login_required
def detail(aid):
    a = db.session.get(ActionItem, aid) or abort(404)
    get_client_or_403(a.client_id)
    return render_template("actions/detail.html", a=a,
                           users=User.query.filter(User.role.in_(["ADMIN", "CONSULTANT"])).all())


def change_status(a, to, note=None, attachment=None):
    if to not in ACTION_STATUS_LABELS:
        abort(400)
    frm = a.status
    a.status = to
    a.completed_at = datetime.now() if to == "DONE" else None
    db.session.add(ActionComment(action_item_id=a.id, user_id=current_user.id, body=note,
                                 attachment_path=attachment, status_from=frm if frm != to else None,
                                 status_to=to if frm != to else None))
    audit("ACTION_STATUS", a, before={"status": frm}, after={"status": to})


@bp.route("/<int:aid>/update", methods=["POST"])
@login_required
def update(aid):
    if not can_edit():
        abort(403)
    a = db.session.get(ActionItem, aid) or abort(404)
    get_client_or_403(a.client_id)
    f = request.form
    att = None
    up = request.files.get("attachment")
    if up and up.filename:
        fn = f"{uuid.uuid4().hex[:8]}_{secure_filename(up.filename) or 'file'}"
        att = os.path.join(current_app.config["STORAGE_DIR"], "attachments", fn)
        up.save(att)
    a.title = f.get("title") or a.title
    a.description = f.get("description", a.description)
    a.assignee_id = f.get("assignee_id", type=int) or a.assignee_id
    a.priority = f.get("priority") or a.priority
    a.due_date = parse_date(f.get("due_date")) or a.due_date
    change_status(a, f.get("status") or a.status, f.get("comment") or None, att)
    db.session.commit()
    flash("저장했습니다.", "success")
    return redirect(url_for("actions.detail", aid=aid))


@bp.route("/comments/<int:cid>/file")
@login_required
def attachment(cid):
    c = db.session.get(ActionComment, cid) or abort(404)
    get_client_or_403(c.action.client_id)
    if not c.attachment_path or not os.path.exists(c.attachment_path):
        abort(404)
    return send_file(c.attachment_path, as_attachment=True,
                     download_name=os.path.basename(c.attachment_path).split("_", 1)[-1])


_ = Response  # noqa
