# -*- coding: utf-8 -*-
"""主流程：待办、论文详情、作者确认、管理员审核、实验追溯、材料上传。"""

import hashlib
import os
from uuid import uuid4

import pymysql
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.datastructures import MultiDict

from .db import BusinessError, call_proc, execute, query, tx
from .access import (
    can_view_paper,
    filter_citation_options,
    filter_experiments,
    filter_material_rows,
)
from .security import has_role, login_required, is_maintainer
from .versions import choices, frozen_results, save_selection
from .services import (
    EDITABLE_STATUSES,
    batch_snapshot,
    board_rows,
    confirmations,
    counts,
    current_batch,
    download_stats,
    experiments_of,
    get_batch,
    get_paper,
    is_batch_author,
    list_batches,
    list_papers,
    materials,
    my_confirmation,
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
    """统一访问策略的论文级入口。"""
    return can_view_paper(paper)


def _can_edit_material(paper):
    """材料维护权限：本所 + 负责人 / 管理员 / 授权维护成员。"""
    if not _same_institute(paper):
        return False
    return (
        paper["owner_person_id"] == g.user["person_id"]
        or _is_admin()
        or is_maintainer(paper["paper_id"])
    )


def _batch_readable(batch):
    """批次属于本所论文才可查看/处理（服务端校验，不能只靠页面隐藏）。"""
    paper = get_paper(batch["paper_id"]) if batch else None
    return _same_institute(paper) and bool(paper)


def _store_version(paper_id, material_id, kind, name, file_storage, note):
    original = os.path.basename((file_storage.filename or "").replace("\\", "/")) if file_storage else ""
    ext = os.path.splitext(original)[1].lower()
    if not original or len(original) > 255:
        raise ValueError("请选择文件，文件名最长 255 字。")
    if ext not in ALLOWED_EXT:
        raise ValueError("不支持的文件类型：%s。" % (ext or "无扩展名"))
    if not 2 <= len(note) <= 500:
        raise ValueError("请填写 2 至 500 字的修改说明。")

    folder = current_app.config["UPLOAD_DIR"]
    os.makedirs(folder, exist_ok=True)
    key = uuid4().hex + ext
    target = os.path.join(folder, key)
    digest = hashlib.sha256()
    # 排他创建失败时不能删除原文件。仅清理本请求创建且未登记成功的文件。
    out = open(target, "xb")
    try:
        with out:
            for chunk in iter(lambda: file_storage.stream.read(65536), b""):
                digest.update(chunk)
                out.write(chunk)
            size = out.tell()
        with tx() as db, db.cursor() as cur:
            if material_id:
                cur.execute("SELECT material_id FROM material WHERE material_id=%s AND paper_id=%s FOR UPDATE",
                            (material_id, paper_id))
                if not cur.fetchone():
                    raise ValueError("材料不存在或不属于该论文。")
            else:
                cur.execute("""INSERT INTO material (paper_id,material_type,name,description,created_by)
                               VALUES (%s,%s,%s,%s,%s)""",
                            (paper_id, kind, name, note, g.user["person_id"]))
                material_id = cur.lastrowid
            # 锁定逻辑材料后读取当前已提交的最后一个版本，避免读到请求开始时的旧快照。
            cur.execute("""SELECT version_no FROM material_version WHERE material_id=%s
                           ORDER BY version_no DESC LIMIT 1 FOR UPDATE""", (material_id,))
            version_no = (cur.fetchone() or {}).get("version_no", 0) + 1
            cur.execute("""INSERT INTO material_version
                           (material_id,version_no,file_name,file_format,file_size,storage_key,sha256,uploader_id,change_note)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (material_id, version_no, original, ext[1:], size, key,
                         digest.hexdigest(), g.user["person_id"], note))
        return version_no
    except Exception:
        os.unlink(target)
        raise


def _back_paper(paper_id, tab="materials"):
    return redirect(url_for("main.paper_detail", paper_id=paper_id, tab=tab))


def _back_confirm(batch_id):
    return redirect(url_for("main.batch_detail", batch_id=batch_id))


def _back_review(batch_id):
    return redirect(url_for("main.batch_detail", batch_id=batch_id))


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
    rows = [row for row in rows if can_view_paper(row)]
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
        return render_template("error.html", message="当前账号无权查看该论文。"), 403
    tab = request.args.get("tab", "overview")
    batch = current_batch(paper_id)
    total, confirmed = counts(batch["batch_id"]) if batch else (0, 0)
    citation_options = None
    if tab == "citations":
        try:
            citation_options = choices(paper_id, request.args.get("paper_version_id", type=int))
        except BusinessError:
            flash("稿件不属于该论文，已切换为本论文当前稿件。", "error")
            citation_options = choices(paper_id)
        citation_options = filter_citation_options(citation_options)
    return render_template(
        "paper.html",
        paper=paper,
        tab=tab,
        batch=batch,
        author_total=total,
        confirmed_cnt=confirmed,
        current_authors=query(
            """SELECT pa.author_order, pa.person_id, p.name, p.employee_no,
                      p.person_type AS author_type, pa.is_corresponding, pa.affiliation
               FROM paper_author pa JOIN person p ON p.person_id = pa.person_id
               WHERE pa.paper_id = %s ORDER BY pa.author_order""",
            (paper_id,),
        ),
        citation_options=citation_options,
        material_rows=filter_material_rows(materials(paper_id)),
        material_list=query(
            "SELECT material_id, material_type, name FROM material WHERE paper_id = %s ORDER BY material_id",
            (paper_id,),
        ),
        material_stats={row["version_id"]: row for row in download_stats(paper_id)},
        material_types=MATERIAL_TYPES,
        maintainers=query("""SELECT DISTINCT p.person_id,p.name,pm.person_id AS assigned
            FROM person p JOIN account a USING(person_id)
            JOIN account_role ar ON ar.account_id=a.account_id AND ar.revoked_at IS NULL
            JOIN role r ON r.role_id=ar.role_id AND r.role_code='MAINTAINER'
            LEFT JOIN paper_maintainer pm ON pm.person_id=p.person_id AND pm.paper_id=%s
            WHERE p.institute_id=%s AND p.status='ACTIVE' AND a.status='ENABLED'""",
            (paper_id,paper["institute_id"])) if paper["owner_person_id"] == g.user["person_id"] else [],
        can_edit=_can_edit_material(paper),
        can_change_authors=_is_owner(paper_id) or (_is_admin() and _same_institute(paper)),
        experiments=filter_experiments(experiments_of(paper_id)),
        current_batch_id=batch["batch_id"] if batch else None,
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


@bp.route("/papers/<int:paper_id>/edit", methods=("GET", "POST"))
@login_required
def edit_paper(paper_id):
    """维护论文元数据、公开级别与负责人；已有批次快照与归档不受影响。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if paper["owner_person_id"] != g.user["person_id"]:
        return render_template("error.html", message="仅论文负责人可以维护论文信息。"), 403
    persons = query(
        """SELECT person_id, name, title_grade, person_type, status
           FROM person WHERE institute_id = %s
           ORDER BY status = 'ACTIVE' DESC, person_id""",
        (paper["institute_id"],),
    )
    if request.method == "GET":
        return render_template("paper_edit.html", paper=paper, persons=persons, form=paper)

    form = {
        "title": (request.form.get("title") or "").strip(),
        "abstract": (request.form.get("abstract") or "").strip(),
        "keywords": (request.form.get("keywords") or "").strip(),
        "research_field": (request.form.get("research_field") or "").strip(),
        "venue": (request.form.get("venue") or "").strip(),
        "submission_status": request.form.get("submission_status") or "DRAFT",
        "doi": (request.form.get("doi") or "").strip(),
        "public_level": request.form.get("public_level") or "INSTITUTE",
        "owner_person_id": request.form.get("owner_person_id", type=int),
    }
    errors = []
    if not form["title"]:
        errors.append("论文标题不能为空。")
    elif len(form["title"]) > 200:
        errors.append("论文标题不能超过 200 个字。")
    if len(form["abstract"]) > 20000:
        errors.append("摘要不能超过 20000 个字。")
    if len(form["keywords"]) > 200:
        errors.append("关键词不能超过 200 个字。")
    if len(form["research_field"]) > 100:
        errors.append("研究方向不能超过 100 个字。")
    if len(form["venue"]) > 150:
        errors.append("期刊/会议不能超过 150 个字。")
    if len(form["doi"]) > 100:
        errors.append("DOI 不能超过 100 个字。")
    if form["submission_status"] not in ("DRAFT", "UNDER_REVIEW", "ACCEPTED", "PUBLISHED"):
        errors.append("投稿状态不合法。")
    if form["public_level"] not in ("PUBLIC", "INSTITUTE", "PROJECT", "CUSTOM"):
        errors.append("公开级别不合法。")
    active_ids = {p["person_id"] for p in persons if p["status"] == "ACTIVE"}
    if not form["owner_person_id"] or form["owner_person_id"] not in active_ids:
        errors.append("负责人必须是本所在职人员。")
    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("paper_edit.html", paper=paper, persons=persons, form=form)

    owner_changed = form["owner_person_id"] != paper["owner_person_id"]
    try:
        with tx() as db, db.cursor() as cur:
            cur.execute("SELECT owner_person_id FROM paper WHERE paper_id = %s FOR UPDATE",
                        (paper_id,))
            row = cur.fetchone()
            if not row or row["owner_person_id"] != g.user["person_id"]:
                raise BusinessError("仅论文负责人可以维护论文信息。")
            if owner_changed:
                cur.execute(
                    """SELECT batch_id FROM batch
                       WHERE paper_id = %s AND open_key IS NOT NULL LIMIT 1""",
                    (paper_id,),
                )
                if cur.fetchone():
                    raise BusinessError("当前论文存在未结束批次，暂不能变更负责人；请先结束当前批次。")
            cur.execute(
                """UPDATE paper
                   SET title = %s, abstract = %s, keywords = %s, research_field = %s,
                       venue = %s, submission_status = %s, doi = %s,
                       public_level = %s, owner_person_id = %s
                   WHERE paper_id = %s""",
                (form["title"], form["abstract"] or None, form["keywords"] or None,
                 form["research_field"] or None, form["venue"] or None,
                 form["submission_status"], form["doi"] or None,
                 form["public_level"], form["owner_person_id"], paper_id),
            )
            cur.execute(
                """INSERT INTO operation_log
                       (operator_person_id, object_type, object_id, action, detail)
                   VALUES (%s, 'PAPER', %s, 'UPDATE', %s)""",
                (g.user["person_id"], paper_id,
                 "更新论文信息并变更负责人" if owner_changed else "更新论文信息"),
            )
    except BusinessError as exc:
        flash(str(exc), "error")
        return render_template("paper_edit.html", paper=paper, persons=persons, form=form)
    except pymysql.MySQLError:
        flash("保存失败，请检查输入长度或负责人状态后重试。", "error")
        return render_template("paper_edit.html", paper=paper, persons=persons, form=form)
    flash("论文信息已更新。", "success")
    return redirect(url_for("main.paper_detail", paper_id=paper_id))


@bp.route("/papers/<int:paper_id>/citations", methods=("POST",))
@login_required
def save_citations(paper_id):
    """只保存当前稿件引用，不创建批次。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if paper["owner_person_id"] != g.user["person_id"]:
        flash("仅论文负责人可以维护稿件引用。", "error")
        return redirect(url_for("main.paper_detail", paper_id=paper_id, tab="citations"))
    vid = request.form.get("paper_version_id", type=int)
    data = MultiDict(request.form)
    data.setlist("action", ["save"])
    try:
        save_selection(paper_id, g.user["person_id"], data)
    except (BusinessError, ValueError, pymysql.MySQLError) as exc:
        if isinstance(exc, BusinessError):
            message = str(exc)
        elif isinstance(exc, pymysql.MySQLError) and exc.args and exc.args[0] == 1644:
            message = exc.args[1]
        else:
            message = "未保存，请核对稿件与结果后重试。"
        flash(message, "error")
    else:
        flash("稿件引用已保存；本次操作不会发起汇交。", "success")
    extra = {"paper_version_id": vid} if vid else {}
    return redirect(url_for("main.paper_detail", paper_id=paper_id, tab="citations", **extra))


@bp.route("/papers/<int:paper_id>/authors", methods=("GET", "POST"))
@login_required
def paper_authors_page(paper_id):
    """维护作者名单：顺序、通讯作者与单位；批次快照不受影响。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not _paper_readable(paper):
        return render_template("error.html", message="当前账号无权查看该论文。"), 403

    editable = _is_owner(paper_id) or (_is_admin() and _same_institute(paper))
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
            if not pid.isdigit():
                errors.append("作者编号无效。")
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

        if len({r[0] for r in rows}) != len(rows):
            flash("同一作者不能重复。", "error")
            return redirect(url_for("main.paper_authors_page", paper_id=paper_id))
        with tx() as db, db.cursor() as cur:
            cur.execute("SELECT paper_id FROM paper WHERE paper_id=%s FOR UPDATE", (paper_id,))
            cur.execute("SELECT person_id FROM person WHERE institute_id=%s AND status='ACTIVE' FOR SHARE",
                        (paper["institute_id"],))
            if not {r[0] for r in rows} <= {r["person_id"] for r in cur.fetchall()}:
                flash("请核对作者所属研究所和在所状态。", "error")
                return redirect(url_for("main.paper_authors_page", paper_id=paper_id))
            cur.execute("DELETE FROM paper_author WHERE paper_id=%s", (paper_id,))
            cur.executemany("""INSERT INTO paper_author
                (paper_id,person_id,author_order,is_corresponding,affiliation)
                VALUES (%s,%s,%s,%s,%s)""", [(paper_id, *r) for r in rows])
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
        return render_template("error.html", message="当前账号无权访问该论文。"), 403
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
            tasks=query("SELECT task_id,purpose FROM experiment_task WHERE paper_id=%s", (paper_id,)),
            code_versions=_options("CODE"), data_versions=_options("RAW_DATA"),
            config_versions=_options("CONFIG"), log_versions=_options("LOG"),
            result_versions=_options("RESULT"),
        )

    purpose = (request.form.get("purpose") or "").strip()
    code_id = request.form.get("code_version_id", type=int)
    data_id = request.form.get("data_version_id", type=int)
    if not purpose and not request.form.get("task_id"):
        flash("请填写实验目的或选择已有任务。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))
    if not code_id or not data_id:
        flash("必须选择本次运行实际使用的代码版本与数据版本。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))

    valid = {v["version_id"]: v["material_type"] for v in versions}
    form = request.form
    try:
        for field, kind, label in (("code", "CODE", "代码"), ("data", "RAW_DATA", "数据"),
                                   ("config", "CONFIG", "配置"), ("log", "LOG", "日志"),
                                   ("result", "RESULT", "结果")):
            value = form.get(field + "_version_id")
            if value and valid.get(int(value)) != kind:
                raise BusinessError(label + "版本必须选择本论文的 " + kind + " 材料。")
        with tx() as db, db.cursor() as cur:
            if form.get("task_id"):
                task_id = int(form["task_id"])
                cur.execute("SELECT task_id FROM experiment_task WHERE task_id=%s AND paper_id=%s FOR UPDATE",
                            (task_id, paper_id))
                if not cur.fetchone():
                    raise BusinessError("实验任务不属于该论文。")
                cur.execute("""SELECT run_no FROM experiment_run WHERE task_id=%s
                               ORDER BY run_no DESC LIMIT 1 FOR UPDATE""", (task_id,))
                run_no = (cur.fetchone() or {}).get("run_no", 0) + 1
            else:
                cur.execute("""INSERT INTO experiment_task (paper_id,purpose,plan,metric,created_by)
                               VALUES (%s,%s,%s,%s,%s)""",
                            (paper_id, purpose, form.get("plan"), form.get("metric"), g.user["person_id"]))
                task_id, run_no = cur.lastrowid, 1
            cur.execute("""INSERT INTO experiment_run (task_id,run_no,code_version_id,data_version_id,
                           config_version_id,params_text,hw_env,sw_env,started_at,ended_at,run_status,
                           log_version_id,operator_person_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (task_id, run_no, code_id, data_id, form.get("config_version_id") or None,
                         form.get("params_text"), form.get("hw_env"), form.get("sw_env"),
                         form.get("started_at") or None, form.get("ended_at") or None,
                         form.get("run_status") or "SUCCESS", form.get("log_version_id") or None,
                         g.user["person_id"]))
            if form.get("result_version_id"):
                cur.execute("""INSERT INTO experiment_result
                               (run_id,result_version_id,metric_value,figure_no,conclusion)
                               VALUES (%s,%s,%s,%s,%s)""",
                            (cur.lastrowid, form["result_version_id"], form.get("metric_value"),
                             form.get("figure_no"), form.get("conclusion")))
    except (BusinessError, ValueError, pymysql.MySQLError) as exc:
        flash(str(exc) if isinstance(exc, BusinessError) else "登记失败，请核对版本、状态和起止时间。", "error")
        return redirect(url_for("main.new_experiment", paper_id=paper_id))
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
        return render_template("error.html", message="你没有维护该论文材料的权限。"), 403

    material_id = request.form.get("material_id", type=int)
    note = (request.form.get("change_note") or "").strip()
    file_storage = request.files.get("file")

    kind = request.form.get("material_type")
    name = request.form.get("name", "").strip()
    if not material_id and (kind not in MATERIAL_TYPES or not name or len(name) > 150):
        flash("请选择合法材料类型并填写材料名称。", "error")
        return _back_paper(paper_id)
    try:
        number = _store_version(paper_id, material_id, kind, name, file_storage, note)
    except ValueError as exc:
        flash(str(exc), "error")
    except (OSError, pymysql.MySQLError):
        flash("未能保存版本，请重试。历史版本未变更。", "error")
    else:
        flash(("已上传新版本" if material_id else "已新建材料「%s」" % name) + " V%d。" % number, "success")
    return _back_paper(paper_id)


@bp.route("/batches")
@login_required
def batch_list():
    """汇交批次一级入口：按角色显示可处理的批次。"""
    me = g.user["person_id"]
    paper_id = request.args.get("paper_id", type=int)
    admin_here = _is_admin()
    rows = list_batches(me, g.user["institute_id"], admin_here, paper_id)
    for row in rows:
        row["is_owner"] = row["owner_person_id"] == me
        row["is_author"] = bool(row["is_author"])
        row["paper_viewable"] = can_view_paper(row)
        row["action_label"] = "查看详情"
        if row["ended_at"] is None:
            if admin_here and row["status"] in ("PENDING_REVIEW", "IN_REVIEW"):
                row["action_label"] = "去审核"
            elif row["is_author"] and row["status"] in EDITABLE_STATUSES:
                row["action_label"] = "去确认"
            elif row["is_owner"] and row["status"] == "READY_TO_SUBMIT":
                row["action_label"] = "去提交"
    can_initiate = query(
        "SELECT 1 FROM paper WHERE owner_person_id = %s AND institute_id = %s LIMIT 1",
        (me, g.user["institute_id"]), one=True,
    ) is not None
    return render_template("batches.html", batches=rows, paper_id=paper_id,
                           is_admin=admin_here, can_initiate=can_initiate)


@bp.route("/batches/new", methods=("GET", "POST"))
@login_required
def batch_new():
    """发起新一轮汇交：先选论文，再核对已保存的稿件引用并冻结。"""
    me = g.user["person_id"]
    inst = g.user["institute_id"]
    papers = query(
        """SELECT p.paper_id, p.title,
                  (SELECT b.batch_id FROM batch b
                    WHERE b.paper_id = p.paper_id AND b.open_key IS NOT NULL LIMIT 1) AS open_batch_id
           FROM paper p
           WHERE p.owner_person_id = %s AND p.institute_id = %s
           ORDER BY p.paper_id""",
        (me, inst),
    )
    if request.method == "POST":
        paper_id = request.form.get("paper_id", type=int)
        if not paper_id:
            flash("请选择要发起汇交的论文。", "error")
            return redirect(url_for("main.batch_new"))
        paper = get_paper(paper_id)
        if paper is None:
            return render_template("error.html", message="论文不存在。"), 404
        if paper["owner_person_id"] != me or paper["institute_id"] != inst:
            return render_template("error.html", message="仅论文负责人可以发起汇交。"), 403
        open_batch = current_batch(paper_id)
        if open_batch:
            flash("当前论文已有未结束的汇交批次，请先处理该批次。", "error")
            return redirect(url_for("main.batch_detail", batch_id=open_batch["batch_id"]))
        vid = request.form.get("paper_version_id", type=int)
        try:
            options = choices(paper_id, vid)
        except BusinessError:
            flash("请核对本轮稿件版本。", "error")
            return redirect(url_for("main.batch_new", paper_id=paper_id))
        if not options["has_refs"]:
            flash("请先在“稿件引用”页签保存本轮引用，再发起汇交。", "error")
            extra = {"paper_version_id": options["manuscript"]} if options["manuscript"] else {}
            return redirect(url_for("main.paper_detail", paper_id=paper_id,
                                    tab="citations", **extra))
        try:
            batch_id = save_selection(paper_id, me, request.form)
        except (BusinessError, ValueError, pymysql.MySQLError) as exc:
            if isinstance(exc, BusinessError):
                message = str(exc)
            elif isinstance(exc, pymysql.MySQLError) and exc.args and exc.args[0] == 1644:
                message = exc.args[1]
            else:
                message = "未保存，请核对稿件、实验和当前批次。"
            flash(message, "error")
            return redirect(url_for("main.batch_new", paper_id=paper_id))
        flash("已冻结本轮内容，等待全部作者确认。", "success")
        return redirect(url_for("main.batch_detail", batch_id=batch_id))

    paper_id = request.args.get("paper_id", type=int)
    if not paper_id:
        return render_template("batch_new_select.html", papers=papers)
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if paper["owner_person_id"] != me or paper["institute_id"] != inst:
        return render_template("error.html", message="仅论文负责人可以发起汇交。"), 403
    open_batch = current_batch(paper_id)
    if open_batch:
        flash("当前论文已有未结束的汇交批次，请先处理该批次。", "error")
        return redirect(url_for("main.batch_detail", batch_id=open_batch["batch_id"]))
    try:
        options = choices(paper_id, request.args.get("paper_version_id", type=int))
    except BusinessError:
        return render_template("error.html", message="稿件不属于该论文。"), 400
    authors = query("""SELECT p.name, p.person_type, a.author_order, a.is_corresponding
                       FROM paper_author a JOIN person p USING(person_id)
                       WHERE a.paper_id = %s ORDER BY a.author_order""", (paper_id,))
    return render_template("batch_new.html", paper=paper, authors=authors, **options)


@bp.route("/batches/<int:batch_id>")
@login_required
def batch_detail(batch_id):
    """批次详情：展示冻结内容，并按角色提供确认、提交、受理、审核操作。"""
    batch = get_batch(batch_id)
    if batch is None:
        return render_template("error.html", message="批次不存在。"), 404
    paper = get_paper(batch["paper_id"])
    me = g.user["person_id"]
    is_author = is_batch_author(batch_id, me)
    is_owner = bool(paper) and paper["owner_person_id"] == me
    admin_here = _is_admin() and bool(paper) and paper["institute_id"] == g.user["institute_id"]
    if not (is_author or is_owner or admin_here):
        if _is_admin():
            return render_template("error.html", message="该批次属于其他研究所的论文，无权查看。"), 403
        return render_template("error.html", message="你不是本批次作者，无权查看本批次内容。"), 403
    total, confirmed = counts(batch_id)
    rec = my_confirmation(batch_id, me) if is_author else None
    editable = (batch["ended_at"] is None) and batch["status"] in EDITABLE_STATUSES
    open_batch = current_batch(batch["paper_id"])
    review = query("SELECT * FROM review WHERE batch_id = %s", (batch_id,), one=True)
    return render_template(
        "batch_detail.html",
        batch=batch,
        paper=paper,
        authors=confirmations(batch_id),
        snapshot=batch_snapshot(batch_id),
        frozen=frozen_results(batch_id),
        review=review,
        my_rec=rec,
        is_author=is_author,
        is_owner=is_owner,
        is_admin=admin_here,
        editable=editable,
        author_total=total,
        confirmed_cnt=confirmed,
        open_batch=open_batch,
    )


@bp.route("/batches/<int:batch_id>/confirm")
@login_required
def confirm_page(batch_id):
    """兼容旧入口，统一进入批次详情。"""
    return redirect(url_for("main.batch_detail", batch_id=batch_id))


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
    with tx() as db, db.cursor() as cur:
        cur.execute("""UPDATE batch SET status='WITHDRAWN', ended_at=NOW(), ended_by=%s, end_reason=%s
                       WHERE batch_id=%s AND ended_at IS NULL
                         AND status IN ('PENDING_AUTHORS','READY_TO_SUBMIT','PENDING_REVIEW')""",
                    (g.user["person_id"], reason, batch_id))
        if not cur.rowcount:
            flash("批次状态已变化，不能整体撤回。", "error")
            return _back_confirm(batch_id)
    flash("已整体撤回，本轮结束；需要送审时请创建新批次。", "warning")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/review")
@login_required
def review_page(batch_id):
    """兼容旧入口，统一进入批次详情。"""
    return redirect(url_for("main.batch_detail", batch_id=batch_id))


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


@bp.route("/papers/<int:paper_id>/new-batch", methods=("GET", "POST"))
@login_required
def do_new_batch(paper_id):
    if not _is_owner(paper_id):
        return render_template("error.html", message="仅论文负责人可以核对本轮内容。"), 403
    source = request.form if request.method == "POST" else request.args
    vid = source.get("paper_version_id", type=int)
    if request.method == "POST":
        try:
            batch_id = save_selection(paper_id, g.user["person_id"], request.form)
        except (BusinessError, ValueError, pymysql.MySQLError) as exc:
            flash(str(exc) if isinstance(exc, BusinessError) else
                  (exc.args[1] if exc.args[0] == 1644 else "未保存，请核对稿件、实验和当前批次。"), "error")
        else:
            if batch_id:
                flash("已冻结本轮内容，等待全部作者重新确认。", "success")
                return _back_confirm(batch_id)
            flash("已保存本稿件的结果引用及图号。", "success")
            return redirect(url_for("main.do_new_batch", paper_id=paper_id, paper_version_id=vid))
    try:
        options = choices(paper_id, vid)
    except BusinessError:
        return render_template("error.html", message="稿件不属于该论文。"), 400
    authors = query("""SELECT p.name,p.person_type,a.author_order,a.is_corresponding
                       FROM paper_author a JOIN person p USING(person_id)
                       WHERE a.paper_id=%s ORDER BY a.author_order""", (paper_id,))
    return render_template("new_batch.html", paper=get_paper(paper_id), authors=authors,
                           active=current_batch(paper_id), **options)


@bp.route("/trace")
@login_required
def trace():
    all_papers = query(
        """
        SELECT p.paper_id, p.title, p.institute_id, p.owner_person_id, p.public_level
        FROM paper p ORDER BY p.paper_id
        """
    )
    papers = [row for row in all_papers if can_view_paper(row)]
    paper_id = request.args.get("paper_id", type=int)
    if paper_id is None and papers:
        paper_id = papers[0]["paper_id"]
    paper = get_paper(paper_id) if paper_id else None
    if paper is not None and not _paper_readable(paper):
        return render_template("error.html", message="当前账号无权追溯该论文。"), 403
    result_id = request.args.get("result_id", type=int)
    experiments = filter_experiments(experiments_of(paper_id)) if paper else []
    results = [r for exp in experiments for run in exp["runs"] for r in run["results"]]
    if result_id:
        for exp in experiments:
            for run in exp["runs"]:
                run["results"] = [r for r in run["results"] if r["result_id"] == result_id]
            exp["runs"] = [run for run in exp["runs"] if run["results"]]
        experiments = [exp for exp in experiments if exp["runs"]]
        if not experiments:
            return render_template("error.html", message="该论文无此结果。"), 404
    for exp in experiments:
        exp["graph"] = trace_graph(exp)
    return render_template("trace.html", papers=papers, paper=paper, experiments=experiments,
                           results=results, result_id=result_id)


@bp.route("/papers/<int:paper_id>/maintainers", methods=("POST",))
@login_required
def set_maintainer(paper_id):
    if not _is_owner(paper_id):
        return render_template("error.html", message="仅负责人可指定维护成员。"), 403
    pid = request.form.get("person_id", type=int)
    if request.form.get("action") == "grant":
        execute("""INSERT IGNORE INTO paper_maintainer (paper_id,person_id)
                   SELECT %s,p.person_id FROM person p JOIN account a USING(person_id)
                   JOIN account_role ar ON ar.account_id=a.account_id AND ar.revoked_at IS NULL
                   JOIN role r ON r.role_id=ar.role_id AND r.role_code='MAINTAINER'
                   WHERE p.person_id=%s AND p.institute_id=%s AND p.status='ACTIVE' AND a.status='ENABLED'""",
                (paper_id, pid, g.user["institute_id"]))
    else:
        execute("DELETE FROM paper_maintainer WHERE paper_id=%s AND person_id=%s", (paper_id,pid))
    return _back_paper(paper_id, "authors")
