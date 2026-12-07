from datetime import date, datetime
from decimal import Decimal
from functools import wraps

from flask import abort, request
from flask_login import current_user

from .extensions import db
from .models import AuditLog, Client


def role_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not current_user.is_authenticated or current_user.role not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def can_edit():
    return current_user.is_authenticated and current_user.role in ("ADMIN", "CONSULTANT")


def can_review():
    return current_user.is_authenticated and current_user.role in ("ADMIN", "REVIEWER")


def visible_clients_query():
    """컨설턴트는 배정된 고객사만 접근."""
    q = Client.query
    if current_user.role == "CONSULTANT":
        q = q.filter(Client.consultants.any(id=current_user.id))
    return q


def get_client_or_403(client_id):
    c = db.session.get(Client, client_id) or abort(404)
    if current_user.role == "CONSULTANT" and current_user not in c.consultants:
        abort(403)
    return c


def _jsonable(v):
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def snapshot(obj, fields=None):
    if obj is None:
        return None
    cols = fields or [c.name for c in obj.__table__.columns]
    return {c: _jsonable(getattr(obj, c)) for c in cols}


def audit(action, obj=None, before=None, after=None, table=None, record_id=None):
    try:
        uid = current_user.id if current_user and current_user.is_authenticated else None
    except Exception:
        uid = None
    try:
        ip = request.remote_addr
    except RuntimeError:
        ip = None
    db.session.add(AuditLog(
        user_id=uid, action=action,
        table_name=table or (obj.__tablename__ if obj is not None else None),
        record_id=record_id or (getattr(obj, "id", None) if obj is not None else None),
        before_json=before, after_json=after, ip=ip,
    ))


def parse_date(s):
    if not s:
        return None
    if isinstance(s, date):
        return s
    s = str(s).strip().replace(".", "-").replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def to_dec(v, default="0"):
    if v is None or v == "":
        return Decimal(default)
    try:
        return Decimal(str(v).replace(",", "").strip())
    except Exception:
        return Decimal(default)


def won(v):
    try:
        return f"{int(Decimal(str(v))):,}"
    except Exception:
        return v
