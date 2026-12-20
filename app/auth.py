# -*- coding: utf-8 -*-
"""登录与退出。"""

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from .db import query
from .security import verify_password

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=("GET", "POST"))
def login():
    if g.user:
        return redirect(url_for("main.todo"))

    if request.method == "POST":
        login_name = (request.form.get("login_name") or "").strip()
        password = request.form.get("password") or ""
        row = query(
            """
            SELECT a.account_id, a.person_id, a.login_name, a.password_hash, a.status, p.name
            FROM account a JOIN person p ON p.person_id = a.person_id
            WHERE a.login_name = %s
            """,
            (login_name,),
            one=True,
        )
        if row is None:
            flash("账号不存在，请核对后重试。", "error")
        elif row["status"] not in ("ENABLED", "AUTHOR_ONLY"):
            flash("该账号已停用，请联系研究所管理员启用。", "error")
        elif not verify_password(row["password_hash"], password):
            flash("口令不正确。演示环境口令统一为 123456。", "error")
        else:
            session.clear()
            session["account_id"] = row["account_id"]
            session["person_id"] = row["person_id"]
            target = request.args.get("next")
            return redirect(target or url_for("main.todo"))

    demo = query(
        """
        SELECT a.login_name, p.name, GROUP_CONCAT(r.role_name ORDER BY r.role_id SEPARATOR ' / ') AS role_names
        FROM account a
        JOIN person p ON p.person_id = a.person_id
        LEFT JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
        LEFT JOIN role r ON r.role_id = ar.role_id
        WHERE a.status = 'ENABLED'
        GROUP BY a.account_id, a.login_name, p.name
        ORDER BY a.account_id
        """
    )
    return render_template("login.html", demo=demo)


@bp.route("/logout", methods=("POST",))
def logout():
    session.clear()
    return redirect(url_for("auth.login"))
