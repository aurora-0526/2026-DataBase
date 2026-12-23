# -*- coding: utf-8 -*-
"""汇交批次详情、作者确认、管理员审核与看板。"""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .access import (
    can_view_paper,
    is_admin as _is_admin,
    is_owner as _is_owner,
    same_institute as _same_institute,
)
from .db import (
    BusinessError,
    call_proc,
    execute,
    proc_error_message,
    query,
    retry_on_deadlock,
    tx,
)
from .security import login_required
from .services import (
    EDITABLE_STATUSES,
    STATUS_META,
    batch_snapshot,
    board_rows,
    confirmations,
    counts,
    current_batch,
    get_batch,
    get_paper,
    is_batch_author,
    list_batches,
    my_confirmation,
    revoke_author_only_accounts,
)
from .versions import frozen_results

bp = Blueprint("batches", __name__)

def _batch_readable(batch):
    """批次属于本所论文才可查看/处理（服务端校验，不能只靠页面隐藏）。"""
    paper = get_paper(batch["paper_id"]) if batch else None
    return _same_institute(paper) and bool(paper)


def _owns_batch_paper(batch):
    """管理员同时是这篇论文的负责人：不能受理、通过或退回自己提交的批次。"""
    return bool(batch) and batch["owner_person_id"] == g.user["person_id"]


def _back_confirm(batch_id):
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


def _back_review(batch_id):
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


def _proc_error(exc):
    return proc_error_message(exc, "操作失败：%s" % exc)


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


@bp.route("/batches")
@login_required
def batch_list():
    """汇交批次一级入口：按角色显示可处理的批次。"""
    me = g.user["person_id"]
    paper_id = request.args.get("paper_id", type=int)
    view = (request.args.get("view") or "active").strip()
    if view not in ("active", "history"):
        view = "active"
    admin_here = _is_admin()
    revoke_author_only_accounts()
    rows = list_batches(me, g.user["institute_id"], admin_here, paper_id)
    for row in rows:
        row["is_owner"] = row["owner_person_id"] == me
        row["is_author"] = bool(row["is_author"])
        row["paper_viewable"] = can_view_paper(row)
        row["action_label"] = "查看详情"
        if row["ended_at"] is None:
            if (admin_here and not row["is_owner"]
                    and row["status"] in ("PENDING_REVIEW", "IN_REVIEW")):
                # 管理员同时是这篇论文的负责人时不能自审，入口文字退回“查看详情”。
                row["action_label"] = "去审核"
            elif row["is_author"] and row["status"] in EDITABLE_STATUSES:
                row["action_label"] = "去确认"
            elif row["is_owner"] and row["status"] == "READY_TO_SUBMIT":
                row["action_label"] = "去提交"
    active_count = sum(1 for row in rows if row["ended_at"] is None)
    history_count = len(rows) - active_count
    rows = [row for row in rows if (row["ended_at"] is None) == (view == "active")]
    can_initiate = query(
        "SELECT 1 FROM paper WHERE owner_person_id = %s AND institute_id = %s LIMIT 1",
        (me, g.user["institute_id"]), one=True,
    ) is not None
    return render_template("batches.html", batches=rows, paper_id=paper_id,
                           is_admin=admin_here, can_initiate=can_initiate,
                           view=view, active_count=active_count,
                           history_count=history_count)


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
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


@bp.route("/batches/<int:batch_id>/confirm", methods=("POST",))
@login_required
@retry_on_deadlock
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
@retry_on_deadlock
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
@retry_on_deadlock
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
        revoke_author_only_accounts()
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
@retry_on_deadlock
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
    revoke_author_only_accounts()
    flash("已整体撤回，本轮结束；需要送审时请创建新批次。", "warning")
    return _back_confirm(batch_id)


@bp.route("/batches/<int:batch_id>/review")
@login_required
def review_page(batch_id):
    """兼容旧入口，统一进入批次详情。"""
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


@bp.route("/batches/<int:batch_id>/accept", methods=("POST",))
@login_required
def do_accept(batch_id):
    if not _is_admin():
        flash("仅研究所管理员可以受理批次。", "error")
        return _back_review(batch_id)
    batch = get_batch(batch_id)
    if batch is None or not _batch_readable(batch):
        flash("该批次不存在或属于其他研究所的论文，无权受理。", "error")
        return redirect(url_for("batches.board"))
    if _owns_batch_paper(batch):
        flash("无权受理自己负责的论文的批次，需由本所另一位管理员审核。", "error")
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
    batch = get_batch(batch_id)
    if batch is None or not _batch_readable(batch):
        flash("该批次不存在或属于其他研究所的论文，无权通过。", "error")
        return redirect(url_for("batches.board"))
    if _owns_batch_paper(batch):
        flash("无权通过自己负责的论文的批次，需由本所另一位管理员审核。", "error")
        return _back_review(batch_id)
    try:
        call_proc("sp_pass_batch", (batch_id, g.user["person_id"]))
        revoke_author_only_accounts()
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
        return redirect(url_for("batches.board"))
    if _owns_batch_paper(batch):
        flash("无权退回自己负责的论文的批次，需由本所另一位管理员审核。", "error")
        return _back_review(batch_id)
    comment = (request.form.get("comment") or "").strip()
    if len(comment) < 4:
        flash("请至少填写 4 个字的退回意见。", "error")
        return _back_review(batch_id)
    try:
        call_proc("sp_return_batch", (batch_id, g.user["person_id"], comment))
        revoke_author_only_accounts()
        flash("已退回修改，本轮结束。", "warning")
    except Exception as exc:  # noqa: BLE001
        flash(_proc_error(exc), "error")
    return _back_review(batch_id)
