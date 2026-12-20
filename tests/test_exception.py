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
    # 沿用上一步已通过完整性校验的批次，真实受理后再触发归档冲突。
    rollback_batch = BATCH
    admin.post("/batches/%d/accept" % BATCH)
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

    # ---------------------------------------------------------------- 补充：第三部分流程
    # 异议：批次 3 属第二研究所，周敏已确认、吴迪未确认；用于验证名单外拒绝、理由校验、
    # 本轮结束、历史日志以及 open_key 释放。
    sunli = login("sunli")
    wudi = login("wudi")
    zhoumin = login("zhoumin")
    c.ok("补充异议 前置：批次 3 为待确认且吴迪尚未确认",
         one("SELECT status FROM batch WHERE batch_id=3")["status"] == "PENDING_AUTHORS"
         and one("SELECT COUNT(*) AS n FROM confirmation WHERE batch_id=3 AND person_id=9")["n"] == 0)

    st, body = sunli.post("/batches/3/dispute", {"reason": "管理员不能代作者提出异议"})
    c.contains("补充异议 非本批次作者不能提出异议", body, "你不是本批次作者，不能提出异议")

    st, body = wudi.post("/batches/3/dispute", {"reason": "有异议"})
    c.contains("补充异议 理由不足 4 个字被拒", body, "请至少填写 4 个字的异议理由")

    dispute_reason = "关键数据版本与论文结果不一致，请核对"
    st, body = wudi.post("/batches/3/dispute", {"reason": dispute_reason})
    c.contains("补充异议 提交成功并结束本轮", body, "异议已提交，本轮汇交结束")
    batch3 = one("SELECT * FROM batch WHERE batch_id=3")
    c.eq("补充异议 批次状态为存在异议", batch3["status"], "DISPUTED")
    c.ok("补充异议 记录结束时间、结束人与原因",
         batch3["ended_at"] is not None and batch3["ended_by"] == 9
         and batch3["end_reason"] == dispute_reason,
         expected="ended_at 非空、ended_by=9、原因一致")
    c.eq("补充异议 旧批次 open_key 释放", batch3["open_key"], None)
    c.eq("补充异议 吴迪确认状态、理由与确认时间",
         one("SELECT status, comment, confirmed_at FROM confirmation WHERE batch_id=3 AND person_id=9"),
         {"status": "DISPUTED", "comment": dispute_reason, "confirmed_at": None})
    c.eq("补充异议 确认日志保留异议操作",
         one("""SELECT COUNT(*) AS n FROM confirmation_log
                WHERE batch_id=3 AND person_id=9 AND action='DISPUTE'""")["n"], 1)
    dispute_conf = one("SELECT confirmation_id FROM confirmation WHERE batch_id=3 AND person_id=9")
    c.eq("补充异议 确认插入触发操作日志",
         one("""SELECT COUNT(*) AS n FROM operation_log
                WHERE object_type='CONFIRMATION' AND object_id=%s AND action='DISPUTED'""",
             (dispute_conf["confirmation_id"],))["n"], 1)

    # 整体撤回：批次 3 已因异议结束，论文 2 可以重建新批次。直接预置批次，避免依赖演示库顺序。
    def new_paper2_batch(status):
        round_no = one("SELECT COALESCE(MAX(round_no),0)+1 AS n FROM batch WHERE paper_id=2")["n"]
        bid = execute_sql(
            """INSERT INTO batch (paper_id, round_no, status, initiator_person_id, initiated_at,
                                  snap_title, snap_public_level, snap_author_count)
               VALUES (2, %s, %s, 8, NOW(), '跨机构科研数据可信共享机制研究', 'PROJECT', 2)""",
            (round_no, status))
        execute_sql(
            """INSERT INTO batch_author (batch_id, person_id, author_order, is_corresponding,
                                         author_type, affiliation)
               VALUES (%s, 8, 1, 1, 'INTERNAL', '数据科学研究所'),
                      (%s, 9, 2, 0, 'INTERNAL', '数据科学研究所')""",
            (bid, bid))
        return bid

    withdraw_batch = new_paper2_batch("PENDING_AUTHORS")
    st, body = wudi.post("/batches/%d/withdraw" % withdraw_batch, {"reason": "非负责人不能整体撤回"})
    c.contains("补充撤回 非负责人不能整体撤回", body, "仅论文负责人可以整体撤回")
    st, body = zhoumin.post("/batches/%d/withdraw" % withdraw_batch, {"reason": "撤回"})
    c.contains("补充撤回 理由不足 4 个字被拒", body, "请至少填写 4 个字的撤回原因")
    withdraw_reason = "作者名单与实验版本需要调整，本轮先撤回"
    st, body = zhoumin.post("/batches/%d/withdraw" % withdraw_batch, {"reason": withdraw_reason})
    c.contains("补充撤回 待确认状态整体撤回成功", body, "已整体撤回，本轮结束")
    row = one("SELECT * FROM batch WHERE batch_id=%s", (withdraw_batch,))
    c.eq("补充撤回 批次状态为已撤回", row["status"], "WITHDRAWN")
    c.ok("补充撤回 记录结束时间、操作人与原因",
         row["ended_at"] is not None and row["ended_by"] == 8
         and row["end_reason"] == withdraw_reason,
         expected="ended_at 非空、ended_by=8、原因一致")
    c.eq("补充撤回 结束后释放 open_key", row["open_key"], None)

    review_batch = new_paper2_batch("PENDING_REVIEW")
    execute_sql("INSERT INTO review (batch_id, submitted_at) VALUES (%s, NOW())", (review_batch,))
    st, body = zhoumin.post("/batches/%d/withdraw" % review_batch, {"reason": "提交后受理前整体撤回"})
    c.contains("补充撤回 待管理员审核状态可整体撤回", body, "已整体撤回，本轮结束")
    c.eq("补充撤回 待审核批次撤回后状态为已撤回",
         one("SELECT status FROM batch WHERE batch_id=%s", (review_batch,))["status"], "WITHDRAWN")

    in_review_batch = new_paper2_batch("IN_REVIEW")
    execute_sql("""INSERT INTO review (batch_id, submitted_at, accepted_at, reviewer_person_id)
                   VALUES (%s, NOW(), NOW(), 7)""", (in_review_batch,))
    st, body = zhoumin.post("/batches/%d/withdraw" % in_review_batch,
                            {"reason": "进入审核中后仍尝试整体撤回"})
    c.contains("补充撤回 审核中不可整体撤回", body, "当前状态不可整体撤回")
    row = one("SELECT * FROM batch WHERE batch_id=%s", (in_review_batch,))
    c.ok("补充撤回 被拒后批次仍为审核中且未结束",
         row["status"] == "IN_REVIEW" and row["ended_at"] is None,
         expected="IN_REVIEW 且 ended_at 为空")

    return c.rows
