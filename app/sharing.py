# -*- coding: utf-8 -*-
"""共享与按版本授权：申请、审批、受控下载。"""

import os

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from .db import BusinessError, execute, query, retry_on_deadlock, tx
from .access import (
    can_request_version,
    can_view_version,
    grant_info,
    request_blocker,
    version_scope,
)
from .security import has_role, login_required

bp = Blueprint("sharing", __name__)


def _require_admin(message):
    if not has_role("ADMIN"):
        flash(message, "error")
        return False
    return True


def _lock_request(cur, request_id, status, missing_message):
    """锁定处于指定状态的申请；同一申请被同时处理时在此串行化。"""
    cur.execute(
        "SELECT paper_id FROM access_request WHERE request_id = %s AND status = %s FOR UPDATE",
        (request_id, status),
    )
    request_row = cur.fetchone()
    institute_id = None
    if request_row is not None:
        cur.execute("SELECT institute_id FROM paper WHERE paper_id = %s", (request_row["paper_id"],))
        paper_row = cur.fetchone()
        institute_id = paper_row["institute_id"] if paper_row else None
    # 外所的申请与不存在的申请给出相同提示，不泄露其他研究所的申请编号。
    if institute_id != g.user["institute_id"]:
        raise BusinessError(missing_message)


def _reject_own(cur, request_id):
    """申请人本人不能处理自己的申请：批准与驳回都要由本所另一位管理员完成。"""
    cur.execute("SELECT applicant_person_id FROM access_request WHERE request_id = %s", (request_id,))
    row = cur.fetchone()
    if row and row["applicant_person_id"] == g.user["person_id"]:
        raise BusinessError("不能审批本人提交的共享申请，需由本所另一位管理员处理。")


@bp.route("/sharing")
@login_required
def index():
    me = g.user["person_id"]
    my_requests = query(
        """
        SELECT ar.*, pa.title,
               (SELECT COUNT(*) FROM access_request_item WHERE request_id = ar.request_id) AS item_cnt,
               (SELECT GROUP_CONCAT(CONCAT(m.material_type, ' V', mv.version_no) ORDER BY mv.version_no SEPARATOR '、')
                  FROM access_request_item ari
                  JOIN material_version mv ON mv.version_id = ari.version_id
                  JOIN material m ON m.material_id = mv.material_id
                 WHERE ari.request_id = ar.request_id) AS item_text
        FROM access_request ar JOIN paper pa ON pa.paper_id = ar.paper_id
        WHERE ar.applicant_person_id = %s
        ORDER BY ar.created_at DESC
        """,
        (me,),
    )
    grants = query(
        """
        SELECT ari.version_id, ari.valid_until, mv.version_no, mv.file_name,
               m.material_type, p.title, ar.reviewed_at, ar.request_id,
               (SELECT COUNT(*) FROM download_log dl
                 WHERE dl.version_id = ari.version_id AND dl.person_id = ar.applicant_person_id) AS my_downloads,
               (SELECT COUNT(*) FROM download_log dl WHERE dl.version_id = ari.version_id) AS total_downloads,
               CASE WHEN ari.valid_until IS NULL THEN NULL
                    ELSE DATEDIFF(ari.valid_until, CURDATE()) END AS days_left
        FROM access_request_item ari
        JOIN access_request ar ON ar.request_id = ari.request_id
        JOIN material_version mv ON mv.version_id = ari.version_id
        JOIN material m ON m.material_id = mv.material_id
        JOIN paper p ON p.paper_id = m.paper_id
        WHERE ar.applicant_person_id = %s AND ari.granted = 1 AND ar.status = 'APPROVED'
          AND (ari.valid_until IS NULL OR ari.valid_until >= CURDATE())
        ORDER BY ar.reviewed_at DESC
        """,
        (me,),
    )
    pending = []
    if has_role("ADMIN"):
        pending = query(
            """
            SELECT ar.*, pa.title, p.name AS applicant_name,
                   (SELECT GROUP_CONCAT(CONCAT(m.material_type, ' V', mv.version_no) ORDER BY mv.version_no SEPARATOR '、')
                      FROM access_request_item ari
                      JOIN material_version mv ON mv.version_id = ari.version_id
                      JOIN material m ON m.material_id = mv.material_id
                     WHERE ari.request_id = ar.request_id) AS item_text
            FROM access_request ar
            JOIN paper pa ON pa.paper_id = ar.paper_id
            JOIN person p ON p.person_id = ar.applicant_person_id
            WHERE ar.status = 'PENDING' AND pa.institute_id = %s
            ORDER BY ar.created_at
            """,
            (g.user["institute_id"],),
        )
    versions = query(
        """
        SELECT mv.version_id, mv.version_no, m.material_type, m.name AS material_name,
               p.paper_id, p.title
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        JOIN paper p ON p.paper_id = m.paper_id
        WHERE p.institute_id = %s
        ORDER BY p.paper_id, m.material_type, mv.version_no DESC
        """,
        (g.user["institute_id"],),
    )
    # 清单只列本人现在可以申请的版本：未公开、按其他规则看不到、没有有效授权也没有待审批的申请
    versions = [v for v in versions if can_request_version(v["version_id"])]
    # 申请清单按论文分组，页面上每篇论文下面列出它的各个版本供勾选
    catalog = []
    for v in versions:
        if not catalog or catalog[-1]["paper_id"] != v["paper_id"]:
            catalog.append({"paper_id": v["paper_id"], "title": v["title"], "versions": []})
        catalog[-1]["versions"].append(v)

    # 管理员：已批准的授权记录（含已过期的历史授权），仍可撤销
    active = []
    if has_role("ADMIN"):
        active = query(
            """
            SELECT ar.request_id, ar.reviewed_at, p.name AS applicant_name, pa.title,
                   (SELECT GROUP_CONCAT(CONCAT(m.material_type, ' V', mv.version_no)
                                        ORDER BY mv.version_no SEPARATOR '、')
                      FROM access_request_item ari
                      JOIN material_version mv ON mv.version_id = ari.version_id
                      JOIN material m ON m.material_id = mv.material_id
                     WHERE ari.request_id = ar.request_id) AS item_text,
                   (SELECT MIN(ari.valid_until) FROM access_request_item ari
                     WHERE ari.request_id = ar.request_id) AS valid_until,
                   DATEDIFF((SELECT MIN(ari3.valid_until) FROM access_request_item ari3
                              WHERE ari3.request_id = ar.request_id), CURDATE()) AS days_left,
                   (SELECT COUNT(*) FROM download_log dl
                     WHERE dl.request_id = ar.request_id) AS download_cnt
            FROM access_request ar
            JOIN person p ON p.person_id = ar.applicant_person_id
            JOIN paper pa ON pa.paper_id = ar.paper_id
            WHERE ar.status = 'APPROVED' AND pa.institute_id = %s
            ORDER BY ar.reviewed_at DESC
            """,
            (g.user["institute_id"],),
        )

    return render_template(
        "sharing.html",
        my_requests=my_requests,
        grants=grants,
        pending=pending,
        active=active,
        catalog=catalog,
    )


@bp.route("/sharing/apply", methods=("POST",))
@login_required
def apply():
    # 页面多选框不会重复，手工构造的请求可能重复；去重后明细不会撞主键。
    version_ids = list(dict.fromkeys(request.form.getlist("version_ids", type=int)))
    reason = (request.form.get("reason") or "").strip()
    if not version_ids:
        flash("请选择要申请的材料版本。", "error")
        return redirect(url_for("sharing.index"))
    if len(reason) < 4:
        flash("请至少填写 4 个字的申请理由。", "error")
        return redirect(url_for("sharing.index"))
    if len(reason) > 500:
        flash("申请理由不能超过 500 个字。", "error")
        return redirect(url_for("sharing.index"))

    scopes = [version_scope(vid) for vid in version_ids]
    if any(s is None for s in scopes):
        flash("所选材料版本不存在。", "error")
        return redirect(url_for("sharing.index"))
    paper_ids = {s["paper_id"] for s in scopes}
    if len(paper_ids) != 1:
        flash("一次申请只能针对同一篇论文的材料版本。", "error")
        return redirect(url_for("sharing.index"))
    paper_id = paper_ids.pop()

    # 页面清单与这里是同一条规则：手工构造的请求也会被拦住，并说明是哪个版本因为什么不能申请。
    blocked = []
    for vid, scope in zip(version_ids, scopes):
        why = request_blocker(vid, scope)
        if why:
            blocked.append("版本 #%d %s" % (vid, why))
    if blocked:
        flash("申请未提交：" + "；".join(blocked), "error")
        return redirect(url_for("sharing.index"))

    # 申请与明细写入同一事务，不会留下没有明细的申请。
    with tx() as db, db.cursor() as cur:
        cur.execute(
            """INSERT INTO access_request (applicant_person_id, paper_id, reason, status)
               VALUES (%s, %s, %s, 'PENDING')""",
            (g.user["person_id"], paper_id, reason),
        )
        request_id = cur.lastrowid
        cur.executemany(
            "INSERT INTO access_request_item (request_id, version_id, granted) VALUES (%s, %s, 0)",
            [(request_id, vid) for vid in version_ids],
        )
    flash("申请已提交，等待研究所管理员审批。", "success")
    return redirect(url_for("sharing.index"))


@retry_on_deadlock
def _approve(request_id, days):
    """批准待审批的申请：结论、获准范围与审计日志写入同一事务；返回写入的有效期。"""
    with tx() as db, db.cursor() as cur:
        _lock_request(cur, request_id, "PENDING", "申请不存在或已处理。")
        _reject_own(cur, request_id)
        cur.execute(
            """UPDATE access_request SET status='APPROVED', reviewer_person_id=%s, reviewed_at=NOW()
               WHERE request_id=%s""",
            (g.user["person_id"], request_id),
        )
        cur.execute(
            """UPDATE access_request_item
               SET granted=1, valid_until=DATE_ADD(CURDATE(), INTERVAL %s DAY)
               WHERE request_id=%s""",
            (days, request_id),
        )
        cur.execute(
            """INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
               VALUES (%s, 'ACCESS_REQUEST', %s, 'APPROVE', %s)""",
            (g.user["person_id"], request_id, "批准访问申请，有效期 %d 天" % days),
        )
        cur.execute(
            "SELECT MIN(valid_until) AS valid_until FROM access_request_item WHERE request_id=%s",
            (request_id,),
        )
        return cur.fetchone()["valid_until"]


@retry_on_deadlock
def _reject(request_id, comment):
    """驳回待审批的申请：结论、理由与审计日志写入同一事务。"""
    with tx() as db, db.cursor() as cur:
        _lock_request(cur, request_id, "PENDING", "申请不存在或已处理。")
        _reject_own(cur, request_id)
        cur.execute(
            """UPDATE access_request SET status='REJECTED', reviewer_person_id=%s,
                                         reviewed_at=NOW(), comment=%s
               WHERE request_id=%s""",
            (g.user["person_id"], comment, request_id),
        )
        cur.execute(
            """INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
               VALUES (%s, 'ACCESS_REQUEST', %s, 'REJECT', %s)""",
            (g.user["person_id"], request_id, "驳回访问申请：" + comment),
        )


@retry_on_deadlock
def _revoke(request_id):
    """撤销已批准的授权：立即失效，历史保留。"""
    with tx() as db, db.cursor() as cur:
        _lock_request(cur, request_id, "APPROVED", "授权不存在或已失效。")
        cur.execute(
            """UPDATE access_request
               SET status='REVOKED', revoked_at=NOW(), revoked_by=%s
               WHERE request_id=%s""",
            (g.user["person_id"], request_id),
        )
        cur.execute(
            """INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
               VALUES (%s, 'ACCESS_REQUEST', %s, 'REVOKE', '撤销已批准的材料访问授权')""",
            (g.user["person_id"], request_id),
        )


@bp.route("/sharing/<int:request_id>/approve", methods=("POST",))
@login_required
def approve(request_id):
    if not _require_admin("仅研究所管理员可以审批共享申请。"):
        return redirect(url_for("sharing.index"))
    # 有效期留空时沿用页面默认的 30 天；其余输入必须是 1 到 365 的整数。
    days_text = (request.form.get("days") or "").strip() or "30"
    days = int(days_text) if days_text.isdigit() else 0
    if not 1 <= days <= 365:
        flash("授权有效期需在 1 到 365 天之间。", "error")
        return redirect(url_for("sharing.index"))
    try:
        valid_until = _approve(request_id, days)
    except BusinessError as exc:
        flash(str(exc), "error")
    else:
        flash("已批准，授权有效期 %d 天（至 %s）。申请人可下载获批版本。" % (days, valid_until),
              "success")
    return redirect(url_for("sharing.index"))


@bp.route("/sharing/<int:request_id>/revoke", methods=("POST",))
@login_required
def revoke(request_id):
    if not _require_admin("仅研究所管理员可以撤销授权。"):
        return redirect(url_for("sharing.index"))
    try:
        _revoke(request_id)
    except BusinessError as exc:
        flash(str(exc), "error")
    else:
        flash("已撤销该授权，相关版本立即不可下载。", "warning")
    return redirect(url_for("sharing.index"))


@bp.route("/sharing/<int:request_id>/reject", methods=("POST",))
@login_required
def reject(request_id):
    if not _require_admin("仅研究所管理员可以审批共享申请。"):
        return redirect(url_for("sharing.index"))
    comment = (request.form.get("comment") or "").strip()
    if len(comment) < 4:
        flash("请至少填写 4 个字的驳回理由。", "error")
        return redirect(url_for("sharing.index"))
    if len(comment) > 500:
        flash("驳回理由不能超过 500 个字。", "error")
        return redirect(url_for("sharing.index"))
    try:
        _reject(request_id, comment)
    except BusinessError as exc:
        flash(str(exc), "error")
    else:
        flash("已驳回该申请。", "info")
    return redirect(url_for("sharing.index"))


@bp.route("/download/<int:version_id>")
@login_required
def download(version_id):
    scope = version_scope(version_id)
    if scope is None:
        abort(404)

    grant = grant_info(version_id)
    if not can_view_version(version_id, scope):
        return render_template(
            "error.html",
            message="当前账号未获该版本的下载授权。授权精确到材料版本，获批某个版本不代表获得其他版本；"
                    "授权过期或被撤销后同样不可下载。",
        ), 403

    upload_dir = current_app.config["UPLOAD_DIR"]
    filename = os.path.basename(scope["storage_key"])
    if not os.path.exists(os.path.join(upload_dir, filename)):
        return render_template(
            "error.html",
            message="文件本体不在本地存储目录中（演示环境未放置大文件）。库中保存的是元数据与存储标识：%s。"
            % scope["storage_key"],
        ), 404

    # 下载日志：统计下载次数、追溯授权使用情况（只增）
    execute(
        """INSERT INTO download_log (version_id, person_id, request_id, ip_addr)
           VALUES (%s, %s, %s, %s)""",
        (version_id, g.user["person_id"], grant["request_id"] if grant else None,
         request.remote_addr),
    )
    return send_from_directory(upload_dir, filename, as_attachment=True, download_name=scope["file_name"])
