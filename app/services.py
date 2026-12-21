# -*- coding: utf-8 -*-
"""页面用到的常量与查询封装。"""

from .db import execute, query

STATUS_META = {
    "DRAFT": ("草稿", "gray"),
    "PENDING_AUTHORS": ("待共同作者确认", "orange"),
    "READY_TO_SUBMIT": ("确认完成待提交", "blue"),
    "PENDING_REVIEW": ("待管理员审核", "purple"),
    "IN_REVIEW": ("审核中", "cyan"),
    "DISPUTED": ("存在异议", "red"),
    "RETURNED": ("退回修改", "red"),
    "WITHDRAWN": ("已撤回", "dark"),
    "ARCHIVED": ("已归档", "green"),
}

CONFIRM_META = {
    "CONFIRMED": ("已确认", "green"),
    "WITHDRAWN": ("已撤回", "dark"),
    "DISPUTED": ("有异议", "red"),
}

# 实验运行状态的徽章颜色；失败等其他状态一律用红色。
RUN_STATUS_CLASS = {
    "SUCCESS": "green",
    "RUNNING": "blue",
}

REQUEST_META = {
    "PENDING": ("待审批", "orange"),
    "APPROVED": ("已通过", "green"),
    "REJECTED": ("已驳回", "red"),
    "REVOKED": ("已撤销", "dark"),
}

ROLE_LABELS = {
    "ADMIN": "研究所管理员",
    "AUTHOR_OWNER": "论文负责人",
    "CO_AUTHOR": "共同作者",
    "MAINTAINER": "授权维护成员",
    "DATA_USER": "数据使用者",
}

OPEN_STATUSES = ("DRAFT", "PENDING_AUTHORS", "READY_TO_SUBMIT", "PENDING_REVIEW", "IN_REVIEW")
EDITABLE_STATUSES = ("PENDING_AUTHORS", "READY_TO_SUBMIT")


def institute_id():
    from flask import g

    return g.user["institute_id"] if g.user else None


def list_papers(owner_id=None, author_id=None, batch_status=None, keyword=None):
    """论文列表：按负责人、作者、最新汇交状态与关键字筛选，可见性在路由层统一过滤。"""
    sql = """
        SELECT p.*, o.name AS owner_name, i.name AS institute_name,
               b.batch_id, b.round_no, b.status AS batch_status, b.initiated_at, b.ended_at,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed_cnt
        FROM paper p
        JOIN person o ON o.person_id = p.owner_person_id
        JOIN institute i ON i.institute_id = p.institute_id
        LEFT JOIN batch b ON b.paper_id = p.paper_id
            AND b.round_no = (SELECT MAX(b2.round_no) FROM batch b2 WHERE b2.paper_id = p.paper_id)
        WHERE 1 = 1
    """
    args = []
    if owner_id:
        sql += " AND p.owner_person_id = %s"
        args.append(owner_id)
    if author_id:
        sql += (" AND EXISTS (SELECT 1 FROM paper_author pa"
                " WHERE pa.paper_id = p.paper_id AND pa.person_id = %s)")
        args.append(author_id)
    if batch_status:
        if batch_status == "NONE":
            sql += " AND b.batch_id IS NULL"
        else:
            sql += " AND b.status = %s"
            args.append(batch_status)
    if keyword:
        sql += " AND (p.title LIKE %s OR COALESCE(p.keywords, '') LIKE %s)"
        like = "%%%s%%" % keyword
        args.extend([like, like])
    sql += " ORDER BY p.paper_id"
    return query(sql, tuple(args))


def list_batches(person_id, institute_id, is_admin, paper_id=None):
    """批次列表：管理员看本所，普通用户看自己负责或参与的批次。"""
    sql = """
        SELECT b.batch_id, b.paper_id, b.round_no, b.status, b.initiated_at, b.ended_at,
               COALESCE(b.snap_title, p.title) AS title, p.owner_person_id,
               p.institute_id, p.public_level,
               o.name AS owner_name,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed_cnt,
               EXISTS (SELECT 1 FROM batch_author ba2
                       WHERE ba2.batch_id = b.batch_id AND ba2.person_id = %s) AS is_author,
               r.decision AS review_decision
        FROM batch b
        JOIN paper p ON p.paper_id = b.paper_id
        JOIN person o ON o.person_id = p.owner_person_id
        LEFT JOIN review r ON r.batch_id = b.batch_id
        WHERE p.institute_id = %s
    """
    args = [person_id, institute_id]
    if not is_admin:
        sql += (" AND (p.owner_person_id = %s OR EXISTS ("
                "SELECT 1 FROM batch_author ba3 WHERE ba3.batch_id = b.batch_id"
                " AND ba3.person_id = %s))")
        args.extend([person_id, person_id])
    if paper_id:
        sql += " AND b.paper_id = %s"
        args.append(paper_id)
    sql += " ORDER BY (b.ended_at IS NULL) DESC, b.paper_id, b.round_no DESC"
    return query(sql, tuple(args))


def paper_filter_options(institute_id=None):
    """论文列表筛选下拉项；不指定研究所时返回全部人员，供跨所公开论文筛选。"""
    if institute_id is None:
        return query("SELECT person_id, name FROM person ORDER BY person_id")
    return query(
        """
        SELECT DISTINCT pp.person_id, pp.name
        FROM person pp
        WHERE pp.institute_id = %s
           OR pp.person_id IN (
                SELECT pa.person_id FROM paper_author pa
                JOIN paper p ON p.paper_id = pa.paper_id
                WHERE p.institute_id = %s)
        ORDER BY pp.person_id
        """,
        (institute_id, institute_id),
    )


def board_rows(institute_id, status=None):
    """管理员看板：每个批次一行，含确认进度、未确认人员与异议人员。"""
    sql = """
        SELECT b.batch_id, b.round_no, b.status, b.initiated_at, b.ended_at,
               p.paper_id, COALESCE(b.snap_title,p.title) AS title,
               COALESCE(b.snap_public_level,p.public_level) AS public_level, b.snap_author_count,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed_cnt,
               (SELECT GROUP_CONCAT(pp.name ORDER BY ba.author_order SEPARATOR '、')
                  FROM batch_author ba
                  JOIN person pp ON pp.person_id = ba.person_id
                  LEFT JOIN confirmation c2
                         ON c2.batch_id = ba.batch_id AND c2.person_id = ba.person_id
                 WHERE ba.batch_id = b.batch_id
                   AND (c2.status IS NULL OR c2.status IN ('WITHDRAWN', 'DISPUTED'))) AS unconfirmed_names,
               (SELECT GROUP_CONCAT(CONCAT(pp.name, '：', COALESCE(c3.comment, ''))
                                    ORDER BY ba.author_order SEPARATOR '；')
                  FROM batch_author ba
                  JOIN person pp ON pp.person_id = ba.person_id
                  JOIN confirmation c3
                    ON c3.batch_id = ba.batch_id AND c3.person_id = ba.person_id
                 WHERE ba.batch_id = b.batch_id AND c3.status = 'DISPUTED') AS disputed_detail
        FROM batch b
        JOIN paper p ON p.paper_id = b.paper_id
        WHERE p.institute_id = %s
    """
    args = [institute_id]
    if status:
        sql += " AND b.status = %s"
        args.append(status)
    sql += " ORDER BY b.status, b.initiated_at DESC, b.batch_id DESC"
    return query(sql, tuple(args))


def download_stats(paper_id):
    """按材料版本统计下载次数与最近下载时间。"""
    return query(
        """
        SELECT mv.version_id, mv.version_no, m.material_type, mv.file_name,
               COUNT(dl.download_id) AS download_cnt,
               MAX(dl.downloaded_at) AS last_download_at
        FROM material_version mv
        JOIN material m ON m.material_id = mv.material_id
        LEFT JOIN download_log dl ON dl.version_id = mv.version_id
        WHERE m.paper_id = %s
        GROUP BY mv.version_id, mv.version_no, m.material_type, mv.file_name
        ORDER BY m.material_type, mv.version_no DESC
        """,
        (paper_id,),
    )


def get_paper(paper_id):
    return query(
        """
        SELECT p.*, o.name AS owner_name
        FROM paper p JOIN person o ON o.person_id = p.owner_person_id
        WHERE p.paper_id = %s
        """,
        (paper_id,),
        one=True,
    )


def get_batch(batch_id):
    return query(
        """
        SELECT b.*, COALESCE(b.snap_title,p.title) AS title, p.owner_person_id,
               r.submitted_at, r.accepted_at, r.decision, r.comment AS review_comment,
               r.reviewer_person_id, r.decider_person_id, r.decided_at,
               rv.name AS reviewer_name, dc.name AS decider_name
        FROM batch b
        JOIN paper p ON p.paper_id = b.paper_id
        LEFT JOIN review r ON r.batch_id = b.batch_id
        LEFT JOIN person rv ON rv.person_id = r.reviewer_person_id
        LEFT JOIN person dc ON dc.person_id = r.decider_person_id
        WHERE b.batch_id = %s
        """,
        (batch_id,),
        one=True,
    )


def current_batch(paper_id):
    return query(
        "SELECT * FROM batch WHERE paper_id = %s AND open_key IS NOT NULL",
        (paper_id,),
        one=True,
    )


def latest_batch(paper_id):
    return query(
        "SELECT * FROM batch WHERE paper_id = %s ORDER BY round_no DESC LIMIT 1",
        (paper_id,),
        one=True,
    )


def batch_authors(batch_id):
    return query(
        """
        SELECT ba.*, p.name, p.employee_no, u.account_id
        FROM batch_author ba
        JOIN person p ON p.person_id = ba.person_id
        LEFT JOIN account u ON u.person_id = ba.person_id
        WHERE ba.batch_id = %s
        ORDER BY ba.author_order
        """,
        (batch_id,),
    )


def confirmations(batch_id):
    """本批次名单 + 当前确认状态（没有记录的按待确认处理）。"""
    return query(
        """
        SELECT ba.author_order, ba.person_id, ba.author_type, ba.is_corresponding,
               p.name, p.employee_no,
               COALESCE(c.status, 'PENDING') AS status,
               c.confirmed_at, c.comment
        FROM batch_author ba
        JOIN person p ON p.person_id = ba.person_id
        LEFT JOIN confirmation c
               ON c.batch_id = ba.batch_id AND c.person_id = ba.person_id
        WHERE ba.batch_id = %s
        ORDER BY ba.author_order
        """,
        (batch_id,),
    )


def batch_snapshot(batch_id):
    return query(
        """
        SELECT bm.version_id, bm.material_type_snap, m.material_type, mv.version_no,
               mv.file_name, mv.sha256, mv.uploaded_at
        FROM batch_material bm
        JOIN material_version mv ON mv.version_id = bm.version_id
        JOIN material m ON m.material_id = mv.material_id
        WHERE bm.batch_id = %s
        ORDER BY m.material_type, mv.version_no
        """,
        (batch_id,),
    )


def counts(batch_id):
    row = query(
        """
        SELECT (SELECT COUNT(*) FROM batch_author WHERE batch_id = %s) AS total,
               (SELECT COUNT(*) FROM confirmation
                 WHERE batch_id = %s AND status = 'CONFIRMED') AS confirmed
        """,
        (batch_id, batch_id),
        one=True,
    )
    return row["total"], row["confirmed"]


def my_confirmation(batch_id, person_id):
    return query(
        "SELECT * FROM confirmation WHERE batch_id = %s AND person_id = %s",
        (batch_id, person_id),
        one=True,
    )


def is_batch_author(batch_id, person_id):
    return query(
        "SELECT 1 FROM batch_author WHERE batch_id = %s AND person_id = %s",
        (batch_id, person_id),
        one=True,
    ) is not None


def batch_history(paper_id):
    return query(
        """
        SELECT b.*,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed_cnt,
               r.decision, r.comment AS review_comment, r.decided_at
        FROM batch b
        LEFT JOIN review r ON r.batch_id = b.batch_id
        WHERE b.paper_id = %s
        ORDER BY b.round_no DESC
        """,
        (paper_id,),
    )


def revoke_author_only_accounts():
    """将已完成全部未结束批次确认的作者专用账号彻底停用。"""
    execute(
        """UPDATE account a
           SET a.status = 'DISABLED'
           WHERE a.status = 'AUTHOR_ONLY'
             AND NOT EXISTS (
               SELECT 1
               FROM batch_author ba
               JOIN batch b ON b.batch_id = ba.batch_id
               WHERE ba.person_id = a.person_id AND b.ended_at IS NULL
             )"""
    )


def materials(paper_id):
    return query(
        """
        SELECT m.material_id, m.material_type, m.name,
               mv.version_id, mv.version_no, mv.file_name, mv.sha256, mv.storage_key,
               mv.file_size,mv.file_format,mv.change_note,mv.uploaded_at, up.name AS uploader_name
        FROM material m
        LEFT JOIN material_version mv ON mv.material_id = m.material_id
        LEFT JOIN person up ON up.person_id = mv.uploader_id
        WHERE m.paper_id = %s
        ORDER BY m.material_id, mv.version_no DESC
        """,
        (paper_id,),
    )


def experiments_of(paper_id):
    tasks = query("SELECT * FROM experiment_task WHERE paper_id=%s ORDER BY task_id", (paper_id,))
    runs = query("""SELECT r.*,p.name AS operator_name FROM experiment_run r
                    JOIN experiment_task t USING(task_id) JOIN person p ON p.person_id=r.operator_person_id
                    WHERE t.paper_id=%s ORDER BY r.run_no""", (paper_id,))
    versions = {v["version_id"]: v for v in materials(paper_id) if v["version_id"]}
    results = query("""SELECT er.*,mv.version_no,mv.file_name,mv.sha256 FROM experiment_result er
                       JOIN experiment_run r USING(run_id) JOIN experiment_task t USING(task_id)
                       JOIN material_version mv ON mv.version_id=er.result_version_id
                       WHERE t.paper_id=%s ORDER BY er.result_id""", (paper_id,))
    refs = query("""SELECT x.*,v.file_name,v.version_no FROM paper_version_result x
                    JOIN material_version v ON v.version_id=x.paper_version_id
                    JOIN material m USING(material_id) WHERE m.paper_id=%s ORDER BY v.version_id""", (paper_id,))
    for result in results:
        result["refs"] = [ref for ref in refs if ref["result_id"] == result["result_id"]]
    for run in runs:
        run["versions"] = [dict(versions[run[field]], kind=label) for field, label in (
            ("code_version_id", "代码"), ("data_version_id", "数据"),
            ("config_version_id", "配置"), ("log_version_id", "日志")) if run[field] in versions]
        run["results"] = [r for r in results if r["run_id"] == run["run_id"]]
        # 运行状态徽章颜色与“硬件 / 软件”环境文本由追溯页、论文页共用，在这里算一次。
        run["status_class"] = RUN_STATUS_CLASS.get(run["run_status"], "red")
        run["env_text"] = " / ".join(part for part in (run["hw_env"], run["sw_env"]) if part)
    return [{"task": task, "runs": [r for r in runs if r["task_id"] == task["task_id"]]} for task in tasks]


def _fit(text, units):
    """按显示宽度截断：全角字符记 2 个单位、半角记 1 个单位，超出部分以省略号结尾。"""
    shown, width = [], 0
    for ch in str(text or ""):
        size = 2 if ord(ch) > 0x2E7F else 1
        if width + size > units:
            return "".join(shown) + "…"
        shown.append(ch)
        width += size
    return "".join(shown)


def trace_graph(experiment):
    """把追溯链路整理成 SVG 可渲染的节点与连线：结果版本 → 实验运行 → 实际使用版本。

    仅做几何布局，数据仍来自 experiments_of()，保证图中版本与表格一致。
    参数、环境两行标签排在节点区下方，长文本按显示宽度截断，不压住任何节点。
    """

    def body_height(run):
        """节点区高度：结果列（每项 76）、版本列（每项 54）与运行节点底边三者取最高。"""
        n_results = len(run["results"] or [None])
        return max(n_results * 76, len(run.get("versions") or []) * 54, n_results * 38 + 46)

    runs = (experiment or {}).get("runs") or []
    if not runs:
        return {"width": 0, "height": 0, "nodes": [], "edges": [], "labels": []}

    # 每行在节点区下方留 62 给两行标签，行与行之间才不会叠在一起。
    row_h = max(250, max(body_height(run) for run in runs) + 62)
    width = 960
    nodes, edges, labels = [], [], []
    for idx, run in enumerate(runs):
        top = 30 + idx * row_h
        results = run["results"] or [None]

        # 结果版本（左列）
        result_nodes = []
        for j, r in enumerate(results):
            y = top + j * 76
            title = ("结果 V%s" % r["version_no"]) if r else "结果版本"
            sub = (r["file_name"] if r else "未登记结果")
            nodes.append({
                "kind": "result", "x": 20, "y": y, "w": 230, "h": 62,
                "title": title, "lines": [_fit(sub, 32),
                                          (r["figure_no"] if r and r["figure_no"] and not r.get("refs") else "")],
            })
            result_nodes.append((20, y, 230, 62))

        mid_y = top + (len(results) * 76) / 2 - 36
        nodes.append({
            "kind": "run", "x": 330, "y": mid_y, "w": 190, "h": 82,
            "title": "第 %s 次运行" % run["run_no"],
            "lines": [
                "%s → %s" % (str(run["started_at"] or "")[5:16], str(run["ended_at"] or "")[5:16]),
                run["run_status"],
            ],
        })
        for (rx, ry, rw, rh) in result_nodes:
            edges.append((rx + rw, ry + rh / 2, 330, mid_y + 41))

        # 实际使用版本（右列）
        versions = run.get("versions") or []
        for j, v in enumerate(versions):
            vy = top + j * 54
            nodes.append({
                "kind": "version", "x": 590, "y": vy, "w": 250, "h": 46,
                "title": "%s V%s" % (v["kind"], v["version_no"]),
                "lines": [_fit(v["file_name"], 36)],
            })
            edges.append((520, mid_y + 41, 590, vy + 23))

        # 参数、环境：标签从横坐标 330 排到画布右边界 960，前缀占 6 个单位，正文限 86 个单位
        base = top + body_height(run)
        labels.append({
            "x": 330, "y": base + 16,
            "text": "参数：" + _fit(run["params_text"] or "—", 86),
        })
        labels.append({
            "x": 330, "y": base + 34,
            "text": "环境：" + _fit(run["env_text"] or "—", 86),
        })

    height = 30 + len(runs) * row_h
    return {"width": width, "height": height, "nodes": nodes, "edges": edges, "labels": labels}
