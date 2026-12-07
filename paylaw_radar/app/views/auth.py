from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from flask_login import login_user, logout_user, login_required, current_user

from ..extensions import db
from ..models import User, Notification
from ..utils import audit

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        u = User.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if u and u.active and u.check_password(request.form.get("password", "")):
            session.permanent = True
            login_user(u)
            audit("LOGIN", u)
            db.session.commit()
            nxt = request.args.get("next")
            return redirect(nxt if nxt and nxt.startswith("/") else url_for("dashboard.index"))
        flash("이메일 또는 비밀번호가 올바르지 않습니다.", "danger")
    return render_template("auth/login.html")


@bp.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/me/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        if not current_user.check_password(request.form.get("current", "")):
            flash("현재 비밀번호가 올바르지 않습니다.", "danger")
        elif len(request.form.get("new", "")) < 8:
            flash("새 비밀번호는 8자 이상이어야 합니다.", "danger")
        else:
            current_user.set_password(request.form["new"])
            db.session.commit()
            flash("비밀번호를 변경했습니다.", "success")
            return redirect(url_for("dashboard.index"))
    return render_template("auth/password.html")


@bp.route("/notifications")
@login_required
def notifications():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(200).all()
    return render_template("notifications.html", items=items)


@bp.route("/notifications/<int:nid>/go")
@login_required
def notification_go(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first_or_404()
    n.is_read = True
    db.session.commit()
    return redirect(n.link or url_for("auth.notifications"))


@bp.route("/notifications/read-all", methods=["POST"])
@login_required
def notifications_read_all():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("auth.notifications"))
