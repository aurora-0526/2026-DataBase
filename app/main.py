# -*- coding: utf-8 -*-
"""主流程：待办、论文详情、作者确认、管理员审核、实验追溯、材料上传。"""

import hashlib
import os

import pymysql
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .db import BusinessError, call_proc, execute, query, tx
from .security import has_role, login_required
from .services import (
    EDITABLE_STATUSES,
    batch_authors,
    batch_history,
    batch_snapshot,
    board_rows,
    confirmations,
    counts,
    current_batch,
    download_stats,
    experiment_of,
    get_batch,
    get_paper,
    is_batch_author,
    latest_batch,
    list_papers,
    materials,
    my_confirmation,
    next_version_no,
    paper_filter_options,
    trace_graph,
    STATUS_META,
)

bp = Blueprint("main", __name__)

# 材料类型与允许上传的扩展名（普通上传：按类型限制格式，大小由 MAX_CONTENT_LENGTH 限制）
MATERIAL_TYPES = (
    "PAPER_DRAFT", "PAPER_SUBMISSION", "PAPER_REVISION", "PAPER_ACCEPTED", "PAPER_FINAL",
    "CODE", "RAW_DATA", "DATA_DICT", "CONFIG", "LOG", "RESULT", "FIGURE", "NOTE",
)
ALLOWED_EXT = {
    ".pdf", ".doc", ".docx", ".zip", ".tar", ".gz", ".csv", ".yaml", ".yml",
    ".log", ".txt", ".json", ".png", ".jpg", ".jpeg",
}


def _is_admin():
    return has_role("ADMIN")


def _is_owner(paper_id):
    paper = get_paper(paper_id)
    return bool(paper) and paper["owner_person_id"] == g.user["person_id"]


def _same_institute(paper):
    return bool(paper) and paper["institute_id"] == g.user["institute_id"]


def _paper_readable(paper):
    """本所论文可读；公开级别的论文对外所可见（提高项：多研究所）。"""
    return _same_institute(paper) or (bool(paper) and paper["public_level"] == "PUBLIC")


def _can_edit_material(paper):
    """材料维护权限：本所 + 负责人 / 管理员 / 授权维护成员。"""
    if not _same_institute(paper):
        return False
    return (
        paper["owner_person_id"] == g.user["person_id"]
        or _is_admin()
        or has_role("MAINTAINER")
    )


def _batch_readable(batch):
    """批次属于本所论文才可查看/处理（服务端校验，不能只靠页面隐藏）。"""
    paper = get_paper(batch["paper_id"]) if batch else None
    return _same_institute(paper) and bool(paper)


def _store_version(material_id, file_storage, note):
    """落盘并登记新版本：计算 SHA-256、大小与存储标识，历史版本只增不改。"""
    original = os.path.basename((file_storage.filename or "").replace("\\", "/"))
    ext = os.path.splitext(original)[1].lower()
    if not original:
        raise ValueError("请选择要上传的文件。")
    if ext not in ALLOWED_EXT:
        raise ValueError("不支持的文件类型：%s。" % (ext or "无扩展名"))

    upload_dir = current_app.config["UPLOAD_DIR"]
    os.makedirs(upload_dir, exist_ok=True)
    stamp = datetime_stamp()
    storage_key = "%s_%s_%s" % (material_id, stamp, original)

    digest = hashlib.sha256()
    size = 0
    target = os.path.join(upload_dir, storage_key)
    with open(target, "wb") as out:
        while True:
            chunk = file_storage.stream.read(64 * 1024)
            if not chunk:
                break
            digest.update(chunk)
            out.write(chunk)
            size += len(chunk)

    version_no = next_version_no(material_id)
    version_id = execute(
        """INSERT INTO material_version
               (material_id, version_no, file_name, file_format, file_size,
                storage_key, sha256, uploader_id, change_note)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (material_id, version_no, original, ext.lstrip(".") or "bin", size,
         storage_key, digest.hexdigest(), g.user["person_id"], note or None),
    )
    return version_id, version_no


def datetime_stamp():
    from datetime import datetime

    return datetime.now().strftime("%Y%m%d%H%M%S")


def _back_paper(paper_id, tab="materials"):
    return redirect(url_for("main.paper_detail", paper_id=paper_id, tab=tab))


def _back_confirm(batch_id):
    return redirect(url_for("main.confirm_page", batch_id=batch_id))


def _back_review(batch_id):
    return redirect(url_for("main.review_page", batch_id=batch_id))


def _proc_error(exc):
    """存储过程用 SIGNAL SQLSTATE '45000' 报业务错误，MySQL 客户端错误码为 1644。"""
    if isinstance(exc, pymysql.err.OperationalError) and exc.args and exc.args[0] == 1644:
        return exc.args[1]
    return "操作失败：%s" % exc


@bp.route("/todo")
@login_required
def todo():
    me = g.user["person_id"]
    inst = g.user["institute_id"]

    my_confirm = query(
        """
        SELECT b.batch_id, b.round_no, b.status, b.initiated_at, p.paper_id, p.title,
               (SELECT COUNT(*) FROM batch_author WHERE batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation
                 WHERE batch_id = b.batch_id AND status = 'CONFIRMED') AS confirmed_cnt,
               COALESCE(c.status, 'PENDING') AS my_status
        FROM batch b
        JOIN paper p ON p.paper_id = b.paper_id
        JOIN batch_author ba ON ba.batch_id = b.batch_id AND ba.person_id = %s
        LEFT JOIN confirmation c ON c.batch_id = b.batch_id AND c.person_id = %s
        WHERE b.ended_at IS NULL AND b.status IN ('PENDING_AUTHORS', 'READY_TO_SUBMIT')
        ORDER BY b.initiated_at DESC
        """,
        (me, me),
    )

    my_submit = query(
        """
        SELECT b.batch_id, b.round_no, b.status, p.paper_id, p.title,
               (SELECT COUNT(*) FROM batch_author WHERE batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation
                 WHERE batch_id = b.batch_id AND status = 'CONFIRMED') AS confirmed_cnt
        FROM batch b JOIN paper p ON p.paper_id = b.paper_id
        WHERE b.ended_at IS NULL AND b.status IN ('DRAFT', 'READY_TO_SUBMIT')
          AND p.owner_person_id = %s
        ORDER BY b.round_no DESC
        """,
        (me,),
    )

    my_review = []
    my_sharing = []
    if _is_admin():
        my_review = query(
            """
            SELECT b.batch_id, b.round_no, b.status, r.submitted_at, p.paper_id, p.title,
                   (SELECT COUNT(*) FROM batch_author WHERE batch_id = b.batch_id) AS author_total,
                   (SELECT COUNT(*) FROM confirmation
                     WHERE batch_id = b.batch_id AND status = 'CONFIRMED') AS confirmed_cnt
            FROM batch b
            JOIN paper p ON p.paper_id = b.paper_id
            LEFT JOIN review r ON r.batch_id = b.batch_id
            WHERE b.status IN ('PENDING_REVIEW', 'IN_REVIEW') AND p.institute_id = %s
            ORDER BY r.submitted_at
            """,
            (inst,),
        )
        my_sharing = query(
            """
            SELECT ar.request_id, ar.status, ar.created_at, ar.reason,
                   p.name AS applicant_name, pa.title
            FROM access_request ar
            JOIN person p ON p.person_id = ar.applicant_person_id
            JOIN paper pa ON pa.paper_id = ar.paper_id
            WHERE ar.status = 'PENDING' AND pa.institute_id = %s
            ORDER BY ar.created_at
            """,
            (inst,),
        )

    my_requests = query(
        """
        SELECT ar.request_id, ar.status, ar.created_at, ar.reason, pa.title
        FROM access_request ar JOIN paper pa ON pa.paper_id = ar.paper_id
        WHERE ar.applicant_person_id = %s
        ORDER BY ar.created_at DESC
        """,
        (me,),
    )

    return render_template(
        "todo.html",
        my_confirm=my_confirm,
        my_submit=my_submit,
        my_review=my_review,
        my_sharing=my_sharing,
        my_requests=my_requests,
    )


@bp.route("/papers")
@login_required
def papers():
    owner_id = request.args.get("owner_id", type=int)
    author_id = request.args.get("author_id", type=int)
    batch_status = (request.args.get("status") or "").strip() or None
    keyword = (request.args.get("q") or "").strip() or None
    rows = list_papers(g.user["institute_id"], owner_id, author_id, batch_status, keyword)
    return render_template(
        "papers.html",
        papers=rows,
        people=paper_filter_options(g.user["institute_id"]),
        filters={"owner_id": owner_id, "author_id": author_id, "status": batch_status, "q": keyword or ""},
        status_options=STATUS_META,
    )


@bp.route("/board")
@login_required
def board():
    """管理员看板：按汇交状态筛选，显示确认进度、未确认与有异议人员。"""
    if not _is_admin():
        return render_template("error.html", message="仅研究所管理员可以查看看板。"), 403
    status = (request.args.get("status") or "").strip() or None
    rows = board_rows(g.user["institute_id"], status)
    return render_template(
        "board.html", rows=rows, status=status, status_options=STATUS_META
    )


@bp.route("/papers/<int:paper_id>")
@login_required
def paper_detail(paper_id):
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not _paper_readable(paper):
        return render_template(
            "error.html",
            message="该论文属于其他研究所且未公开，无权查看。",
        ), 403
    tab = request.args.get("tab", "overview")
    batch = current_batch(paper_id) or latest_batch(paper_id)
    total, confirmed = counts(batch["batch_id"]) if batch else (0, 0)
    return render_template(
        "paper.html",
        paper=paper,
        tab=tab,
        batch=batch,
        author_total=total,
        confirmed_cnt=confirmed,
        authors=batch_authors(batch["batch_id"]) if batch else [],
        current_authors=query(
            """SELECT pa.author_order, pa.person_id, p.name, p.employee_no,
                      p.person_type AS author_type, pa.is_corresponding, pa.affiliation
               FROM paper_author pa JOIN person p ON p.person_id = pa.person_id
               WHERE pa.paper_id = %s ORDER BY pa.author_order""",
            (paper_id,),
        ),
        snapshot=batch_snapshot(batch["batch_id"]) if batch else [],
        history=batch_history(paper_id),
        material_rows=materials(paper_id),
        material_list=query(
            "SELECT material_id, material_type, name FROM material WHERE paper_id = %s ORDER BY material_id",
            (paper_id,),
        ),
        material_stats={row["version_id"]: row for row in download_stats(paper_id)},
        material_types=MATERIAL_TYPES,
        can_edit=_can_edit_material(paper),
        experiment=experiment_of(paper_id),
        current_batch_id=current_batch(paper_id)["batch_id"] if current_batch(paper_id) else None,
    )


@bp.route("/papers/new", methods=("GET", "POST"))
@login_required
def new_paper():
    """创建论文项目：负责人由本所人员中选择，作者名单在创建后维护。"""
    if not (has_role("AUTHOR_OWNER") or _is_admin()):
        return render_template("error.html", message="仅论文负责人或管理员可以创建论文项目。"), 403
    persons = query(
        """SELECT person_id, name, person_type, title_grade FROM person
           WHERE institute_id = %s AND status = 'ACTIVE' ORDER BY person_id""",
        (g.user["institute_id"],),
    )
    if request.method == "GET":
        return render_template("paper_new.html", persons=persons)

    title = (request.form.get("title") or "").strip()
    owner_id = request.form.get("owner_person_id", type=int)
    if not title:
        flash("论文标题不能为空。", "error")
        return render_template("paper_new.html", persons=persons)
    if not owner_id or not any(p["person_id"] == owner_id for p in persons):
        flash("请选择本所人员作为论文负责人。", "error")
        return render_template("paper_new.html", persons=persons)

    public_level = request.form.get("public_level") or "INSTITUTE"
    if public_level not in ("PUBLIC", "INSTITUTE", "PROJECT", "CUSTOM"):
        public_level = "INSTITUTE"
    paper_id = execute(
        """INSERT INTO paper (institute_id, owner_person_id, title, abstract, keywords,
                              research_field, venue, submission_status, doi, public_level)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (g.user["institute_id"], owner_id, title,
         (request.form.get("abstract") or "").strip() or None,
         (request.form.get("keywords") or "").strip() or None,
         (request.form.get("research_field") or "").strip() or None,
         (request.form.get("venue") or "").strip() or None,
         request.form.get("submission_status") or "DRAFT",
         (request.form.get("doi") or "").strip() or None,
         public_level),
    )
    flash("论文已创建，请继续维护作者名单并上传材料。", "success")
    return redirect(url_for("main.paper_detail", paper_id=paper_id, tab="authors"))


@bp.route("/papers/<int:paper_id>/authors", methods=("GET", "POST"))
@login_required
def paper_authors_page(paper_id):
    """维护作者名单：顺序、通讯作者与单位；批次快照不受影响。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not _paper_readable(paper):
        return render_template("error.html", message="该论文属于其他研究所且未公开，无权查看。"), 403

    editable = _can_edit_material(paper)
    if request.method == "POST":
        if not editable:
            flash("你没有维护该论文作者名单的权限。", "error")
            return redirect(url_for("main.paper_authors_page", paper_id=paper_id))
        person_ids = request.form.getlist("person_id")
        orders = request.form.getlist("author_order")
        corresponding = set(request.form.getlist("corresponding"))
        affiliations = request.form.getlist("affiliation")

        rows, used_orders, errors = [], set(), []
        for i, pid in enumerate(person_ids):
            order_raw = (orders[i] if i < len(orders) else "").strip()
            if not order_raw:
                continue
            if not order_raw.isdigit() or int(order_raw) <= 0:
                errors.append("作者顺序必须是正整数。")
                break
            order = int(order_raw)
            if order in used_orders:
                errors.append("作者顺序不能重复（%d 出现多次）。" % order)
                break
            used_orders.add(order)
            rows.append((int(pid), order, 1 if pid in corresponding else 0,
                         (affiliations[i].strip() if i < len(affiliations) else "") or None))
        if not errors and not rows:
            errors.append("作者名单不能为空。")
        if errors:
            for message in errors:
                flash(message, "error")
            return redirect(url_for("main.paper_authors_page", paper_id=paper_id))

        execute("DELETE FROM paper_author WHERE paper_id = %s", (paper_id,))
        for pid, order, is_corr, aff in rows:
            execute(
                """INSERT INTO paper_author (paper_id, person_id, author_order, is_corresponding, affiliation)
                   VALUES (%s, %s, %s, %s, %s)""",
                (paper_id, pid, order, is_corr, aff),
            )
        open_batch = current_batch(paper_id)
        if open_batch:
            flash("作者名单已更新。注意：当前批次快照不受影响，变更需在下一轮批次生效。", "warning")
        else:
            flash("作者名单已保存。", "success")
        return redirect(url_for("main.paper_detail", paper_id=paper_id, tab="authors"))

    persons = query(
        """SELECT person_id, name, employee_no, person_type, title_grade, institute_id
           FROM person WHERE institute_id = %s AND status = 'ACTIVE' ORDER BY person_id""",
        (g.user["institute_id"],),
    )
    current = {
        row["person_id"]: row
        for row in query("SELECT * FROM paper_author WHERE paper_id = %s", (paper_id,))
    }
    return render_template(
        "paper_authors.html", paper=paper, persons=persons, current=current, can_edit=editable
    )


@bp.route("/papers/<int:paper_id>/experiments/new", methods=("GET", "POST"))
@login_required
def new_experiment(paper_id):
    """登记实验任务与一次运行，并可同时登记结果（图表编号 / 指标 / 结论）。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not _paper_readable(paper):
        return render_template("error.html", message="该论文属于其他研究所且未公开，无权查看。"), 403
    if not _can_edit_material(paper):
        return render_template("error.html", message="你没有登记该论文实验的权限。"), 403

    versions = query(
        """SELECT mv.version_id, mv.version_no, mv.file_name, m.material_type
           FROM material_version mv JOIN material m ON m.material_id = mv.material_id
           WHERE m.paper_id = %s ORDER BY m.material_type, mv.version_no DESC""",
        (paper_id,),
    )

    def _options(kind):
        return [v for v in versions if v["material_type"] == kind]

    if request.method == "GET":
        return render_template(
            "experiment_new.html", paper=paper, versions=versions,
            code_versions=_options("CODE"), data_versions=_options("RAW_DATA"),
            config_versions=_options("CONFIG"), log_versions=_options("LOG"),
            result_versions=_options("RESULT"),
        )

    purpose = (request.form.get("purpose") or "").strip()
    code_id = request.form.get("code_version_id", type=int)
    data_id = request.form.get("data_version_id", type=int)
    if not purpose:
        flash("请填写实验目的。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))
    if not code_id or not data_id:
        flash("必须选择本次运行实际使用的代码版本与数据版本。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))
    valid = {v["version_id"]: v for v in versions}
    if code_id not in valid or valid[code_id]["material_type"] != "CODE":
        flash("代码版本必须选择本论文的材料类型为 CODE 的版本。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))
    if data_id not in valid or valid[data_id]["material_type"] != "RAW_DATA":
        flash("数据版本必须选择本论文的材料类型为 RAW_DATA 的版本。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))

    config_id = request.form.get("config_version_id", type=int) or None
    log_id = request.form.get("log_version_id", type=int) or None
    for vid, kind, label in ((config_id, "CONFIG", "配置"), (log_id, "LOG", "日志")):
        if vid and (vid not in valid or valid[vid]["material_type"] != kind):
            flash("%s版本必须是本论文对应的材料版本。" % label, "error")
            return redirect(url_for("main.new_experiment", paper_id=paper_id))

    task_id = execute(
        """INSERT INTO experiment_task (paper_id, purpose, plan, metric, created_by)
           VALUES (%s, %s, %s, %s, %s)""",
        (paper_id, purpose, (request.form.get("plan") or "").strip() or None,
         (request.form.get("metric") or "").strip() or None, g.user["person_id"]),
    )
    run_no = 1
    run_id = execute(
        """INSERT INTO experiment_run (task_id, run_no, code_version_id, data_version_id,
                                      config_version_id, params_text, hw_env, sw_env,
                                      started_at, ended_at, run_status, log_version_id,
                                      operator_person_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (task_id, run_no, code_id, data_id, config_id,
         (request.form.get("params_text") or "").strip() or None,
         (request.form.get("hw_env") or "").strip() or None,
         (request.form.get("sw_env") or "").strip() or None,
         request.form.get("started_at") or None, request.form.get("ended_at") or None,
         request.form.get("run_status") or "SUCCESS", log_id, g.user["person_id"]),
    )

    result_id = request.form.get("result_version_id", type=int)
    if result_id:
        if result_id not in valid or valid[result_id]["material_type"] != "RESULT":
            flash("结果版本必须是本论文材料类型为 RESULT 的版本。", "error")
        else:
            execute(
                """INSERT INTO experiment_result (run_id, result_version_id, metric_value,
                                                  figure_no, conclusion)
                   VALUES (%s, %s, %s, %s, %s)""",
                (run_id, result_id,
                 (request.form.get("metric_value") or "").strip() or None,
                 (request.form.get("figure_no") or "").strip() or None,
                 (request.form.get("conclusion") or "").strip() or None),
            )
    flash("实验与运行已登记，可从结果反查实际使用的版本。", "success")
    return redirect(url_for("main.paper_detail", paper_id=paper_id, tab="experiments"))


@bp.route("/papers/<int:paper_id>/materials/upload", methods=("POST",))
@login_required
def upload_material(paper_id):
    """上传入口：material_id 为空时新建材料并写入 V1，否则为该材料追加新版本。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not _can_edit_material(paper):
        flash("你没有维护该论文材料的权限。", "error")
        return _back_paper(paper_id)

    material_id = request.form.get("material_id", type=int)
    note = (request.form.get("change_note") or "").strip()
    file_storage = request.files.get("file")

    if material_id:
        row = query(
            "SELECT material_id FROM material WHERE material_id = %s AND paper_id = %s",
            (material_id, paper_id),
            one=True,
        )
        if row is None:
            return render_template("error.html", message="材料不存在或不属于该论文。"), 404
        if len(note) < 2:
            flash("请填写修改说明（至少 2 个字），便于追溯版本差异。", "error")
            return _back_paper(paper_id)
        try:
            _version_id, version_no = _store_version(material_id, file_storage, note)
        except ValueError as exc:
            flash(str(exc), "error")
            return _back_paper(paper_id)
        flash("已上传新版本 V%d，历史版本保持不变。" % version_no, "success")
        return _back_paper(paper_id)

    material_type = (request.form.get("material_type") or "").strip()
    name = (request.form.get("name") or "").strip()
    if material_type not in MATERIAL_TYPES:
        flash("请选择合法的材料类型。", "error")
        return _back_paper(paper_id)
    if not name:
        flash("请填写材料名称。", "error")
        return _back_paper(paper_id)

    material_id = execute(
        """INSERT INTO material (paper_id, material_type, name, description, created_by)
           VALUES (%s, %s, %s, %s, %s)""",
        (paper_id, material_type, name, note or None, g.user["person_id"]),
    )
    try:
        _version_id, version_no = _store_version(material_id, file_storage, note)
    except ValueError as exc:
        execute("DELETE FROM material WHERE material_id = %s AND paper_id = %s",
                (material_id, paper_id))
        flash(str(exc), "error")
        return _back_paper(paper_id)

    flash("已新建材料「%s」并上传 V%d。" % (name, version_no), "success")
    return _back_paper(paper_id)


@bp.route("/batches/<int:batch_id>/confirm")
@login_required
def confirm_page(batch_id):
    batch = get_batch(batch_id)
    if batch is None:
        return render_template("error.html", message="批次不存在。"), 404
    if not (
        is_batch_author(batch_id, g.user["person_id"])
        or _is_owner(batch["paper_id"])
        or (_is_admin() and _same_institute(get_paper(batch["paper_id"])))
    ):
        return render_template("error.html", message="你不是本批次作者，无权查看本批次内容。"), 403

    total, confirmed = counts(batch_id)
    rec = my_confirmation(batch_id, g.user["person_id"])
    editable = (batch["ended_at"] is None) and batch["status"] in EDITABLE_STATUSES
    return render_template(
        "confirm.html",
        batch=batch,
        authors=confirmations(batch_id),
        snapshot=batch_snapshot(batch_id),
        my_rec=rec,
        is_author=is_batch_author(batch_id, g.user["person_id"]),
        is_owner=_is_owner(batch["paper_id"]),
        editable=editable,
        author_total=total,
        confirmed_cnt=confirmed,
    )


def _lock_batch(cur, batch_id):
    """锁定批次行：确认/撤回/异议与提交审核共用同一把行锁，避免并发交错。"""
    cur.execute(
        "SELECT batch_id, status, ended_at, paper_id FROM batch WHERE batch_id = %s FOR UPDATE",
        (batch_id,),
    )
    return cur.fetchone()


def _refresh_status(cur, batch_id):
    """事务内按确认进度迁移 PENDING_AUTHORS / READY_TO_SUBMIT。"""
    cur.execute("SELECT COUNT(*) AS total FROM batch_author WHERE batch_id = %s", (batch_id,))
    total = cur.fetchone()["total"]
    cur.execute(
        "SELECT COUNT(*) AS confirmed FROM confirmation WHERE batch_id = %s AND status = 'CONFIRMED'",
        (batch_id,),
    )
    confirmed = cur.fetchone()["confirmed"]
    target = "READY_TO_SUBMIT" if total > 0 and confirmed == total else "PENDING_AUTHORS"
    cur.execute(
        """UPDATE batch SET status = %s
           WHERE batch_id = %s AND status IN ('PENDING_AUTHORS', 'READY_TO_SUBMIT')""",
        (target, batch_id),
    )


@bp.route("/batches/<int:batch_id>/confirm", methods=("POST",))
@login_required
def do_confirm(batch_id):
    me = g.user["person_id"]
    try:
        with tx() as db:
            with db.cursor() as cur:
                batch = _lock_batch(cur, batch_id)
                if batch is None:
                    raise BusinessError("批次不存在。")
                if batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
                    raise BusinessError("批次当前状态不可确认。")
                cur.execute(
                    "SELECT 1 FROM batch_author WHERE batch_id = %s AND person_id = %s",
                    (batch_id, me),
                )
                if cur.fetchone() is None:
                    raise BusinessError("你不是本批次作者，不能确认。")

                cur.execute(
                    "SELECT confirmation_id, status FROM confirmation WHERE batch_id = %s AND person_id = %s",
                    (batch_id, me),
                )
                rec = cur.fetchone()
                if rec is None:
                    cur.execute(
                        """INSERT INTO confirmation (batch_id, person_id, status, confirmed_at)
                           VALUES (%s, %s, 'CONFIRMED', NOW())""",
                        (batch_id, me),
                    )
                    cur.execute(
                        """INSERT INTO confirmation_log
                               (batch_id, person_id, action, from_status, to_status, operated_by)
                           VALUES (%s, %s, 'CONFIRM', NULL, 'CONFIRMED', %s)""",
                        (batch_id, me, me),
                    )
                else:
                    cur.execute(
                        """UPDATE confirmation SET status='CONFIRMED', confirmed_at=NOW(), comment=NULL
                           WHERE confirmation_id = %s""",
                        (rec["confirmation_id"],),
                    )
                    cur.execute(
                        """INSERT INTO confirmation_log
                               (batch_id, person_id, action, from_status, to_status, operated_by)
                           VALUES (%s, %s, 'CONFIRM', %s, 'CONFIRMED', %s)""",
                        (batch_id, me, rec["status"], me),
                    )
                _refresh_status(cur, batch_id)
        flash("已确认本批次冻结内容。", "success")
    except BusinessError as exc:
        flash(str(exc), "error")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/withdraw-confirm", methods=("POST",))
@login_required
def do_withdraw_confirm(batch_id):
    me = g.user["person_id"]
    try:
        with tx() as db:
            with db.cursor() as cur:
                batch = _lock_batch(cur, batch_id)
                if batch is None:
                    raise BusinessError("批次不存在。")
                if batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
                    raise BusinessError("批次当前状态不可撤回确认。")
                cur.execute(
                    "SELECT confirmation_id, status FROM confirmation WHERE batch_id = %s AND person_id = %s",
                    (batch_id, me),
                )
                rec = cur.fetchone()
                if rec is None or rec["status"] != "CONFIRMED":
                    raise BusinessError("当前没有可撤回的确认。")
                cur.execute(
                    "UPDATE confirmation SET status='WITHDRAWN', comment=NULL WHERE confirmation_id = %s",
                    (rec["confirmation_id"],),
                )
                cur.execute(
                    """INSERT INTO confirmation_log
                           (batch_id, person_id, action, from_status, to_status, operated_by)
                       VALUES (%s, %s, 'WITHDRAW', 'CONFIRMED', 'WITHDRAWN', %s)""",
                    (batch_id, me, me),
                )
                _refresh_status(cur, batch_id)
        flash("已撤回确认，批次回到待共同作者确认。", "info")
    except BusinessError as exc:
        flash(str(exc), "error")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/dispute", methods=("POST",))
@login_required
def do_dispute(batch_id):
    """任一作者提出异议 → 本轮结束（DISPUTED）。"""
    me = g.user["person_id"]
    reason = (request.form.get("reason") or "").strip()
    try:
        with tx() as db:
            with db.cursor() as cur:
                batch = _lock_batch(cur, batch_id)
                if batch is None:
                    raise BusinessError("批次不存在。")
                if batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
                    raise BusinessError("批次当前状态不可提出异议。")
                cur.execute(
                    "SELECT 1 FROM batch_author WHERE batch_id = %s AND person_id = %s",
                    (batch_id, me),
                )
                if cur.fetchone() is None:
                    raise BusinessError("你不是本批次作者，不能提出异议。")
                if len(reason) < 4:
                    raise BusinessError("请至少填写 4 个字的异议理由。")

                cur.execute(
                    "SELECT confirmation_id, status FROM confirmation WHERE batch_id = %s AND person_id = %s",
                    (batch_id, me),
                )
                rec = cur.fetchone()
                from_status = rec["status"] if rec else None
                if rec is None:
                    cur.execute(
                        """INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment)
                           VALUES (%s, %s, 'DISPUTED', NULL, %s)""",
                        (batch_id, me, reason),
                    )
                else:
                    cur.execute(
                        """UPDATE confirmation SET status='DISPUTED', comment=%s, confirmed_at=NULL
                           WHERE confirmation_id = %s""",
                        (reason, rec["confirmation_id"]),
                    )
                cur.execute(
                    """INSERT INTO confirmation_log
                           (batch_id, person_id, action, from_status, to_status, comment, operated_by)
                       VALUES (%s, %s, 'DISPUTE', %s, 'DISPUTED', %s, %s)""",
                    (batch_id, me, from_status, reason, me),
                )
                cur.execute(
                    """UPDATE batch SET status='DISPUTED', ended_at=NOW(), ended_by=%s, end_reason=%s
                       WHERE batch_id = %s AND ended_at IS NULL""",
                    (me, reason, batch_id),
                )
        flash("异议已提交，本轮汇交结束；负责人需按修改后的内容创建新批次。", "warning")
    except BusinessError as exc:
        flash(str(exc), "error")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/submit", methods=("POST",))
@login_required
def do_submit(batch_id):
    batch = get_batch(batch_id)
    if batch is None:
        return _back_confirm(batch_id)
    if not _is_owner(batch["paper_id"]):
        flash("仅论文负责人可以提交审核。", "error")
        return _back_confirm(batch_id)
    try:
        call_proc("sp_submit_batch", (batch_id, g.user["person_id"]))
        flash("已提交审核，等待管理员受理。", "success")
    except Exception as exc:  # noqa: BLE001
        flash(_proc_error(exc), "error")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/withdraw", methods=("POST",))
@login_required
def do_withdraw_batch(batch_id):
    """负责人整体撤回：仅限未受理（待确认 / 待提交 / 待审核）。"""
    batch = get_batch(batch_id)
    if batch is None:
        return _back_confirm(batch_id)
    if not _is_owner(batch["paper_id"]):
        flash("仅论文负责人可以整体撤回。", "error")
        return _back_confirm(batch_id)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 4:
        flash("请至少填写 4 个字的撤回原因。", "error")
        return _back_confirm(batch_id)
    allowed = ("PENDING_AUTHORS", "READY_TO_SUBMIT", "PENDING_REVIEW")
    if batch["ended_at"] is not None or batch["status"] not in allowed:
        flash("当前状态不可整体撤回（进入审核中后只能由管理员退回）。", "error")
        return _back_confirm(batch_id)
    execute(
        """UPDATE batch SET status='WITHDRAWN', ended_at=NOW(), ended_by=%s, end_reason=%s
           WHERE batch_id=%s AND ended_at IS NULL""",
        (g.user["person_id"], reason, batch_id),
    )
    flash("已整体撤回，本轮结束；需要送审时请创建新批次。", "warning")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/review")
@login_required
def review_page(batch_id):
    if not _is_admin():
        return render_template("error.html", message="仅研究所管理员可以审核批次。"), 403
    batch = get_batch(batch_id)
    if batch is None:
        return render_template("error.html", message="批次不存在。"), 404
    if not _batch_readable(batch):
        return render_template(
            "error.html", message="该批次属于其他研究所的论文，无权审核。"
        ), 403
    total, confirmed = counts(batch_id)
    review = query("SELECT * FROM review WHERE batch_id = %s", (batch_id,), one=True)
    return render_template(
        "review.html",
        batch=batch,
        authors=confirmations(batch_id),
        snapshot=batch_snapshot(batch_id),
        review=review,
        author_total=total,
        confirmed_cnt=confirmed,
    )


@bp.route("/batches/<int:batch_id>/accept", methods=("POST",))
@login_required
def do_accept(batch_id):
    if not _is_admin():
        flash("仅研究所管理员可以受理批次。", "error")
        return _back_review(batch_id)
    batch = get_batch(batch_id)
    if batch is None or not _batch_readable(batch):
        flash("该批次不存在或属于其他研究所的论文，无权受理。", "error")
        return redirect(url_for("main.board"))
    try:
        call_proc("sp_accept_batch", (batch_id, g.user["person_id"]))
        flash("已受理，现在可以作出通过或退回决定。", "success")
    except Exception as exc:  # noqa: BLE001
        flash(_proc_error(exc), "error")
    return _back_review(batch_id)


@bp.route("/batches/<int:batch_id>/pass", methods=("POST",))
@login_required
def do_pass(batch_id):
    if not _is_admin():
        flash("仅研究所管理员可以通过批次。", "error")
        return _back_review(batch_id)
    batch = get_batch(batch_id)
    if batch is None or not _batch_readable(batch):
        flash("该批次不存在或属于其他研究所的论文，无权通过。", "error")
        return redirect(url_for("main.board"))
    try:
        call_proc("sp_pass_batch", (batch_id, g.user["person_id"]))
        flash("审核通过，已生成档案。", "success")
    except Exception as exc:  # noqa: BLE001
        flash(_proc_error(exc), "error")
    return _back_review(batch_id)


@bp.route("/batches/<int:batch_id>/return", methods=("POST",))
@login_required
def do_return(batch_id):
    if not _is_admin():
        flash("仅研究所管理员可以退回批次。", "error")
        return _back_review(batch_id)
    batch = get_batch(batch_id)
    if batch is None or not _batch_readable(batch):
        flash("该批次不存在或属于其他研究所的论文，无权退回。", "error")
        return redirect(url_for("main.board"))
    comment = (request.form.get("comment") or "").strip()
    if len(comment) < 4:
        flash("请至少填写 4 个字的退回意见。", "error")
        return _back_review(batch_id)
    try:
        call_proc("sp_return_batch", (batch_id, g.user["person_id"], comment))
        flash("已退回修改，本轮结束。", "warning")
    except Exception as exc:  # noqa: BLE001
        flash(_proc_error(exc), "error")
    return _back_review(batch_id)


@bp.route("/papers/<int:paper_id>/new-batch", methods=("POST",))
@login_required
def do_new_batch(paper_id):
    """负责人按当前材料库创建下一轮批次（重新冻结、全员重新确认）。"""
    if not _is_owner(paper_id):
        flash("仅论文负责人可以创建新批次。", "error")
        return redirect(url_for("main.paper_detail", paper_id=paper_id))

    open_batch = current_batch(paper_id)
    if open_batch is not None:
        flash("当前仍有未结束的批次，不能创建新批次。", "error")
        return redirect(url_for("main.paper_detail", paper_id=paper_id))

    paper = get_paper(paper_id)
    authors = query(
        "SELECT * FROM paper_author WHERE paper_id = %s ORDER BY author_order",
        (paper_id,),
    )
    if not authors:
        flash("作者名单为空，不能创建批次。", "error")
        return redirect(url_for("main.paper_detail", paper_id=paper_id))

    next_round = (latest_batch(paper_id) or {}).get("round_no", 0) + 1
    batch_id = execute(
        """
        INSERT INTO batch (paper_id, round_no, status, initiator_person_id, initiated_at,
                           snap_title, snap_abstract, snap_public_level, snap_author_count)
        VALUES (%s, %s, 'PENDING_AUTHORS', %s, NOW(), %s, %s, %s, %s)
        """,
        (paper_id, next_round, g.user["person_id"], paper["title"],
         paper["abstract"], paper["public_level"], len(authors)),
    )
    for a in authors:
        execute(
            """INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding,
                                         author_type, affiliation)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (batch_id, a["person_id"], a["author_order"], a["is_corresponding"],
             "INTERNAL", a["affiliation"]),
        )
    latest_versions = query(
        """
        SELECT mv.version_id, m.material_type
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        JOIN (SELECT material_id, MAX(version_no) AS vn FROM material_version GROUP BY material_id) x
             ON x.material_id = mv.material_id AND x.vn = mv.version_no
        WHERE m.paper_id = %s
        """,
        (paper_id,),
    )
    for v in latest_versions:
        execute(
            """INSERT INTO batch_material (batch_id, version_id, material_type_snap)
               VALUES (%s, %s, %s)""",
            (batch_id, v["version_id"], v["material_type"]),
        )
    flash("已创建第 %d 轮批次，按当前材料库重新冻结，等待全部作者确认。" % next_round, "success")
    return redirect(url_for("main.confirm_page", batch_id=batch_id))


@bp.route("/trace")
@login_required
def trace():
    papers = query(
        """
        SELECT p.paper_id, p.title
        FROM paper p WHERE p.institute_id = %s ORDER BY p.paper_id
        """,
        (g.user["institute_id"],),
    )
    paper_id = request.args.get("paper_id", type=int)
    if paper_id is None and papers:
        paper_id = papers[0]["paper_id"]
    paper = get_paper(paper_id) if paper_id else None
    if paper is not None and not _paper_readable(paper):
        return render_template("error.html", message="该论文属于其他研究所且未公开，无权追溯。"), 403
    data = experiment_of(paper_id) if paper_id else None
    return render_template(
        "trace.html",
        papers=papers,
        paper=paper,
        experiment=data,
        graph=trace_graph(data),
    )
