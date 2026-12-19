# -*- coding: utf-8 -*-
"""登录态、口令校验与权限装饰器。"""
import hashlib
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash

from .db import query


def verify_password(stored, password):
    """兼容两种存法：初始化脚本里的 SHA2 十六进制串，或 werkzeug 生成的加盐哈希。"""
    if not stored:
        return False
    if len(stored) == 64 and all(c in "0123456789abcdefABCDEF" for c in stored):
        return hashlib.sha256(password.encode("utf-8")).hexdigest().lower() == stored.lower()
    try:
        return check_password_hash(stored, password)
    except Exception:
        return False


def load_logged_in_user():
    account_id = session.get("account_id")
    g.user = None
    g.roles = []
    if not account_id:
        return
    row = query(
        """
        SELECT a.account_id, a.person_id, a.login_name, a.status AS account_status,
               p.name, p.title_grade, p.person_type, p.status AS person_status, p.institute_id, i.name AS institute_name
        FROM account a
        JOIN person p ON p.person_id = a.person_id
        JOIN institute i ON i.institute_id = p.institute_id
        WHERE a.account_id = %s
        """,
        (account_id,),
        one=True,
    )
    if not row or row["account_status"] != "ENABLED":
        session.clear()
        return
    g.user = row
    roles = query(
        """
        SELECT r.role_code, r.role_name
        FROM account_role ar JOIN role r ON r.role_id = ar.role_id
        WHERE ar.account_id = %s AND ar.revoked_at IS NULL
        """,
        (account_id,),
    )
    if row["person_status"] != "ACTIVE":
        # 离所人员即使仍保留作者确认登录权限，也不再拥有任何管理类角色。
        roles = []
    g.roles = [r["role_code"] for r in roles]
    g.user["roles"] = roles


def register(app):
    app.before_request(load_logged_in_user)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def has_role(*codes):
    return any(c in g.roles for c in codes)


def role_required(*codes):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.path))
            if not has_role(*codes):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def deny(message="当前身份无权执行该操作。"):
    flash(message, "error")


def is_maintainer(paper_id):
    return has_role("MAINTAINER") and bool(query(
        """SELECT 1 FROM paper_maintainer pm JOIN paper p USING(paper_id)
           WHERE pm.paper_id=%s AND pm.person_id=%s AND p.institute_id=%s""",
        (paper_id, g.user["person_id"], g.user["institute_id"]), one=True))
