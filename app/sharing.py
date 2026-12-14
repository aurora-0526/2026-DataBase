# -*- coding: utf-8 -*-
"""共享与按版本授权：申请、审批、受控下载。"""

import os
from datetime import date, timedelta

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

from .db import execute, query
from .security import has_role, login_required, is_maintainer

bp = Blueprint("sharing", __name__)


def _version_scope(version_id):
    return query(
        """
        SELECT mv.version_id, mv.version_no, mv.file_name, mv.storage_key, mv.sha256,
               m.material_id, m.material_type, p.paper_id, p.title,
               COALESCE((SELECT b.snap_public_level FROM batch_material bm
                         JOIN batch b USING(batch_id) JOIN archive a USING(batch_id)
                         WHERE bm.version_id=mv.version_id AND b.paper_id=p.paper_id
                         ORDER BY b.round_no DESC LIMIT 1), p.public_level) AS public_level,
               p.owner_person_id, p.institute_id
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        JOIN paper p ON p.paper_id = m.paper_id
        WHERE mv.version_id = %s
        """,
        (version_id,),
        one=True,
    )


def _direct_access(scope):
    """业务身份与具体批次的查阅权独立于按版本批准的个人授权。"""
    me = g.user["person_id"]
    same = scope["institute_id"] == g.user["institute_id"]
    internal = same and g.user["person_type"] == "INTERNAL" and g.user["person_status"] == "ACTIVE"
    if (same and has_role("ADMIN")) or scope["owner_person_id"] == me or is_maintainer(scope["paper_id"]):
        return True
    if query("""SELECT 1 FROM batch_author ba JOIN batch_material bm USING(batch_id)
                JOIN batch b USING(batch_id) WHERE ba.person_id=%s AND bm.version_id=%s
                AND b.paper_id=%s LIMIT 1""", (me, scope["version_id"], scope["paper_id"]), one=True):
        return True
    level = scope["public_level"]
    if level == "PUBLIC":
        return True
    if level == "INSTITUTE":
        return internal
    if level == "PROJECT" and internal:
        return bool(query("SELECT 1 FROM paper_author WHERE paper_id=%s AND person_id=%s",
                          (scope["paper_id"], me), one=True))
    return False


def _grant_info(version_id):
    """返回授予当前用户该版本的授权明细（含来源申请与有效期），无授权则 None。"""
    return query(
        """
        SELECT ari.request_id, ari.valid_until, ar.reviewed_at
        FROM access_request_item ari
        JOIN access_request ar ON ar.request_id = ari.request_id
        WHERE ari.version_id = %s AND ari.granted = 1 AND ar.status = 'APPROVED'
          AND ar.applicant_person_id = %s
          AND (ari.valid_until IS NULL OR ari.valid_until >= CURDATE())
        LIMIT 1
        """,
        (version_id, g.user["person_id"]),
        one=True,
    )


def _granted(version_id):
    return _grant_info(version_id) is not None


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
        SELECT mv.version_id, mv.version_no, mv.file_name, m.material_type, p.paper_id, p.title
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        JOIN paper p ON p.paper_id = m.paper_id
        WHERE p.institute_id = %s
        ORDER BY p.paper_id, m.material_type, mv.version_no DESC
        """,
        (g.user["institute_id"],),
    )

    # 管理员：已批准但仍在有效期内的授权，可撤销（提高项）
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
                      JOIN access_request_item ari2 ON ari2.version_id = dl.version_id
                     WHERE ari2.request_id = ar.request_id) AS download_cnt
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
        versions=versions,
    )


@bp.route("/sharing/apply", methods=("POST",))
@login_required
def apply():
    version_ids = request.form.getlist("version_ids", type=int)
    reason = (request.form.get("reason") or "").strip()
    if not version_ids:
        flash("请选择要申请的材料版本。", "error")
        return redirect(url_for("sharing.index"))
    if len(reason) < 4:
        flash("请至少填写 4 个字的申请理由。", "error")
        return redirect(url_for("sharing.index"))

    scopes = [_version_scope(vid) for vid in version_ids]
    if any(s is None for s in scopes):
        flash("所选材料版本不存在。", "error")
        return redirect(url_for("sharing.index"))
    paper_ids = {s["paper_id"] for s in scopes}
    if len(paper_ids) != 1:
        flash("一次申请只能针对同一篇论文的材料版本。", "error")
        return redirect(url_for("sharing.index"))
    paper_id = paper_ids.pop()

    request_id = execute(
        """INSERT INTO access_request (applicant_person_id, paper_id, reason, status)
           VALUES (%s, %s, %s, 'PENDING')""",
        (g.user["person_id"], paper_id, reason),
    )
    for vid in version_ids:
        execute(
            "INSERT INTO access_request_item (request_id, version_id, granted) VALUES (%s, %s, 0)",
            (request_id, vid),
        )
    flash("申请已提交，等待研究所管理员审批。", "success")
    return redirect(url_for("sharing.index"))


def _pending_request(request_id):
    return query(
        """
        SELECT ar.*, pa.institute_id FROM access_request ar
        JOIN paper pa ON pa.paper_id = ar.paper_id
        WHERE ar.request_id = %s AND ar.status = 'PENDING'
        """,
        (request_id,),
        one=True,
    )


@bp.route("/sharing/<int:request_id>/approve", methods=("POST",))
@login_required
def approve(request_id):
    if not has_role("ADMIN"):
        flash("仅研究所管理员可以审批共享申请。", "error")
        return redirect(url_for("sharing.index"))
    row = _pending_request(request_id)
    if row is None or row["institute_id"] != g.user["institute_id"]:
        flash("申请不存在或已处理。", "error")
        return redirect(url_for("sharing.index"))
    days = request.form.get("days", type=int) or 30
    if days < 1 or days > 365:
        flash("授权有效期需在 1 到 365 天之间。", "error")
        return redirect(url_for("sharing.index"))
    execute(
        """UPDATE access_request SET status='APPROVED', reviewer_person_id=%s, reviewed_at=NOW()
           WHERE request_id=%s""",
        (g.user["person_id"], request_id),
    )
    execute(
        """UPDATE access_request_item
           SET granted=1, valid_until=DATE_ADD(CURDATE(), INTERVAL %s DAY)
           WHERE request_id=%s""",
        (days, request_id),
    )
    execute(
        """INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
           VALUES (%s, 'ACCESS_REQUEST', %s, 'APPROVE', %s)""",
        (g.user["person_id"], request_id, "批准访问申请，有效期 %d 天" % days),
    )
    flash("已批准，授权有效期 %d 天（至 %s）。申请人可下载获批版本。"
          % (days, (date.today() + timedelta(days=days)).isoformat()), "success")
    return redirect(url_for("sharing.index"))


@bp.route("/sharing/<int:request_id>/revoke", methods=("POST",))
@login_required
def revoke(request_id):
    """撤销已批准的授权（提高项）：立即失效，历史保留。"""
    if not has_role("ADMIN"):
        flash("仅研究所管理员可以撤销授权。", "error")
        return redirect(url_for("sharing.index"))
    row = query(
        """
        SELECT ar.*, pa.institute_id FROM access_request ar
        JOIN paper pa ON pa.paper_id = ar.paper_id
        WHERE ar.request_id = %s AND ar.status = 'APPROVED'
        """,
        (request_id,),
        one=True,
    )
    if row is None or row["institute_id"] != g.user["institute_id"]:
        flash("授权不存在或已失效。", "error")
        return redirect(url_for("sharing.index"))
    execute(
        """UPDATE access_request
           SET status='REVOKED', revoked_at=NOW(), revoked_by=%s
           WHERE request_id=%s AND status='APPROVED'""",
        (g.user["person_id"], request_id),
    )
    execute(
        """INSERT INTO operation_log (operator_person_id, object_type, object_id, action, detail)
           VALUES (%s, 'ACCESS_REQUEST', %s, 'REVOKE', '撤销已批准的材料访问授权')""",
        (g.user["person_id"], request_id),
    )
    flash("已撤销该授权，相关版本立即不可下载。", "warning")
    return redirect(url_for("sharing.index"))


@bp.route("/sharing/<int:request_id>/reject", methods=("POST",))
@login_required
def reject(request_id):
    if not has_role("ADMIN"):
        flash("仅研究所管理员可以审批共享申请。", "error")
        return redirect(url_for("sharing.index"))
    comment = (request.form.get("comment") or "").strip()
    if len(comment) < 4:
        flash("请至少填写 4 个字的驳回理由。", "error")
        return redirect(url_for("sharing.index"))
    row = _pending_request(request_id)
    if row is None or row["institute_id"] != g.user["institute_id"]:
        flash("申请不存在或已处理。", "error")
        return redirect(url_for("sharing.index"))
    execute(
        """UPDATE access_request SET status='REJECTED', reviewer_person_id=%s,
                                     reviewed_at=NOW(), comment=%s
           WHERE request_id=%s""",
        (g.user["person_id"], comment, request_id),
    )
    flash("已驳回该申请。", "info")
    return redirect(url_for("sharing.index"))


@bp.route("/download/<int:version_id>")
@login_required
def download(version_id):
    scope = _version_scope(version_id)
    if scope is None:
        abort(404)

    allowed = _direct_access(scope)
    grant = None
    if not allowed:
        grant = _grant_info(version_id)
        allowed = grant is not None

    if not allowed:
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
