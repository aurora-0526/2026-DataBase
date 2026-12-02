# -*- coding: utf-8 -*-
"""页面用到的常量与查询封装。"""

from .db import query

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

REQUEST_META = {
    "PENDING": ("待审批", "orange"),
    "APPROVED": ("已通过", "green"),
    "REJECTED": ("已驳回", "red"),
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


def list_papers(institute_id):
    return query(
        """
        SELECT p.*, o.name AS owner_name,
               b.batch_id, b.round_no, b.status AS batch_status, b.initiated_at, b.ended_at,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS author_total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed_cnt
        FROM paper p
        JOIN person o ON o.person_id = p.owner_person_id
        LEFT JOIN batch b ON b.open_key = p.paper_id
        WHERE p.institute_id = %s
        ORDER BY p.paper_id
        """,
        (institute_id,),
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
        SELECT b.*, p.title, p.paper_id, p.public_level, p.owner_person_id,
               r.submitted_at, r.accepted_at, r.decision, r.comment AS review_comment,
               r.reviewer_person_id, r.decided_at
        FROM batch b
        JOIN paper p ON p.paper_id = b.paper_id
        LEFT JOIN review r ON r.batch_id = b.batch_id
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


def materials(paper_id):
    return query(
        """
        SELECT m.material_id, m.material_type, m.name,
               mv.version_id, mv.version_no, mv.file_name, mv.sha256, mv.storage_key,
               mv.uploaded_at, up.name AS uploader_name
        FROM material m
        LEFT JOIN material_version mv ON mv.material_id = m.material_id
        LEFT JOIN person up ON up.person_id = mv.uploader_id
        WHERE m.paper_id = %s
        ORDER BY m.material_id, mv.version_no DESC
        """,
        (paper_id,),
    )


def experiment_of(paper_id):
    task = query(
        "SELECT * FROM experiment_task WHERE paper_id = %s ORDER BY task_id LIMIT 1",
        (paper_id,),
        one=True,
    )
    if not task:
        return None
    runs = query(
        """
        SELECT r.*, op.name AS operator_name
        FROM experiment_run r JOIN person op ON op.person_id = r.operator_person_id
        WHERE r.task_id = %s ORDER BY r.run_no
        """,
        (task["task_id"],),
    )
    for run in runs:
        run["versions"] = query(
            """
            SELECT '代码' AS kind, mv.version_no, mv.file_name
            FROM material_version mv WHERE mv.version_id = %s
            UNION ALL
            SELECT '数据', mv.version_no, mv.file_name
            FROM material_version mv WHERE mv.version_id = %s
            UNION ALL
            SELECT '配置', mv.version_no, mv.file_name
            FROM material_version mv WHERE mv.version_id = %s
            """,
            (run["code_version_id"], run["data_version_id"], run["config_version_id"]),
        )
        run["results"] = query(
            """
            SELECT er.*, mv.version_no, mv.file_name, mv.sha256
            FROM experiment_result er
            JOIN material_version mv ON mv.version_id = er.result_version_id
            WHERE er.run_id = %s
            """,
            (run["run_id"],),
        )
    return {"task": task, "runs": runs}
