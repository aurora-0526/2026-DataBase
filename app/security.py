# -*- coding: utf-8 -*-
"""登录态、口令校验与权限装饰器。"""
import hashlib
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash

from .db import execute, query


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
    if not row or row["account_status"] == "DISABLED":
        session.clear()
        return
    if row["account_status"] == "AUTHOR_ONLY":
        # 仅作者确认权限只在仍有未结束批次需要本人确认时保留；批次全部结束后彻底收回。
        still_needed = query(
            """SELECT 1 FROM batch_author ba JOIN batch b USING(batch_id)
               WHERE ba.person_id = %s AND b.ended_at IS NULL LIMIT 1""",
            (row["person_id"],), one=True,
        )
        if not still_needed:
            execute(
                "UPDATE account SET status='DISABLED' WHERE account_id=%s AND status='AUTHOR_ONLY'",
                (account_id,),
            )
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
    if row["person_status"] != "ACTIVE" or row["account_status"] == "AUTHOR_ONLY":
        # 离所或仅作者确认账号都不再拥有任何管理类角色。
        roles = []
    g.roles = [r["role_code"] for r in roles]
    g.user["roles"] = roles


def register(app):
    app.before_request(load_logged_in_user)


AUTHOR_ONLY_ENDPOINTS = {
    "main.todo", "papers.papers", "papers.paper_detail",
    "batches.batch_list", "batches.batch_detail", "batches.confirm_page",
    "batches.do_confirm", "batches.do_withdraw_confirm", "batches.do_dispute",
    "auth.logout",
}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        if (g.user["account_status"] == "AUTHOR_ONLY"
                and request.endpoint not in AUTHOR_ONLY_ENDPOINTS):
            from flask import render_template
            return render_template(
                "error.html",
                message="当前账号仅保留作者确认登录权限，相关批次结束后会自动彻底停用。",
            ), 403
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
    """论文级维护授权由负责人直接指定，不再要求全局 MAINTAINER 角色。"""
    if g.user is None:
        return False
    return bool(query(
        """SELECT 1 FROM paper_maintainer pm
           JOIN paper p USING(paper_id)
           JOIN person per ON per.person_id = pm.person_id
           WHERE pm.paper_id=%s AND pm.person_id=%s AND p.institute_id=%s
             AND per.status='ACTIVE'""",
        (paper_id, g.user["person_id"], g.user["institute_id"]), one=True))
