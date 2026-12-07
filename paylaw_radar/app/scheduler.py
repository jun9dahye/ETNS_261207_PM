"""APScheduler: 매일 법령 수집(+AI 분석), 알림 생성, DB 백업."""
import logging
import os
import shutil
import sqlite3
from datetime import date, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

log = logging.getLogger(__name__)
_scheduler = None


def start_scheduler(app):
    global _scheduler
    # Flask 디버그 리로더의 부모 프로세스에서는 실행하지 않음
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    if _scheduler:
        return
    _scheduler = BackgroundScheduler(timezone="Asia/Seoul")

    def collect_job():
        with app.app_context():
            from .services.collectors import run_all
            runs, new = run_all(analyze=True)
            log.info("collect: %s runs, %s new", len(runs), len(new))

    def notify_job():
        with app.app_context():
            from .services.notify import generate_once_per_day
            generate_once_per_day()

    def backup_job():
        with app.app_context():
            backup_db(app)

    h = app.config.get("COLLECT_HOUR", 6)
    _scheduler.add_job(collect_job, "cron", hour=h, minute=0, id="collect", replace_existing=True)
    _scheduler.add_job(notify_job, "cron", hour=h + 1, minute=0, id="notify", replace_existing=True)
    _scheduler.add_job(backup_job, "cron", hour=3, minute=0, id="backup", replace_existing=True)
    _scheduler.start()
    log.info("scheduler started")


def backup_db(app, keep_days=30):
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///") or ":memory:" in uri:
        return None
    src = uri.replace("sqlite:///", "", 1)
    bdir = os.path.join(os.path.dirname(src), "backups")
    os.makedirs(bdir, exist_ok=True)
    dst = os.path.join(bdir, f"app_{datetime.now():%Y%m%d_%H%M}.db")
    with sqlite3.connect(src) as s, sqlite3.connect(dst) as d:
        s.backup(d)
    limit = date.today() - timedelta(days=keep_days)
    for f in os.listdir(bdir):
        p = os.path.join(bdir, f)
        if datetime.fromtimestamp(os.path.getmtime(p)).date() < limit:
            os.remove(p)
    return dst


_ = shutil  # noqa
