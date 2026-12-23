# -*- coding: utf-8 -*-
"""主流程测试：对应任务书第七节「演示数据与主流程」的 6 个步骤。

前置：数据库已重置为演示初始状态（批次 2 处于 3/4 待确认）。
"""
import re

from common import (Checker, all_rows, login, one)

BATCH = 2
PAPER = 1


def run():
    c = Checker("主流程")

    # ---------------------------------------------------------------- 步骤 1
    admin = login("wangjianguo")
    owner = login("lisiyuan")
    author = login("zhaoyiming")
    other_author = login("zhangmin")
    data_user = login("liuyang")
    c.ok("步骤1 管理员/负责人/作者/数据使用者均可登录",
         all([admin, owner, author, other_author, data_user]))

    paper = one("SELECT * FROM paper WHERE paper_id = %s", (PAPER,))
    authors = all_rows("SELECT * FROM paper_author WHERE paper_id = %s ORDER BY author_order", (PAPER,))
    versions = all_rows("""SELECT mv.*, m.material_type FROM material_version mv
                           JOIN material m ON m.material_id = mv.material_id
                           WHERE m.paper_id = %s""", (PAPER,))
    c.eq("步骤1 演示论文有 4 位作者（3 内部 + 1 外部）", len(authors), 4)
    c.eq("步骤1 外部作者 1 人",
         len([a for a in authors if a["person_id"] == 4]), 1)
    c.ok("步骤1 论文含论文稿/代码/数据/配置/日志/结果 6 类材料版本", len(versions) >= 6, actual=len(versions))
    run_row = one("SELECT * FROM experiment_run WHERE run_id = 1")
    c.ok("步骤1 已登记实验运行并绑定代码/数据版本",
         run_row and run_row["code_version_id"] and run_row["data_version_id"])

    # ---------------------------------------------------------------- 步骤 2
    batch = one("SELECT * FROM batch WHERE batch_id = %s", (BATCH,))
    total = one("SELECT COUNT(*) AS n FROM batch_author WHERE batch_id = %s", (BATCH,))["n"]
    confirmed = one("""SELECT COUNT(*) AS n FROM confirmation
                       WHERE batch_id = %s AND status = 'CONFIRMED'""", (BATCH,))["n"]
    c.eq("步骤2 批次 2 状态为待共同作者确认", batch["status"], "PENDING_AUTHORS")
    c.eq("步骤2 确认进度为 3/4", (confirmed, total), (3, 4))

    st, body = owner.post("/batches/%d/submit" % BATCH)
    c.status("步骤2 未全员确认时负责人提交被拒", st)
    c.contains("步骤2 拒绝原因：未达可提交状态", body, "当前状态不可提交")

    st, body = admin.post("/batches/%d/accept" % BATCH)
    c.status("步骤2 未提交时管理员受理被拒", st)
    c.contains("步骤2 拒绝原因：不在待受理状态", body, "不在待受理状态")

    st, body = admin.post("/batches/%d/pass" % BATCH)
    c.contains("步骤2 未受理时管理员通过被拒", body, "未处于审核中")

    # ---------------------------------------------------------------- 步骤 3
    st, body = author.post("/batches/%d/confirm" % BATCH)
    c.status("步骤3 最后一位作者确认", st)
    c.contains("步骤3 确认成功提示", body, "已确认本批次冻结内容")
    batch = one("SELECT * FROM batch WHERE batch_id = %s", (BATCH,))
    c.eq("步骤3 批次进入确认完成待提交", batch["status"], "READY_TO_SUBMIT")

    st, body = owner.post("/batches/%d/submit" % BATCH)
    c.contains("步骤3 负责人提交审核", body, "已提交审核")
    c.eq("步骤3 批次进入待管理员审核",
         one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))["status"], "PENDING_REVIEW")

    st, body = admin.post("/batches/%d/accept" % BATCH)
    c.contains("步骤3 管理员受理", body, "已受理")
    c.eq("步骤3 批次进入审核中",
         one("SELECT status FROM batch WHERE batch_id=%s", (BATCH,))["status"], "IN_REVIEW")
    st, body = owner.get("/batches/%d" % BATCH)
    c.ok("步骤3 批次详情显示受理人姓名",
         st == 200 and "受理人" in body and "王建国" in body,
         expected="受理人显示王建国", actual="受理人未显示姓名")

    # ---------------------------------------------------------------- 步骤 4
    old_snapshot = all_rows("SELECT version_id FROM batch_material WHERE batch_id = %s ORDER BY version_id",
                            (BATCH,))
    st, body = admin.post("/batches/%d/return" % BATCH,
                          {"comment": "运行环境说明缺少关键软件版本，请补充 CUDA 与 PyTorch 版本"})
    c.contains("步骤4 管理员退回并填写意见", body, "已退回修改")
    batch = one("SELECT * FROM batch WHERE batch_id = %s", (BATCH,))
    c.eq("步骤4 批次状态为退回修改", batch["status"], "RETURNED")
    c.ok("步骤4 批次已记录结束时间", batch["ended_at"] is not None)
    st, body = owner.get("/batches/%d" % BATCH)
    c.ok("步骤4 批次详情显示结论人姓名",
         st == 200 and "结论人" in body and "王建国" in body,
         expected="结论人显示王建国", actual="结论人未显示姓名")

    paper_status = one("SELECT submission_status FROM paper WHERE paper_id = %s", (PAPER,))["submission_status"]
    c.eq("步骤4 论文本身不因退回而改变投稿状态", paper_status, "UNDER_REVIEW")

    st, body = owner.post("/papers/%d/new-batch" % PAPER, {
        "paper_version_id": 2, "result_id": 1, "env_1": "RTX 4090 / Ubuntu 22.04 / CUDA 12.1 / PyTorch 2.3.0"
    })
    c.status("步骤4 负责人补充后创建新批次", st)
    new_batch = one("SELECT * FROM batch WHERE paper_id=%s AND open_key IS NOT NULL", (PAPER,))
    c.ok("步骤4 新批次已创建且为第 3 轮", new_batch and new_batch["round_no"] == 3,
         actual=new_batch["round_no"] if new_batch else None)
    c.eq("步骤4 新批次回到待共同作者确认", new_batch["status"], "PENDING_AUTHORS")

    snapshot_after = all_rows("SELECT version_id FROM batch_material WHERE batch_id = %s ORDER BY version_id",
                              (BATCH,))
    c.eq("步骤4 旧批次材料快照保持不变", snapshot_after, old_snapshot)

    # ---------------------------------------------------------------- 步骤 5
    new_id = new_batch["batch_id"]
    c.contains("新批次展示补全的环境", body, "CUDA 12.1")
    c.ok("旧批次保留原始说明", "CUDA 12.1" not in owner.get("/batches/2/confirm")[1])
    c.eq("选择结果时保留实际数据版本",
         one("SELECT version_id FROM batch_material WHERE batch_id=%s AND material_type_snap='RAW_DATA'",
             (new_id,))["version_id"], 4)
    for account, name in (("lisiyuan", "负责人"), ("zhangmin", "张敏"),
                          ("chenhao", "陈浩"), ("zhaoyiming", "赵一鸣")):
        client = login(account)
        st, body = client.post("/batches/%d/confirm" % new_id)
        c.contains("步骤5 %s 在第二批次重新确认" % name, body, "已确认本批次冻结内容")

    c.eq("步骤5 第二批次全员确认",
         one("SELECT status FROM batch WHERE batch_id=%s", (new_id,))["status"], "READY_TO_SUBMIT")

    st, body = owner.post("/batches/%d/submit" % new_id)
    c.contains("步骤5 负责人再次提交", body, "已提交审核")
    st, body = admin.post("/batches/%d/accept" % new_id)
    c.contains("步骤5 管理员再次受理", body, "已受理")
    st, body = admin.post("/batches/%d/pass" % new_id)
    c.contains("步骤5 管理员审核通过并归档", body, "已生成档案")

    c.eq("步骤5 第二批次状态为已归档",
         one("SELECT status FROM batch WHERE batch_id=%s", (new_id,))["status"], "ARCHIVED")
    archive = one("SELECT * FROM archive WHERE batch_id = %s", (new_id,))
    c.ok("步骤5 归档记录已生成", archive is not None)
    c.eq("步骤5 论文当前档案指向本次归档",
         one("SELECT current_archive_id FROM paper WHERE paper_id=%s", (PAPER,))["current_archive_id"],
         archive["archive_id"] if archive else None)

    st, body = admin.get("/batches/%d/confirm" % BATCH)
    c.status("步骤5 旧批次仍可查询", st)
    c.contains("步骤5 旧批次显示退回状态", body, "退回修改")
    c.ok("步骤5 旧批次仍显示当时的冻结材料",
         all(str(v["version_id"]) in body for v in old_snapshot) if old_snapshot else False)

    # ---------------------------------------------------------------- 步骤 6
    # 演示数据里刘洋对原始数据 V2 已有一条待审批的申请（申请 #2）；同一版本不能重复申请，
    # 先由管理员驳回这条遗留申请，再完整走一遍申请、审批、下载、撤销。
    admin.post("/sharing/2/reject", {"comment": "演示前先处理遗留的待审批申请"})
    st, body = data_user.post("/sharing/apply", {"version_ids": "5",
                                                 "reason": "复现论文图 3 需要标注修正后的原始数据"})
    c.contains("步骤6 数据使用者申请未公开的数据版本", body, "申请已提交")
    request_row = one("""SELECT * FROM access_request
                         WHERE applicant_person_id = 6 AND status = 'PENDING'
                         ORDER BY request_id DESC LIMIT 1""")
    c.ok("步骤6 申请进入待审批", request_row is not None)
    request_id = request_row["request_id"] if request_row else None

    st, body = data_user.get("/download/5")
    c.status("步骤6 审批前不能下载未授权版本", st, 403)

    st, body = admin.post("/sharing/%d/approve" % request_id, {"days": "30"})
    c.contains("步骤6 管理员批准并设置 30 天有效期", body, "已批准")

    st, body = data_user.get("/download/5")
    c.status("步骤6 批准后可下载授权版本", st, 200)
    c.ok("步骤6 下载内容为演示文件", len(body) > 0)

    st, body = data_user.get("/download/2")
    c.status("步骤6 过期授权版本仍不可下载", st, 403)
    st, body = data_user.get("/download/8")
    c.status("步骤6 已撤销授权版本仍不可下载", st, 403)
    st, body = data_user.get("/download/4")
    c.status("步骤6 未获授权的其他版本不可下载", st, 403)

    downloads = one("""SELECT COUNT(*) AS n FROM download_log
                       WHERE version_id = 5 AND person_id = 6""")
    c.ok("步骤6 下载写入下载日志", downloads["n"] >= 1, actual=downloads["n"])

    st, body = admin.get("/trace?paper_id=%d" % PAPER)
    c.status("步骤6 打开实验追溯页", st)
    c.contains("步骤6 追溯图显示结果版本", body, "结果 V")
    c.contains("步骤6 追溯显示运行时使用的代码版本", body, "代码 V1")
    c.contains("步骤6 追溯显示运行时使用的数据版本", body, "数据 V1")
    c.ok("步骤6 追溯不使用材料库最新版本（V2 不出现在链路中）",
         "rawdata_medical_image_V2" not in body)

    # 撤销后立即失效
    st, body = admin.post("/sharing/%d/revoke" % request_id)
    c.contains("步骤6 管理员撤销授权", body, "已撤销")
    st, body = data_user.get("/download/5")
    c.status("步骤6 撤销后不可再下载", st, 403)

    return c.rows
