# -*- coding: utf-8 -*-
"""人员与账号管理：启停用、角色分配（含权限变更历史）。"""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .db import execute, query
from .security import has_role, login_required

bp = Blueprint("people", __name__, url_prefix="/people")


def _require_admin():
    if not has_role("ADMIN"):
        flash("仅研究所管理员可以维护人员与账号。", "error")
        return False
    return True


@bp.route("/new", methods=("GET", "POST"))
@login_required
def new_person():
    """录入人员并开通账号（同一事务内完成，人员与账号一一对应）。"""
    if not _require_admin():
        return redirect(url_for("main.todo"))
    roles = query("SELECT * FROM role ORDER BY role_id")

    if request.method == "GET":
        return render_template("people_new.html", roles=roles)

    form = {
        "name": (request.form.get("name") or "").strip(),
        "employee_no": (request.form.get("employee_no") or "").strip(),
        "contact": (request.form.get("contact") or "").strip(),
        "person_type": request.form.get("person_type") or "INTERNAL",
        "title_grade": (request.form.get("title_grade") or "").strip(),
        "join_date": (request.form.get("join_date") or "").strip(),
        "login_name": (request.form.get("login_name") or "").strip(),
        "password": request.form.get("password") or "123456",
    }
    errors = []
    if not form["name"]:
        errors.append("姓名不能为空。")
    if not form["employee_no"]:
        errors.append("工号/学号不能为空。")
    if not form["login_name"]:
        errors.append("登录名不能为空。")
    if form["person_type"] not in ("INTERNAL", "EXTERNAL"):
        errors.append("人员类别不合法。")
    if query("SELECT 1 FROM account WHERE login_name = %s", (form["login_name"],), one=True):
        errors.append("登录名已被占用。")
    if query(
        "SELECT 1 FROM person WHERE institute_id = %s AND employee_no = %s",
        (g.user["institute_id"], form["employee_no"]),
        one=True,
    ):
        errors.append("该工号/学号在本所已存在。")
    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("people_new.html", roles=roles, form=form)

    person_id = execute(
        """INSERT INTO person (institute_id, name, employee_no, contact, person_type,
                               title_grade, join_date, status)
           VALUES (%s, %s, %s, %s, %s, %s, %s, 'ACTIVE')""",
        (g.user["institute_id"], form["name"], form["employee_no"], form["contact"] or None,
         form["person_type"], form["title_grade"] or None, form["join_date"] or None),
    )
    account_id = execute(
        "INSERT INTO account (person_id, login_name, password_hash, status) VALUES (%s, %s, %s, 'ENABLED')",
        (person_id, form["login_name"], generate_password_hash(form["password"])),
    )
    role_ids = [int(r) for r in request.form.getlist("role_ids") if str(r).isdigit()]
    for role_id in role_ids:
        execute(
            "INSERT INTO account_role (account_id, role_id, granted_by) VALUES (%s, %s, %s)",
            (account_id, role_id, g.user["person_id"]),
        )
    flash("已录入人员「%s」并开通账号 %s。" % (form["name"], form["login_name"]), "success")
    return redirect(url_for("people.index"))


@bp.route("/")
@login_required
def index():
    if not _require_admin():
        return redirect(url_for("main.todo"))

    institute = query(
        "SELECT * FROM institute WHERE institute_id = %s", (g.user["institute_id"],), one=True
    )
    persons = query(
        """
        SELECT p.*, a.account_id, a.login_name, a.status AS account_status,
               GROUP_CONCAT(r.role_name ORDER BY r.role_id SEPARATOR ' / ') AS role_names,
               GROUP_CONCAT(r.role_code ORDER BY r.role_id SEPARATOR ',') AS role_codes
        FROM person p
        LEFT JOIN account a ON a.person_id = p.person_id
        LEFT JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
        LEFT JOIN role r ON r.role_id = ar.role_id
        WHERE p.institute_id = %s
        GROUP BY p.person_id, p.name, p.employee_no, p.person_type, p.title_grade,
                 p.join_date, p.leave_date, p.status, a.account_id, a.login_name, a.status
        ORDER BY p.person_id
        """,
        (g.user["institute_id"],),
    )
    roles = query("SELECT * FROM role ORDER BY role_id")
    return render_template("people.html", institute=institute, persons=persons, roles=roles)


@bp.route("/<int:person_id>/account-status", methods=("POST",))
@login_required
def toggle_account(person_id):
    if not _require_admin():
        return redirect(url_for("people.index"))
    if person_id == g.user["person_id"]:
        flash("不能停用当前登录账号。", "error")
        return redirect(url_for("people.index"))

    row = query(
        "SELECT account_id, status FROM account WHERE person_id = %s", (person_id,), one=True
    )
    if row is None:
        flash("该人员尚未开通账号。", "error")
        return redirect(url_for("people.index"))

    target = "DISABLED" if row["status"] == "ENABLED" else "ENABLED"
    execute("UPDATE account SET status=%s WHERE account_id=%s", (target, row["account_id"]))
    flash("账号已%s。" % ("停用" if target == "DISABLED" else "启用"), "success")
    return redirect(url_for("people.index"))


@bp.route("/<int:person_id>/roles", methods=("POST",))
@login_required
def update_roles(person_id):
    """按提交结果计算差额：新增插入一条记录，移除则写撤销时间（不删除历史）。"""
    if not _require_admin():
        return redirect(url_for("people.index"))

    account = query(
        "SELECT account_id FROM account WHERE person_id = %s", (person_id,), one=True
    )
    if account is None:
        flash("该人员尚未开通账号。", "error")
        return redirect(url_for("people.index"))

    wanted = {
        int(code)
        for code in request.form.getlist("role_ids")
        if str(code).isdigit()
    }
    current = query(
        """
        SELECT ar.account_role_id, ar.role_id
        FROM account_role ar
        WHERE ar.account_id = %s AND ar.revoked_at IS NULL
        """,
        (account["account_id"],),
    )
    current_ids = {r["role_id"] for r in current}

    for row in current:
        if row["role_id"] not in wanted:
            execute(
                """UPDATE account_role SET revoked_at=NOW(), revoked_by=%s
                   WHERE account_role_id=%s""",
                (g.user["person_id"], row["account_role_id"]),
            )
    for role_id in wanted - current_ids:
        execute(
            """INSERT INTO account_role (account_id, role_id, granted_by) VALUES (%s, %s, %s)""",
            (account["account_id"], role_id, g.user["person_id"]),
        )
    flash("角色已更新，变更记录已保留。", "success")
    return redirect(url_for("people.index"))
