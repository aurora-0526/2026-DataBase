# -*- coding: utf-8 -*-
"""异常场景测试：对应任务书第七节「异常与并发场景」的 8 条预期结果
（并发相关单列在 test_concurrency.py）。
"""
from common import Checker, all_rows, execute_sql, login, one

BATCH = 2
PAPER = 1


def run():
    c = Checker("异常场景")
    admin = login("wangjianguo")
    owner = login("lisiyuan")
    data_user = login("liuyang")

    # ---------------------------------------------------------------- 1
    c.ok("前置：批次 2 为 3/4 待确认",
         one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))["status"] == "PENDING_AUTHORS")
    st, body = owner.post("/batches/%d/submit" % BATCH)
    c.contains("异常1 未全员确认时提交被拒", body, "当前状态不可提交")
    st, body = admin.post("/batches/%d/accept" % BATCH)
    c.contains("异常1 未提交时受理被拒", body, "不在待受理状态")
    st, body = admin.post("/batches/%d/pass" % BATCH)
    c.contains("异常1 未受理时通过被拒", body, "未处于审核中")
    c.ok("异常1 被拒后未产生审核记录",
         one("SELECT COUNT(*) AS n FROM review WHERE batch_id=%s", (BATCH,))["n"] == 0)

    # ---------------------------------------------------------------- 2
    empty_paper = execute_sql(
        """INSERT INTO paper (institute_id, owner_person_id, title, public_level)
           VALUES (1, 1, '空作者名单测试论文', 'INSTITUTE')""")
    empty_batch = execute_sql(
        """INSERT INTO batch (paper_id, round_no, status, initiator_person_id, snap_author_count)
           VALUES (%s, 1, 'READY_TO_SUBMIT', 1, 0)""", (empty_paper,))
    st, body = owner.post("/batches/%d/submit" % empty_batch)
    c.contains("异常2 空作者名单不能通过提交校验", body, "作者名单为空")
    c.eq("异常2 空批次状态未被改变",
         one("SELECT status FROM batch WHERE batch_id=%s", (empty_batch,))["status"], "READY_TO_SUBMIT")

    # ---------------------------------------------------------------- 3
    before = all_rows("SELECT version_id FROM batch_material WHERE batch_id=%s ORDER BY version_id",
                      (BATCH,))
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % PAPER,
        {"material_id": "3", "change_note": "新增代码版本用于验证快照不变"},
        {"file": ("segmentation-code_V2.zip", b"PK\x03\x04 v2")})
    c.contains("异常3 材料库新增版本", body, "已上传新版本")
    after = all_rows("SELECT version_id FROM batch_material WHERE batch_id=%s ORDER BY version_id",
                     (BATCH,))
    c.eq("异常3 已冻结批次的材料清单不变", after, before)
    c.ok("异常3 新材料版本未自动进入旧批次",
         one("SELECT COUNT(*) AS n FROM batch_material WHERE batch_id=%s AND version_id=%s",
             (BATCH, one("""SELECT MAX(version_id) AS v FROM material_version WHERE material_id=3""")["v"]))["n"] == 0)

    st, body = owner.post("/papers/%d/authors" % PAPER, [
        ("person_id", "1"), ("person_id", "2"), ("person_id", "3"),
        ("person_id", "4"), ("person_id", "5"),
        ("author_order", "1"), ("author_order", "2"), ("author_order", "3"),
        ("author_order", "4"), ("author_order", "5"),
        ("corresponding", "1"),
    ])
    c.contains("异常3 作者名单变更提示需新批次生效", body, "当前批次快照不受影响")
    c.eq("异常3 旧批次作者快照仍为 4 人",
         one("SELECT COUNT(*) AS n FROM batch_author WHERE batch_id=%s", (BATCH,))["n"], 4)

    # ---------------------------------------------------------------- 4
    st, body = data_user.post("/batches/%d/confirm" % BATCH)
    c.contains("异常4 非本批次作者不能确认（防代替确认）", body, "你不是本批次作者")
    st, body = admin.get("/batches/%d/confirm" % BATCH)
    c.status("异常4 管理员可查看但不能代确认", st)
    c.ok("异常4 非作者确认未写入任何记录",
         one("SELECT COUNT(*) AS n FROM confirmation WHERE batch_id=%s AND person_id=6", (BATCH,))["n"] == 0)

    # ---------------------------------------------------------------- 5
    st, body = data_user.get("/download/10")
    c.status("异常5 外所材料下载被拒", st, 403)
    st, body = admin.get("/papers/2")
    c.status("异常5 跨所查看论文被拒", st, 403)
    st, body = admin.get("/batches/3/review")
    c.status("异常5 跨所审核批次被拒", st, 403)
    st, body = admin.get("/board?status=PENDING_AUTHORS")
    c.ok("异常5 看板不显示外所批次", "跨机构科研数据可信共享机制研究" not in body)

    # ---------------------------------------------------------------- 6
    author_client = login("zhaoyiming")
    author_client.post("/batches/%d/confirm" % BATCH)
    author_client.post("/batches/%d/confirm" % BATCH)
    c.eq("异常6 重复确认只保留一条有效记录",
         one("SELECT COUNT(*) AS n FROM confirmation WHERE batch_id=%s AND person_id=4", (BATCH,))["n"], 1)
    c.eq("异常6 重复确认不产生重复确认人数",
         one("""SELECT COUNT(*) AS n FROM confirmation
                WHERE batch_id=%s AND status='CONFIRMED'""", (BATCH,))["n"], 4)

    owner.post("/batches/%d/submit" % BATCH)
    st, body = owner.post("/batches/%d/submit" % BATCH)
    c.contains("异常6 重复提交被拒", body, "当前状态不可提交")
    c.eq("异常6 只产生一条审核记录",
         one("SELECT COUNT(*) AS n FROM review WHERE batch_id=%s", (BATCH,))["n"], 1)

    # ---------------------------------------------------------------- 7 事务回滚
    # 构造一个“通过归档时会撞档案编号”的批次：预置同号档案，使归档插入违反唯一约束
    rollback_batch = execute_sql(
        """INSERT INTO batch (paper_id, round_no, status, initiator_person_id, snap_author_count)
           VALUES (3, 1, 'IN_REVIEW', 1, 1)""")
    execute_sql("""INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding,
                                           author_type, affiliation)
                   VALUES (%s, 1, 1, 1, 'INTERNAL', '智能计算研究所')""", (rollback_batch,))
    execute_sql("""INSERT INTO confirmation (batch_id, person_id, status, confirmed_at)
                   VALUES (%s, 1, 'CONFIRMED', NOW())""", (rollback_batch,))
    execute_sql("""INSERT INTO review (batch_id, reviewer_person_id, submitted_at, accepted_at)
                   VALUES (%s, 5, NOW(), NOW())""", (rollback_batch,))
    archive_no = one("SELECT CONCAT('DA-', YEAR(NOW()), '-', LPAD(%s, 4, '0')) AS no",
                     (rollback_batch,))["no"]
    decoy = execute_sql("""INSERT INTO archive (batch_id, paper_id, archive_no, archived_by)
                           VALUES (1, 1, %s, 5)""", (archive_no,))

    st, body = admin.post("/batches/%d/pass" % rollback_batch)
    c.contains("异常7 归档失败时返回错误提示", body, "操作失败")
    c.eq("异常7 失败后批次仍为审核中",
         one("SELECT status FROM batch WHERE batch_id=%s", (rollback_batch,))["status"], "IN_REVIEW")
    c.ok("异常7 审核结论被回滚（未留下 PASS 记录）",
         one("SELECT decision FROM review WHERE batch_id=%s", (rollback_batch,))["decision"] is None)
    c.eq("异常7 未留下半条归档记录",
         one("SELECT COUNT(*) AS n FROM archive WHERE batch_id=%s", (rollback_batch,))["n"], 0)

    execute_sql("DELETE FROM archive WHERE archive_id=%s", (decoy,))

    # ---------------------------------------------------------------- 8
    # 数据使用者仅有版本 3 的授权，尝试下载其他受限版本
    st, body = data_user.get("/download/4")
    c.status("异常8 获批某版本后下载其他版本被拒", st, 403)
    st, body = data_user.get("/download/3")
    c.status("异常8 已授权版本仍可下载", st, 200)

    return c.rows
