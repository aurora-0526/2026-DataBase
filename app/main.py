# -*- coding: utf-8 -*-
"""主流程：待办、论文详情、作者确认、管理员审核、实验追溯。"""

import os

import pymysql
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .db import call_proc, execute, query
from .security import has_role, login_required
from .services import (
    EDITABLE_STATUSES,
    batch_authors,
    batch_history,
    batch_snapshot,
    confirmations,
    counts,
    current_batch,
    experiment_of,
    get_batch,
    get_paper,
    is_batch_author,
    latest_batch,
    materials,
    my_confirmation,
    STATUS_META,
)

bp = Blueprint("main", __name__)


def _is_admin():
    return has_role("ADMIN")


def _is_owner(paper_id):
    paper = get_paper(paper_id)
    return bool(paper) and paper["owner_person_id"] == g.user["person_id"]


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
    from .services import list_papers

    rows = list_papers(g.user["institute_id"])
    return render_template("papers.html", papers=rows)


@bp.route("/papers/<int:paper_id>")
@login_required
def paper_detail(paper_id):
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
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
        snapshot=batch_snapshot(batch["batch_id"]) if batch else [],
        history=batch_history(paper_id),
        material_rows=materials(paper_id),
        experiment=experiment_of(paper_id),
        current_batch_id=current_batch(paper_id)["batch_id"] if current_batch(paper_id) else None,
    )


@bp.route("/batches/<int:batch_id>/confirm")
@login_required
def confirm_page(batch_id):
    batch = get_batch(batch_id)
    if batch is None:
        return render_template("error.html", message="批次不存在。"), 404
    if not (is_batch_author(batch_id, g.user["person_id"]) or _is_admin()):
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


@bp.route("/batches/<int:batch_id>/confirm", methods=("POST",))
@login_required
def do_confirm(batch_id):
    batch = get_batch(batch_id)
    if batch is None:
        return _back_confirm(batch_id)
    if batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
        flash("批次当前状态不可确认。", "error")
        return _back_confirm(batch_id)
    if not is_batch_author(batch_id, g.user["person_id"]):
        flash("你不是本批次作者，不能确认。", "error")
        return _back_confirm(batch_id)

    rec = my_confirmation(batch_id, g.user["person_id"])
    if rec is None:
        execute(
            """INSERT INTO confirmation (batch_id, person_id, status, confirmed_at)
               VALUES (%s, %s, 'CONFIRMED', NOW())""",
            (batch_id, g.user["person_id"]),
        )
        execute(
            """INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, operated_by)
               VALUES (%s, %s, 'CONFIRM', NULL, 'CONFIRMED', %s)""",
            (batch_id, g.user["person_id"], g.user["person_id"]),
        )
    else:
        execute(
            "UPDATE confirmation SET status='CONFIRMED', confirmed_at=NOW(), comment=NULL WHERE confirmation_id=%s",
            (rec["confirmation_id"],),
        )
        execute(
            """INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, operated_by)
               VALUES (%s, %s, 'CONFIRM', %s, 'CONFIRMED', %s)""",
            (batch_id, g.user["person_id"], rec["status"], g.user["person_id"]),
        )

    _refresh_batch_status(batch_id)
    flash("已确认本批次冻结内容。", "success")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/withdraw-confirm", methods=("POST",))
@login_required
def do_withdraw_confirm(batch_id):
    batch = get_batch(batch_id)
    if batch is None or batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
        flash("批次当前状态不可撤回确认。", "error")
        return _back_confirm(batch_id)
    rec = my_confirmation(batch_id, g.user["person_id"])
    if rec is None or rec["status"] != "CONFIRMED":
        flash("当前没有可撤回的确认。", "error")
        return _back_confirm(batch_id)
    execute(
        "UPDATE confirmation SET status='WITHDRAWN', comment=NULL WHERE confirmation_id=%s",
        (rec["confirmation_id"],),
    )
    execute(
        """INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, operated_by)
           VALUES (%s, %s, 'WITHDRAW', 'CONFIRMED', 'WITHDRAWN', %s)""",
        (batch_id, g.user["person_id"], g.user["person_id"]),
    )
    _refresh_batch_status(batch_id)
    flash("已撤回确认，批次回到待共同作者确认。", "info")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/dispute", methods=("POST",))
@login_required
def do_dispute(batch_id):
    """任一作者提出异议 → 本轮结束（DISPUTED）。"""
    batch = get_batch(batch_id)
    if batch is None or batch["ended_at"] is not None or batch["status"] not in EDITABLE_STATUSES:
        flash("批次当前状态不可提出异议。", "error")
        return _back_confirm(batch_id)
    if not is_batch_author(batch_id, g.user["person_id"]):
        flash("你不是本批次作者，不能提出异议。", "error")
        return _back_confirm(batch_id)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 4:
        flash("请至少填写 4 个字的异议理由。", "error")
        return _back_confirm(batch_id)

    rec = my_confirmation(batch_id, g.user["person_id"])
    from_status = rec["status"] if rec else None
    if rec is None:
        execute(
            """INSERT INTO confirmation (batch_id, person_id, status, confirmed_at, comment)
               VALUES (%s, %s, 'DISPUTED', NULL, %s)""",
            (batch_id, g.user["person_id"], reason),
        )
    else:
        execute(
            "UPDATE confirmation SET status='DISPUTED', comment=%s, confirmed_at=NULL WHERE confirmation_id=%s",
            (reason, rec["confirmation_id"]),
        )
    execute(
        """INSERT INTO confirmation_log (batch_id, person_id, action, from_status, to_status, comment, operated_by)
           VALUES (%s, %s, 'DISPUTE', %s, 'DISPUTED', %s, %s)""",
        (batch_id, g.user["person_id"], from_status, reason, g.user["person_id"]),
    )
    execute(
        """UPDATE batch SET status='DISPUTED', ended_at=NOW(), ended_by=%s, end_reason=%s
           WHERE batch_id=%s AND ended_at IS NULL""",
        (g.user["person_id"], reason, batch_id),
    )
    flash("异议已提交，本轮汇交结束；负责人需按修改后的内容创建新批次。", "warning")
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
        SELECT p.paper_id, p.title, p.code
        FROM paper p WHERE p.institute_id = %s ORDER BY p.paper_id
        """,
        (g.user["institute_id"],),
    )
    paper_id = request.args.get("paper_id", type=int)
    if paper_id is None and papers:
        paper_id = papers[0]["paper_id"]
    paper = get_paper(paper_id) if paper_id else None
    data = experiment_of(paper_id) if paper_id else None
    return render_template("trace.html", papers=papers, paper=paper, experiment=data)


def _refresh_batch_status(batch_id):
    """根据确认进度在 PENDING_AUTHORS / READY_TO_SUBMIT 之间迁移。"""
    total, confirmed = counts(batch_id)
    target = "READY_TO_SUBMIT" if total > 0 and confirmed == total else "PENDING_AUTHORS"
    execute(
        "UPDATE batch SET status=%s WHERE batch_id=%s AND status IN ('PENDING_AUTHORS','READY_TO_SUBMIT')",
        (target, batch_id),
    )
