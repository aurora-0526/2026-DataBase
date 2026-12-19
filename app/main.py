# -*- coding: utf-8 -*-
"""个人待办与首页入口。"""

from flask import Blueprint, g, render_template

from .access import is_admin as _is_admin
from .db import query
from .security import login_required

bp = Blueprint("main", __name__)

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
