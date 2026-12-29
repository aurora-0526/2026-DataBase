# -*- coding: utf-8 -*-
"""论文、作者、材料版本与批次冻结。"""

import hashlib
import os
from uuid import uuid4

import pymysql
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for
from werkzeug.datastructures import MultiDict

from .access import (
    can_edit_material as _can_edit_material,
    can_view_paper,
    can_view_version,
    filter_citation_options,
    filter_experiments,
    filter_material_rows,
    is_admin as _is_admin,
    is_owner as _is_owner,
    same_institute as _same_institute,
)
from .db import BusinessError, execute, query, tx
from .security import has_role, login_required
from .services import (
    STATUS_META,
    counts,
    current_batch,
    download_stats,
    experiments_of,
    get_paper,
    list_batches,
    list_papers,
    materials,
    paper_filter_options,
)
from .versions import choices, frozen_manuscripts, frozen_results_for_batches, save_selection

bp = Blueprint("papers", __name__)

MATERIAL_TYPES = (
    "PAPER_DRAFT", "PAPER_SUBMISSION", "PAPER_REVISION", "PAPER_ACCEPTED", "PAPER_FINAL",
    "CODE", "RAW_DATA", "DATA_DICT", "CONFIG", "LOG", "RESULT", "FIGURE", "NOTE",
)
ALLOWED_EXT = {
    ".pdf", ".doc", ".docx", ".zip", ".tar", ".gz", ".csv", ".yaml", ".yml",
    ".log", ".txt", ".json", ".md", ".png", ".jpg", ".jpeg",
    # 代码与配置类材料
    ".py", ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp",
    ".java", ".js", ".ts", ".sh", ".sql", ".ipynb", ".r", ".m", ".go", ".rs",
}


def _store_version(paper_id, material_id, kind, name, file_storage, note):
    original = os.path.basename((file_storage.filename or "").replace("\\", "/")) if file_storage else ""
    ext = os.path.splitext(original)[1].lower()
    if not original or len(original) > 255:
        raise ValueError("请选择文件，文件名最长 255 字。")
    if ext not in ALLOWED_EXT:
        raise ValueError("不支持的文件类型：%s。" % (ext or "无扩展名"))
    if not 2 <= len(note) <= 500:
        raise ValueError("请填写 2 至 500 字的版本说明。")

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


def _back_paper(paper_id, tab="materials", upload_mode=None):
    """回到论文的指定页签；上传出错时带上 upload_mode，页面据此重新展开上传区并停在用户所选的方式。"""
    extra = {"upload": upload_mode} if upload_mode else {}
    return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab=tab, **extra))


@bp.route("/papers")
@login_required
def papers():
    owner_id = request.args.get("owner_id", type=int)
    author_id = request.args.get("author_id", type=int)
    batch_status = (request.args.get("status") or "").strip() or None
    keyword = (request.args.get("q") or "").strip() or None
    rows = list_papers(owner_id, author_id, batch_status, keyword)
    rows = [row for row in rows if can_view_paper(row)]
    return render_template(
        "papers.html",
        papers=rows,
        people=paper_filter_options(),
        filters={"owner_id": owner_id, "author_id": author_id, "status": batch_status, "q": keyword or ""},
        status_options=STATUS_META,
    )


@bp.route("/papers/<int:paper_id>")
@login_required
def paper_detail(paper_id):
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not can_view_paper(paper):
        return render_template("error.html", message="当前账号无权查看该论文。"), 403
    tab = request.args.get("tab", "overview")
    batch = current_batch(paper_id)
    total, confirmed = counts(batch["batch_id"]) if batch else (0, 0)
    citation_options = None
    citation_editable = []
    if tab == "citations":
        try:
            citation_options = choices(paper_id, request.args.get("paper_version_id", type=int))
        except BusinessError:
            flash("稿件不属于该论文，已切换为本论文当前稿件。", "error")
            citation_options = choices(paper_id)
        citation_options = filter_citation_options(citation_options)
        # 图表引用随稿件版本冻结：被批次冻结过的稿件只读，还没有被冻结的稿件才能登记引用
        locked_ids = frozen_manuscripts(paper_id)
        if citation_options:
            citation_editable = [v for v in citation_options["papers"] if v["version_id"] not in locked_ids]
            editable_ids = {v["version_id"] for v in citation_editable}
            if (g.user["person_id"] == paper["owner_person_id"] and citation_editable
                    and citation_options["manuscript"] not in editable_ids):
                # 负责人在网址里指定了已被冻结的稿件：切到最新的一版可编辑稿件
                target = max(citation_editable, key=lambda v: v["version_id"])
                citation_options = filter_citation_options(choices(paper_id, target["version_id"]))

    current_authors = query(
        """SELECT pa.author_order, pa.person_id, p.name, p.employee_no,
                  p.person_type AS author_type, pa.is_corresponding, pa.affiliation
           FROM paper_author pa JOIN person p ON p.person_id = pa.person_id
           WHERE pa.paper_id = %s ORDER BY pa.author_order""",
        (paper_id,),
    )
    all_material_rows = materials(paper_id)
    material_rows = filter_material_rows(all_material_rows)
    experiments = filter_experiments(experiments_of(paper_id))
    paper_batches = []
    if tab in ("batches", "citations"):
        paper_batches = list_batches(
            g.user["person_id"], g.user["institute_id"], _is_admin(), paper_id
        )
    if tab == "citations":
        # 与批次详情使用相同的访问范围，不能根据可编辑稿件推断历史批次。
        by_id = {b["batch_id"]: b for b in paper_batches}
        for b in paper_batches:
            b["citations"] = []
        for row in frozen_results_for_batches(list(by_id)):
            if can_view_version(row["paper_version_id"]) and can_view_version(row["result_version_id"]):
                by_id[row["batch_id"]]["citations"].append(row)
    frozen_material_ids = set()
    author_pending = False
    citation_pending = None
    if batch:
        frozen_material_ids = {
            row["version_id"] for row in query(
                "SELECT version_id FROM batch_material WHERE batch_id=%s", (batch["batch_id"],)
            )
        }
        frozen_author_sig = [
            (row["person_id"], row["author_order"], bool(row["is_corresponding"]), row["affiliation"] or "")
            for row in query(
                """SELECT person_id, author_order, is_corresponding, affiliation
                   FROM batch_author WHERE batch_id=%s ORDER BY author_order""",
                (batch["batch_id"],),
            )
        ]
        current_author_sig = [
            (a["person_id"], a["author_order"], bool(a["is_corresponding"]), a["affiliation"] or "")
            for a in current_authors
        ]
        author_pending = frozen_author_sig != current_author_sig
    if tab == "citations" and batch and citation_options and citation_options.get("manuscript"):
        manuscript_id = citation_options["manuscript"]
        current_refs = [
            (row["result_id"], row["figure_no"] or "", row["conclusion"] or "")
            for row in query(
                """SELECT result_id, figure_no, conclusion FROM paper_version_result
                   WHERE paper_version_id=%s ORDER BY result_id""",
                (manuscript_id,),
            )
        ]
        frozen_refs = [
            (row["result_id"], row["figure_no"] or "", row["conclusion"] or "")
            for row in query(
                """SELECT result_id, figure_no, conclusion FROM batch_result
                   WHERE batch_id=%s AND paper_version_id=%s ORDER BY result_id""",
                (batch["batch_id"], manuscript_id),
            )
        ]
        if not frozen_refs:
            citation_pending = "not_in_batch"
        elif current_refs != frozen_refs:
            citation_pending = "changed"
    material_type_set = {row["material_type"] for row in material_rows if row["version_id"]}
    citation_rows = query(
        """SELECT pvr.paper_version_id, er.result_version_id
           FROM paper_version_result pvr
           JOIN experiment_result er USING(result_id)
           JOIN material_version pv ON pv.version_id = pvr.paper_version_id
           JOIN material m ON m.material_id = pv.material_id
           WHERE m.paper_id = %s""",
        (paper_id,),
    )
    citation_count = sum(
        1 for row in citation_rows
        if can_view_version(row["paper_version_id"]) and can_view_version(row["result_version_id"])
    )
    admin_here = _is_admin() and _same_institute(paper)
    owner_candidates = query(
        """SELECT DISTINCT p.person_id, p.name, p.title_grade, p.person_type
           FROM person p
           JOIN account a USING(person_id)
           JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
           JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'AUTHOR_OWNER'
           WHERE p.institute_id = %s AND p.status = 'ACTIVE'
             AND p.person_type = 'INTERNAL' AND a.status = 'ENABLED'
           ORDER BY p.person_id""",
        (paper["institute_id"],),
    ) if admin_here else []
    setup = {
        "author_count": len(current_authors),
        "material_version_count": sum(1 for row in material_rows if row["version_id"]),
        "has_paper": any(t.startswith("PAPER_") for t in material_type_set),
        "has_code": "CODE" in material_type_set,
        "has_data": "RAW_DATA" in material_type_set,
        "has_config": "CONFIG" in material_type_set,
        "has_log": "LOG" in material_type_set,
        "has_result": "RESULT" in material_type_set,
        "experiment_count": len(experiments),
        "citation_count": citation_count,
        "has_open_batch": batch is not None,
    }
    return render_template(
        "paper.html",
        paper=paper,
        tab=tab,
        batch=batch,
        author_total=total,
        confirmed_cnt=confirmed,
        current_authors=current_authors,
        citation_options=citation_options,
        citation_editable=citation_editable,
        material_rows=material_rows,
        material_list=query(
            "SELECT material_id, material_type, name FROM material WHERE paper_id = %s ORDER BY material_id",
            (paper_id,),
        ),
        material_stats={row["version_id"]: row for row in download_stats(paper_id)},
        material_types=MATERIAL_TYPES,
        maintainers=query("""SELECT DISTINCT p.person_id, p.name, p.person_type,
                   pm.person_id AS assigned
            FROM person p JOIN account a USING(person_id)
            LEFT JOIN paper_maintainer pm ON pm.person_id=p.person_id AND pm.paper_id=%s
            WHERE p.institute_id=%s AND p.status='ACTIVE' AND a.status='ENABLED'
              AND p.person_id <> %s
            ORDER BY p.person_id""",
            (paper_id, paper["institute_id"], paper["owner_person_id"]))
            if paper["owner_person_id"] == g.user["person_id"] else [],
        can_edit=_can_edit_material(paper),
        can_change_authors=_is_owner(paper_id),
        experiments=experiments,
        current_batch_id=batch["batch_id"] if batch else None,
        paper_batches=paper_batches,
        setup=setup,
        is_admin_here=admin_here,
        owner_candidates=owner_candidates,
        frozen_material_ids=frozen_material_ids,
        author_pending=author_pending,
        citation_pending=citation_pending,
    )


@bp.route("/papers/<int:paper_id>/owner", methods=("POST",))
@login_required
def reassign_owner(paper_id):
    """本所管理员在负责人离所、无法登录或需要交接时变更负责人。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not (_is_admin() and _same_institute(paper)):
        return render_template("error.html", message="仅论文所属研究所管理员可以变更负责人。"), 403
    new_owner_id = request.form.get("owner_person_id", type=int)
    if not new_owner_id:
        flash("请选择新的论文负责人。", "error")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id))
    try:
        with tx() as db, db.cursor() as cur:
            cur.execute(
                "SELECT owner_person_id FROM paper WHERE paper_id = %s FOR UPDATE",
                (paper_id,),
            )
            row = cur.fetchone()
            if not row:
                raise BusinessError("论文不存在。")
            cur.execute(
                """SELECT p.person_id, p.name
                   FROM person p
                   JOIN account a USING(person_id)
                   JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
                   JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'AUTHOR_OWNER'
                   WHERE p.person_id = %s AND p.institute_id = %s
                     AND p.status = 'ACTIVE' AND p.person_type = 'INTERNAL'
                     AND a.status = 'ENABLED'
                   FOR SHARE""",
                (new_owner_id, paper["institute_id"]),
            )
            new_owner = cur.fetchone()
            if not new_owner:
                raise BusinessError("新负责人必须是本所在职内部人员，且具有启用的论文负责人角色。")
            if row["owner_person_id"] == new_owner_id:
                flash("负责人未变化。", "info")
                return redirect(url_for("papers.paper_detail", paper_id=paper_id))
            cur.execute(
                "UPDATE paper SET owner_person_id = %s WHERE paper_id = %s",
                (new_owner_id, paper_id),
            )
            cur.execute(
                """INSERT INTO operation_log
                       (operator_person_id, object_type, object_id, action, detail)
                   VALUES (%s, 'PAPER', %s, 'TRANSFER_OWNER', %s)""",
                (g.user["person_id"], paper_id,
                 "将论文负责人变更为 %s（person_id=%s）" % (new_owner["name"], new_owner_id)),
            )
    except BusinessError as exc:
        flash(str(exc), "error")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id))
    except pymysql.MySQLError:
        flash("保存失败，请稍后重试。", "error")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id))
    flash("论文负责人已变更。若有未结束批次，将由新负责人继续处理。", "success")
    return redirect(url_for("papers.paper_detail", paper_id=paper_id))


@bp.route("/papers/new", methods=("GET", "POST"))
@login_required
def new_paper():
    """创建论文项目：当前登录账号自动作为负责人，作者名单在创建后维护。"""
    if not has_role("AUTHOR_OWNER"):
        return render_template("error.html", message="仅具有论文负责人角色的本所在职内部人员可以创建论文项目。"), 403
    if g.user["person_type"] != "INTERNAL" or g.user["person_status"] != "ACTIVE":
        return render_template("error.html", message="仅本所在职内部人员可以创建论文项目。"), 403
    if request.method == "GET":
        return render_template("paper_new.html", form={})

    form = {
        "title": (request.form.get("title") or "").strip(),
        "abstract": (request.form.get("abstract") or "").strip(),
        "keywords": (request.form.get("keywords") or "").strip(),
        "research_field": (request.form.get("research_field") or "").strip(),
        "venue": (request.form.get("venue") or "").strip(),
        "submission_status": request.form.get("submission_status") or "DRAFT",
        "doi": (request.form.get("doi") or "").strip(),
        "public_level": request.form.get("public_level") or "INSTITUTE",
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
    if errors:
        for message in errors:
            flash(message, "error")
        return render_template("paper_new.html", form=form)

    try:
        paper_id = execute(
            """INSERT INTO paper (institute_id, owner_person_id, title, abstract, keywords,
                                  research_field, venue, submission_status, doi, public_level)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (g.user["institute_id"], g.user["person_id"], form["title"],
             form["abstract"] or None, form["keywords"] or None,
             form["research_field"] or None, form["venue"] or None,
             form["submission_status"], form["doi"] or None,
             form["public_level"]),
        )
    except pymysql.MySQLError:
        flash("保存失败，请检查输入长度或负责人状态后重试。", "error")
        return render_template("paper_new.html", form=form)
    created = get_paper(paper_id)
    if created and can_view_paper(created):
        flash("论文已创建，请继续维护作者名单并上传材料。", "success")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab="authors"))
    flash("论文已创建；你当前不在该论文可见范围内，已返回论文列表。", "success")
    return redirect(url_for("papers.papers"))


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
        """SELECT p.person_id, p.name, p.title_grade, p.person_type, p.status,
                  EXISTS(
                    SELECT 1
                    FROM account a
                    JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
                    JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'AUTHOR_OWNER'
                    WHERE a.person_id = p.person_id AND a.status = 'ENABLED'
                  ) AS owner_role
           FROM person p
           WHERE p.institute_id = %s AND p.person_type = 'INTERNAL'
             AND (p.person_id = %s OR (p.status = 'ACTIVE' AND EXISTS(
                    SELECT 1
                    FROM account a
                    JOIN account_role ar ON ar.account_id = a.account_id AND ar.revoked_at IS NULL
                    JOIN role r ON r.role_id = ar.role_id AND r.role_code = 'AUTHOR_OWNER'
                    WHERE a.person_id = p.person_id AND a.status = 'ENABLED')))
           ORDER BY p.status = 'ACTIVE' DESC, p.person_id""",
        (paper["institute_id"], paper["owner_person_id"]),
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
    qualified_ids = {
        p["person_id"] for p in persons
        if p["status"] == "ACTIVE" and p["owner_role"]
    }
    if not form["owner_person_id"]:
        errors.append("请选择论文负责人。")
    elif (form["owner_person_id"] != paper["owner_person_id"]
          and form["owner_person_id"] not in qualified_ids):
        errors.append("新负责人必须是本所在职内部人员，且具有启用的论文负责人角色。")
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
    updated = get_paper(paper_id)
    flash("论文信息已更新。", "success")
    if updated and can_view_paper(updated):
        return redirect(url_for("papers.paper_detail", paper_id=paper_id))
    flash("你已不再负责该论文且当前无权查看，已返回论文列表。", "info")
    return redirect(url_for("papers.papers"))


@bp.route("/papers/<int:paper_id>/citations", methods=("POST",))
@login_required
def save_citations(paper_id):
    """只保存当前稿件引用，不创建批次。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if paper["owner_person_id"] != g.user["person_id"]:
        flash("仅论文负责人可以维护稿件引用。", "error")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab="citations"))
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
    return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab="citations", **extra))


@bp.route("/papers/<int:paper_id>/authors", methods=("GET", "POST"))
@login_required
def paper_authors_page(paper_id):
    """维护作者名单：顺序、通讯作者与单位；批次快照不受影响。"""
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not can_view_paper(paper):
        return render_template("error.html", message="当前账号无权查看该论文。"), 403

    editable = _is_owner(paper_id)
    if request.method == "POST":
        if not editable:
            flash("你没有维护该论文作者名单的权限。", "error")
            return redirect(url_for("papers.paper_authors_page", paper_id=paper_id))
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
            return redirect(url_for("papers.paper_authors_page", paper_id=paper_id))

        if len({r[0] for r in rows}) != len(rows):
            flash("同一作者不能重复。", "error")
            return redirect(url_for("papers.paper_authors_page", paper_id=paper_id))
        if used_orders != set(range(1, len(rows) + 1)):
            flash("作者顺序必须从 1 开始连续，不能跳号。", "error")
            return redirect(url_for("papers.paper_authors_page", paper_id=paper_id))
        with tx() as db, db.cursor() as cur:
            cur.execute("SELECT paper_id FROM paper WHERE paper_id=%s FOR UPDATE", (paper_id,))
            cur.execute("SELECT person_id FROM person WHERE institute_id=%s AND status='ACTIVE' FOR SHARE",
                        (paper["institute_id"],))
            active_ids = {r["person_id"] for r in cur.fetchall()}
            cur.execute("SELECT person_id FROM paper_author WHERE paper_id=%s FOR SHARE", (paper_id,))
            existing_ids = {r["person_id"] for r in cur.fetchall()}
            if not {r[0] for r in rows} <= (active_ids | existing_ids):
                flash("请核对作者所属研究所和在所状态。", "error")
                return redirect(url_for("papers.paper_authors_page", paper_id=paper_id))
            cur.execute("DELETE FROM paper_author WHERE paper_id=%s", (paper_id,))
            cur.executemany("""INSERT INTO paper_author
                (paper_id,person_id,author_order,is_corresponding,affiliation)
                VALUES (%s,%s,%s,%s,%s)""", [(paper_id, *r) for r in rows])
        open_batch = current_batch(paper_id)
        if open_batch:
            flash("作者名单已更新。注意：当前批次快照不受影响，变更需在下一轮批次生效。", "warning")
        else:
            flash("作者名单已保存。", "success")
        return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab="authors"))

    persons = query(
        """SELECT p.person_id, p.name, p.employee_no, p.person_type, p.title_grade,
                  p.institute_id, p.status
           FROM person p
           WHERE p.institute_id = %s
             AND (p.status = 'ACTIVE'
                  OR p.person_id IN (SELECT pa.person_id FROM paper_author pa
                                     WHERE pa.paper_id = %s))
           ORDER BY p.person_id""",
        (paper["institute_id"], paper_id),
    )
    current = {
        row["person_id"]: row
        for row in query("SELECT * FROM paper_author WHERE paper_id = %s", (paper_id,))
    }
    institute = query(
        "SELECT name FROM institute WHERE institute_id = %s",
        (paper["institute_id"],), one=True,
    )
    default_affiliation = institute["name"] if institute else ""
    return render_template(
        "paper_authors.html", paper=paper, persons=persons, current=current,
        can_edit=editable, default_affiliation=default_affiliation,
        open_batch=current_batch(paper_id),
    )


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
    upload_mode = "version" if material_id else "new"
    note = (request.form.get("change_note") or "").strip()
    file_storage = request.files.get("file")

    kind = request.form.get("material_type")
    name = request.form.get("name", "").strip()
    if not material_id and (kind not in MATERIAL_TYPES or not name or len(name) > 150):
        flash("请选择合法材料类型并填写材料名称。", "error")
        return _back_paper(paper_id, upload_mode=upload_mode)
    try:
        number = _store_version(paper_id, material_id, kind, name, file_storage, note)
    except ValueError as exc:
        flash(str(exc), "error")
        return _back_paper(paper_id, upload_mode=upload_mode)
    except (OSError, pymysql.MySQLError):
        flash("未能保存版本，请重试。历史版本未变更。", "error")
        return _back_paper(paper_id, upload_mode=upload_mode)
    flash(("已上传新版本" if material_id else "已新建材料「%s」" % name) + " V%d。" % number, "success")
    if current_batch(paper_id):
        flash("当前有未结束批次；该版本不会修改当前批次冻结快照，将在后续汇交时按需纳入。", "info")
    return _back_paper(paper_id)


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
            return redirect(url_for("papers.batch_new"))
        paper = get_paper(paper_id)
        if paper is None:
            return render_template("error.html", message="论文不存在。"), 404
        if paper["owner_person_id"] != me or paper["institute_id"] != inst:
            return render_template("error.html", message="仅论文负责人可以发起汇交。"), 403
        open_batch = current_batch(paper_id)
        if open_batch:
            flash("当前论文已有未结束的汇交批次，请先处理该批次。", "error")
            return redirect(url_for("batches.batch_detail", batch_id=open_batch["batch_id"]))
        vid = request.form.get("paper_version_id", type=int)
        try:
            options = choices(paper_id, vid)
        except BusinessError:
            flash("请核对本轮稿件版本。", "error")
            return redirect(url_for("papers.batch_new", paper_id=paper_id))
        if not options["has_refs"]:
            flash("请先在“稿件引用”页签保存本轮引用，再发起汇交。", "error")
            extra = {"paper_version_id": options["manuscript"]} if options["manuscript"] else {}
            return redirect(url_for("papers.paper_detail", paper_id=paper_id,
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
            return redirect(url_for("papers.batch_new", paper_id=paper_id))
        flash("已冻结本轮内容，等待全部作者确认。", "success")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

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
        return redirect(url_for("batches.batch_detail", batch_id=open_batch["batch_id"]))
    try:
        options = choices(paper_id, request.args.get("paper_version_id", type=int))
    except BusinessError:
        return render_template("error.html", message="稿件不属于该论文。"), 400
    authors = query("""SELECT p.name, p.person_type, a.author_order, a.is_corresponding
                       FROM paper_author a JOIN person p USING(person_id)
                       WHERE a.paper_id = %s ORDER BY a.author_order""", (paper_id,))
    return render_template("batch_new.html", paper=paper, authors=authors,
                           manuscript_locked=options["manuscript"] in frozen_manuscripts(paper_id), **options)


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
                return redirect(url_for("batches.batch_detail", batch_id=batch_id))
            flash("已保存本稿件的结果引用及图号。", "success")
            return redirect(url_for("papers.do_new_batch", paper_id=paper_id, paper_version_id=vid))
    try:
        options = choices(paper_id, vid)
    except BusinessError:
        return render_template("error.html", message="稿件不属于该论文。"), 400
    authors = query("""SELECT p.name,p.person_type,a.author_order,a.is_corresponding
                       FROM paper_author a JOIN person p USING(person_id)
                       WHERE a.paper_id=%s ORDER BY a.author_order""", (paper_id,))
    return render_template("new_batch.html", paper=get_paper(paper_id), authors=authors,
                           active=current_batch(paper_id),
                           manuscript_locked=options["manuscript"] in frozen_manuscripts(paper_id), **options)


@bp.route("/papers/<int:paper_id>/maintainers", methods=("POST",))
@login_required
def set_maintainer(paper_id):
    if not _is_owner(paper_id):
        return render_template("error.html", message="仅负责人可指定维护成员。"), 403
    pid = request.form.get("person_id", type=int)
    if request.form.get("action") == "grant":
        execute("""INSERT IGNORE INTO paper_maintainer (paper_id,person_id)
                   SELECT %s,p.person_id FROM person p JOIN account a USING(person_id)
                   WHERE p.person_id=%s AND p.institute_id=%s AND p.status='ACTIVE'
                     AND a.status='ENABLED' AND p.person_id <> %s""",
                (paper_id, pid, g.user["institute_id"], g.user["person_id"]))
    else:
        execute("DELETE FROM paper_maintainer WHERE paper_id=%s AND person_id=%s", (paper_id,pid))
    return _back_paper(paper_id, "authors")
