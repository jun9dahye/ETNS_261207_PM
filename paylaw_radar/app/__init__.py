import os
from datetime import date

from dotenv import load_dotenv
from flask import Flask, render_template
from flask_login import current_user

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))

from .config import Config  # noqa: E402
from .extensions import db, login_manager, csrf  # noqa: E402
from . import models  # noqa: E402
from .utils import won, can_edit, can_review  # noqa: E402


def create_app(config_class=Config):
    app = Flask(__name__, instance_relative_config=True, instance_path=config_class.INSTANCE_DIR)
    app.config.from_object(config_class)
    os.makedirs(app.instance_path, exist_ok=True)
    for sub in ("docs", "uploads", "exports", "samples", "attachments"):
        os.makedirs(os.path.join(app.config["STORAGE_DIR"], sub), exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(uid):
        return db.session.get(models.User, int(uid))

    from .views import auth, dashboard, laws, clients, impacts, simulations, documents, actions, admin, api
    for bp in (auth.bp, dashboard.bp, laws.bp, clients.bp, impacts.bp, simulations.bp,
               documents.bp, actions.bp, admin.bp, api.bp):
        app.register_blueprint(bp)
    csrf.exempt(api.bp)

    app.jinja_env.filters["won"] = won

    @app.context_processor
    def inject_globals():
        unread = 0
        if current_user.is_authenticated:
            unread = models.Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return dict(
            M=models, today=date.today(), unread_count=unread,
            can_edit=can_edit, can_review=can_review,
            ai_enabled=bool(app.config.get("ANTHROPIC_API_KEY")),
        )

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403, message="접근 권한이 없습니다."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="페이지를 찾을 수 없습니다."), 404

    with app.app_context():
        db.create_all()
        if app.config.get("AUTO_SEED") and not models.User.query.first():
            from .seed import seed_base, seed_demo
            seed_base()
            seed_demo(app)

    from .seed import register_cli
    register_cli(app)

    return app


def start_background_jobs(app):
    """웹 서버 프로세스에서만 호출 (CLI 명령/테스트에서는 실행하지 않음)."""
    if app.config.get("SCHEDULER_ENABLED") and not app.testing:
        from .scheduler import start_scheduler
        start_scheduler(app)
