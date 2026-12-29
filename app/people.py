# -*- coding: utf-8 -*-
"""人员与账号管理：研究所信息、人员档案、账号启停用、角色分配（含权限变更历史）。"""
from datetime import date

import pymysql
from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .db import BusinessError, execute, query, retry_on_deadlock, tx
from .security import has_role, login_required

bp = Blueprint("people", __name__, url_prefix="/people")


def _require_admin():
    if not has_role("ADMIN"):
        flash("仅研究所管理员可以维护人员与账号。", "error")
        return False
    return True


def _parse_date(value, label):
    """把可选的 YYYY-MM-DD 字符串转成 date；非法格式转为业务错误。"""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BusinessError(label + "格式不正确，应为 YYYY-MM-DD。")


@retry_on_deadlock
def _create_person_with_account(institute_id, form, role_ids, operator_id, password_hash):
    """人员、账号、角色写入同一事务；死锁/锁等待超时由装饰器重放。"""
    with tx() as db, db.cursor() as cur:
        cur.execute(
            """INSERT INTO person (institute_id, name, employee_no, contact, person_type,
                                   title_grade, join_date, status)
               VALUES (%s, %s, %s, %s, %s, %s, %s, 'ACTIVE')""",
            (institute_id, form["name"], form["employee_no"], form["contact"] or None,
             form["person_type"], form["title_grade"] or None, form["join_date"] or None),
        )
        person_id = cur.lastrowid
        cur.execute(
            "INSERT INTO account (person_id, login_name, password_hash, status) VALUES (%s, %s, %s, 'ENABLED')",
            (person_id, form["login_name"], password_hash),
        )
        account_id = cur.lastrowid
        for role_id in role_ids:
            cur.execute(
                "INSERT INTO account_role (account_id, role_id, granted_by) VALUES (%s, %s, %s)",
                (account_id, role_id, operator_id),
            )


@retry_on_deadlock
def _apply_role_changes(account_id, wanted, operator_id):
    """按差额更新角色；锁定账号与有效角色行，失败或死锁时整体回滚重放。"""
    with tx() as db, db.cursor() as cur:
        cur.execute(
            "SELECT account_id FROM account WHERE account_id = %s FOR UPDATE",
            (account_id,),
        )
        cur.execute(
            """
            SELECT ar.account_role_id, ar.role_id
            FROM account_role ar
            WHERE ar.account_id = %s AND ar.revoked_at IS NULL
            FOR UPDATE
            """,
            (account_id,),
        )
        current = cur.fetchall()
        current_ids = {r["role_id"] for r in current}

        for row in current:
            if row["role_id"] not in wanted:
                cur.execute(
                    """UPDATE account_role SET revoked_at=NOW(), revoked_by=%s
                       WHERE account_role_id=%s""",
                    (operator_id, row["account_role_id"]),
                )
        for role_id in wanted - current_ids:
            cur.execute(
                "INSERT INTO account_role (account_id, role_id, granted_by) VALUES (%s, %s, %s)",
                (account_id, role_id, operator_id),
            )


@retry_on_deadlock
def _save_institute(institute_id, name, intro, leader_person_id, operator_id):
    """保存研究所信息并记录操作日志；死锁/锁等待超时由装饰器重放。"""
    with tx() as db, db.cursor() as cur:
        cur.execute(
            """UPDATE institute
               SET name = %s, intro = %s, leader_person_id = %s
               WHERE institute_id = %s""",
            (name, intro or None, leader_person_id, institute_id),
        )
        cur.execute(
            """INSERT INTO operation_log
                   (operator_person_id, object_type, object_id, action, detail)
               VALUES (%s, 'INSTITUTE', %s, 'UPDATE', %s)""",
            (operator_id, institute_id, "更新研究所名称、简介或负责人"),
        )


@retry_on_deadlock
def _save_person(person_id, institute_id, form, join_date, leave_date, operator_id, leaving):
    """保存人员档案并记录日志；离所时按未结束批次决定保留仅作者确认或停用。"""
    keep_author_account = False
    with tx() as db, db.cursor() as cur:
        cur.execute(
            """UPDATE person
               SET name = %s, employee_no = %s, contact = %s, person_type = %s,
                   title_grade = %s, join_date = %s, leave_date = %s, status = %s
               WHERE person_id = %s AND institute_id = %s""",
            (form["name"], form["employee_no"], form["contact"] or None,
             form["person_type"], form["title_grade"] or None,
             join_date, leave_date, form["status"], person_id, institute_id),
        )
        if leaving:
            # 仅当仍有人在未结束批次中等待本人确认时，才保留“仅作者确认”登录权限；
            # 批次结束后由 revoke_author_only_accounts()/登录检查彻底停用。
            cur.execute(
                """SELECT 1 FROM batch_author ba JOIN batch b ON b.batch_id = ba.batch_id
                   WHERE ba.person_id = %s AND b.ended_at IS NULL LIMIT 1""",
                (person_id,),
            )
            keep_author_account = cur.fetchone() is not None
            if keep_author_account:
                cur.execute(
                    """UPDATE account SET status = 'AUTHOR_ONLY'
                       WHERE person_id = %s AND status = 'ENABLED'""",
                    (person_id,),
                )
            else:
                cur.execute(
                    """UPDATE account SET status = 'DISABLED'
                       WHERE person_id = %s AND status IN ('ENABLED', 'AUTHOR_ONLY')""",
                    (person_id,),
                )
        cur.execute(
            """INSERT INTO operation_log
                   (operator_person_id, object_type, object_id, action, detail)
               VALUES (%s, 'PERSON', %s, %s, %s)""",
            (operator_id, person_id,
             "LEAVE" if leaving else "UPDATE",
             ("办理离所；因仍有未结束批次待确认，保留仅作者确认登录权限"
              if leaving and keep_author_account else
              ("办理离所并停用登录账号" if leaving else "更新人员档案信息"))),
        )
    return keep_author_account


@bp.route("/new", methods=("GET", "POST"))
@login_required
def new_person():
    """录入人员并开通账号（同一事务内完成，人员与账号一一对应）。"""
    if not _require_admin():
        return redirect(url_for("main.todo"))
    roles = query("SELECT * FROM role ORDER BY role_id")

    if request.method == "GET":
        return render_template("people_new.html", roles=roles, selected_role_ids=[])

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
    role_ids = sorted({
        int(role_id)
        for role_id in request.form.getlist("role_ids")
        if str(role_id).isdigit()
    })
    valid_role_ids = {r["role_id"] for r in roles}
    errors = []
    if not form["name"]:
        errors.append("姓名不能为空。")
    if not form["employee_no"]:
        errors.append("工号/学号不能为空。")
    if not form["login_name"]:
        errors.append("登录名不能为空。")
    if form["person_type"] not in ("INTERNAL", "EXTERNAL"):
        errors.append("人员类别不合法。")
    if not role_ids:
        errors.append("请至少选择一个角色。")
    elif any(role_id not in valid_role_ids for role_id in role_ids):
        errors.append("包含不存在的角色，请重新选择。")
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
        return render_template("people_new.html", roles=roles, form=form,
                               selected_role_ids=role_ids)

    password_hash = generate_password_hash(form["password"])
    _create_person_with_account(
        g.user["institute_id"], form, role_ids, g.user["person_id"], password_hash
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
               GROUP_CONCAT(r.role_code ORDER BY r.role_id SEPARATOR ',') AS role_codes,
               EXISTS(SELECT 1 FROM paper_author pa WHERE pa.person_id = p.person_id) AS is_author,
               EXISTS(SELECT 1 FROM batch_author ba JOIN batch b ON b.batch_id = ba.batch_id
                      WHERE ba.person_id = p.person_id AND b.ended_at IS NULL) AS has_open_batch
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


@bp.route("/institute", methods=("GET", "POST"))
@login_required
def institute_edit():
    """管理员维护本研究所的名称、简介与负责人。"""
    if not _require_admin():
        return redirect(url_for("main.todo"))

    institute = query(
        "SELECT * FROM institute WHERE institute_id = %s",
        (g.user["institute_id"],), one=True,
    )
    persons = query(
        """SELECT person_id, name, title_grade, person_type
           FROM person
           WHERE institute_id = %s AND status = 'ACTIVE' AND person_type = 'INTERNAL'
           ORDER BY person_id""",
        (g.user["institute_id"],),
    )
    if request.method == "GET":
        return render_template("institute_edit.html", institute=institute, persons=persons)

    form = {
        "name": (request.form.get("name") or "").strip(),
        "intro": (request.form.get("intro") or "").strip(),
        "leader_person_id": request.form.get("leader_person_id", type=int),
    }
    errors = []
    if not form["name"]:
        errors.append("研究所名称不能为空。")
    elif len(form["name"]) > 100:
        errors.append("研究所名称不能超过 100 个字。")
    if len(form["intro"]) > 500:
        errors.append("研究所简介不能超过 500 个字。")
    if not form["leader_person_id"] or not any(
            p["person_id"] == form["leader_person_id"] for p in persons):
        errors.append("请选择本所在职内部成员作为研究所负责人。")
    if not errors and query(
            "SELECT 1 FROM institute WHERE name = %s AND institute_id <> %s",
            (form["name"], g.user["institute_id"]), one=True):
        errors.append("研究所名称已被占用。")
    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("institute_edit.html", institute=institute,
                               persons=persons, form=form)

    try:
        _save_institute(
            g.user["institute_id"], form["name"], form["intro"],
            form["leader_person_id"], g.user["person_id"],
        )
    except pymysql.MySQLError:
        flash("保存失败，请检查名称是否重复后重试。", "error")
        return render_template("institute_edit.html", institute=institute,
                               persons=persons, form=form)
    flash("研究所信息已更新。", "success")
    return redirect(url_for("people.index"))


@bp.route("/<int:person_id>/edit", methods=("GET", "POST"))
@login_required
def edit_person(person_id):
    """维护人员档案与在所状态；办理离所时同时停用登录账号。"""
    if not _require_admin():
        return redirect(url_for("main.todo"))

    person = query(
        "SELECT * FROM person WHERE person_id = %s AND institute_id = %s",
        (person_id, g.user["institute_id"]), one=True,
    )
    if person is None:
        return render_template("error.html", message="人员不存在或不属于本所。"), 404
    leader = query(
        "SELECT leader_person_id FROM institute WHERE institute_id = %s",
        (g.user["institute_id"],), one=True,
    )
    if request.method == "GET":
        return render_template("person_edit.html", person=person, form=dict(person))

    form = {
        "name": (request.form.get("name") or "").strip(),
        "employee_no": (request.form.get("employee_no") or "").strip(),
        "contact": (request.form.get("contact") or "").strip(),
        "person_type": request.form.get("person_type") or "INTERNAL",
        "title_grade": (request.form.get("title_grade") or "").strip(),
        "join_date": (request.form.get("join_date") or "").strip(),
        "leave_date": (request.form.get("leave_date") or "").strip(),
        "status": request.form.get("status") or "ACTIVE",
    }
    errors = []
    if not form["name"]:
        errors.append("姓名不能为空。")
    elif len(form["name"]) > 50:
        errors.append("姓名不能超过 50 个字。")
    if not form["employee_no"]:
        errors.append("工号/学号不能为空。")
    elif len(form["employee_no"]) > 30:
        errors.append("工号/学号不能超过 30 个字。")
    if len(form["contact"]) > 100:
        errors.append("联系方式不能超过 100 个字。")
    if len(form["title_grade"]) > 50:
        errors.append("职称/年级不能超过 50 个字。")
    if form["person_type"] not in ("INTERNAL", "EXTERNAL"):
        errors.append("人员类别不合法。")
    if form["status"] not in ("ACTIVE", "LEFT"):
        errors.append("在所状态不合法。")
    if not errors and query(
            """SELECT 1 FROM person
               WHERE institute_id = %s AND employee_no = %s AND person_id <> %s""",
            (g.user["institute_id"], form["employee_no"], person_id), one=True):
        errors.append("该工号/学号在本所已存在。")

    join_date = leave_date = None
    if not errors:
        try:
            join_date = _parse_date(form["join_date"], "加入时间")
            leave_date = _parse_date(form["leave_date"], "离所时间")
        except BusinessError as exc:
            errors.append(str(exc))
    if not errors:
        if form["status"] == "LEFT" and leave_date is None:
            errors.append("离所人员必须填写离所时间。")
        if form["status"] == "ACTIVE":
            leave_date = None
        if join_date and leave_date and leave_date < join_date:
            errors.append("离所时间不能早于加入时间。")
        if person_id == g.user["person_id"] and form["status"] == "LEFT":
            errors.append("不能将当前登录人员办理离所。")
        if leader and leader["leader_person_id"] == person_id:
            if form["status"] == "LEFT":
                errors.append("该人员是研究所负责人，请先在研究所信息中更换负责人。")
            if form["person_type"] != "INTERNAL":
                errors.append("研究所负责人必须为内部成员，请先更换负责人。")
        if not errors and form["status"] == "LEFT" and person["status"] != "LEFT":
            owned = query(
                "SELECT COUNT(*) AS n FROM paper WHERE owner_person_id = %s",
                (person_id,), one=True,
            )["n"]
            if owned:
                errors.append(
                    "该人员仍是 %d 篇论文的负责人，请先由本所管理员在论文信息中变更负责人后再办理离所。" % owned
                )
    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("person_edit.html", person=person, form=form)

    leaving = form["status"] == "LEFT"
    keep_author_account = False
    try:
        keep_author_account = _save_person(
            person_id, g.user["institute_id"], form, join_date, leave_date,
            g.user["person_id"], leaving,
        )
    except pymysql.MySQLError:
        flash("保存失败，请检查输入后重试。", "error")
        return render_template("person_edit.html", person=person, form=form)
    if leaving:
        if keep_author_account:
            flash("人员信息已更新；该人员仍有未结束批次待确认，已保留仅作者确认登录权限，批次结束后彻底停用。", "success")
        else:
            flash("人员信息已更新，登录账号已停用。", "success")
    else:
        flash("人员信息已更新。", "success")
    return redirect(url_for("people.index"))


@bp.route("/<int:person_id>/account-status", methods=("POST",))
@login_required
def toggle_account(person_id):
    if not _require_admin():
        return redirect(url_for("people.index"))
    person = query(
        "SELECT person_id FROM person WHERE person_id = %s AND institute_id = %s",
        (person_id, g.user["institute_id"]), one=True,
    )
    if person is None:
        return render_template("error.html", message="人员不存在或不属于本所。"), 404
    if person_id == g.user["person_id"]:
        flash("不能停用当前登录账号。", "error")
        return redirect(url_for("people.index"))

    row = query(
        "SELECT account_id, status FROM account WHERE person_id = %s", (person_id,), one=True
    )
    if row is None:
        flash("该人员尚未开通账号。", "error")
        return redirect(url_for("people.index"))

    person = query(
        """SELECT p.name,
                  EXISTS(SELECT 1 FROM paper_author pa WHERE pa.person_id = p.person_id) AS is_author,
                  EXISTS(SELECT 1 FROM batch_author ba JOIN batch b ON b.batch_id = ba.batch_id
                         WHERE ba.person_id = p.person_id AND b.ended_at IS NULL) AS has_open_batch
           FROM person p WHERE p.person_id = %s""",
        (person_id,), one=True,
    )
    current = row["status"]
    if current == "ENABLED":
        target = "AUTHOR_ONLY" if (person and person["has_open_batch"]) else "DISABLED"
    else:
        target = "ENABLED"
    execute("UPDATE account SET status=%s WHERE account_id=%s", (target, row["account_id"]))
    if target == "AUTHOR_ONLY":
        flash("账号已停用；该人员仍是共同作者，已保留仅作者确认登录权限，相关未结束批次全部结束后会自动彻底停用。", "warning")
    elif target == "DISABLED" and current == "ENABLED" and person and person["is_author"]:
        flash("账号已停用；该人员仍是共同作者，但当前没有其参与的未结束批次，后续如发起新批次需重新启用账号。", "warning")
    elif target == "DISABLED":
        flash("账号已停用。", "success")
    else:
        flash("账号已启用。", "success")
    return redirect(url_for("people.index"))


@bp.route("/<int:person_id>/roles", methods=("POST",))
@login_required
def update_roles(person_id):
    """按提交结果计算差额：新增插入一条记录，移除则写撤销时间（不删除历史）。"""
    if not _require_admin():
        return redirect(url_for("people.index"))
    person = query(
        "SELECT person_id FROM person WHERE person_id = %s AND institute_id = %s",
        (person_id, g.user["institute_id"]), one=True,
    )
    if person is None:
        return render_template("error.html", message="人员不存在或不属于本所。"), 404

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
    if not wanted:
        flash("该账号至少保留一个角色；如不再使用，请先停用账号。", "error")
        return redirect(url_for("people.index"))
    valid_role_ids = {r["role_id"] for r in query("SELECT role_id FROM role")}
    if any(role_id not in valid_role_ids for role_id in wanted):
        flash("包含不存在的角色，请重新选择。", "error")
        return redirect(url_for("people.index"))
    _apply_role_changes(account["account_id"], wanted, g.user["person_id"])
    flash("角色已更新，变更记录已保留。", "success")
    return redirect(url_for("people.index"))
