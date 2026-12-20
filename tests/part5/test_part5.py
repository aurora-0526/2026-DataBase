# -*- coding: utf-8 -*-
"""第五部分补充自动化测试：共享授权的缺陷回归与已登记缺口。"""
import os
import re

import common
from common import Checker, login, one


def run():
    c = Checker("第五部分补充测试")
    owner, admin, outsider, reader = map(login, ("lisiyuan", "wangjianguo", "sunli", "liuyang"))
    c.ok("前置：负责人、本所管理员、外所管理员、数据使用者均可登录", all([owner, admin, outsider, reader]))

    # ---------------------------------------------------------------- 共享申请的输入边界
    before = one("SELECT COUNT(*) AS n FROM access_request")["n"]
    st, body = reader.post("/sharing/apply", [
        ("version_ids", "4"), ("version_ids", "4"), ("reason", "重复提交同一个材料版本")])
    request_id = one("SELECT MAX(request_id) AS id FROM access_request")["id"]
    c.status("申请里重复出现同一版本号时不再返回 500", st)
    c.contains("重复版本号的申请仍提交成功", body, "申请已提交")
    c.eq("重复的版本号只登记一条明细",
         one("SELECT COUNT(*) AS n FROM access_request_item WHERE request_id=%s", (request_id,))["n"], 1)
    c.eq("没有留下缺少明细的申请",
         one("""SELECT COUNT(*) AS n FROM access_request ar
                WHERE NOT EXISTS (SELECT 1 FROM access_request_item ari
                                  WHERE ari.request_id = ar.request_id)""")["n"], 0)

    st, body = reader.post("/sharing/apply", {"version_ids": "5", "reason": "长" * 501})
    c.status("申请理由超过 500 字时不再返回 500", st)
    c.contains("超长申请理由给出明确提示", body, "申请理由不能超过 500 个字")
    c.eq("超长申请理由未写入数据库",
         one("SELECT COUNT(*) AS n FROM access_request")["n"], before + 1)

    st, body = admin.post("/sharing/%d/reject" % request_id, {"comment": "驳" * 501})
    c.status("驳回理由超过 500 字时不再返回 500", st)
    c.contains("超长驳回理由给出明确提示", body, "驳回理由不能超过 500 个字")
    c.eq("超长驳回理由未改变申请状态",
         one("SELECT status FROM access_request WHERE request_id=%s", (request_id,))["status"], "PENDING")

    for days in ("0", "abc"):
        st, body = admin.post("/sharing/%d/approve" % request_id, {"days": days})
        c.contains("有效期填 %r 时被拒绝，不按 30 天批准" % days, body, "授权有效期需在 1 到 365 天之间")
        c.eq("有效期填 %r 时申请仍待审批" % days,
             one("SELECT status FROM access_request WHERE request_id=%s", (request_id,))["status"], "PENDING")
    c.eq("被拒绝的批准没有留下获准明细",
         one("SELECT COUNT(*) AS n FROM access_request_item WHERE request_id=%s AND granted=1",
             (request_id,))["n"], 0)

    st, body = admin.post("/sharing/%d/approve" % request_id, {"days": "7"})
    c.contains("管理员批准申请", body, "已批准")
    valid_until = one("SELECT valid_until FROM access_request_item WHERE request_id=%s",
                      (request_id,))["valid_until"]
    c.contains("批准提示的到期日取自数据库实际写入的有效期", body, str(valid_until))
    c.contains("同一申请不能批准两次",
               admin.post("/sharing/%d/approve" % request_id, {"days": "7"})[1], "申请不存在或已处理")
    c.eq("同一申请只留下一条批准审计记录",
         one("""SELECT COUNT(*) AS n FROM operation_log
                WHERE object_type='ACCESS_REQUEST' AND object_id=%s AND action='APPROVE'""",
             (request_id,))["n"], 1)
    c.status("获批版本可以下载", reader.get("/download/4")[0], 200)

    # ---------------------------------------------------------------- 驳回共享申请
    st, body = reader.post("/sharing/2/reject", {"comment": "申请人自己驳回自己的申请"})
    c.contains("非管理员不能驳回共享申请", body, "仅研究所管理员可以审批共享申请")
    st, body = outsider.post("/sharing/2/reject", {"comment": "外所管理员处理本所申请"})
    c.contains("外所管理员不能驳回本所申请", body, "申请不存在或已处理")
    st, body = admin.post("/sharing/2/reject", {"comment": "太短"})
    c.contains("驳回理由不足 4 个字被拒", body, "请至少填写 4 个字的驳回理由")
    c.eq("前三次尝试后申请仍待审批",
         one("SELECT status FROM access_request WHERE request_id=2")["status"], "PENDING")

    st, body = admin.post("/sharing/2/reject", {"comment": "理由不充分，请补充复现步骤"})
    c.contains("管理员驳回申请", body, "已驳回该申请")
    row = one("SELECT status, reviewer_person_id, reviewed_at, comment FROM access_request WHERE request_id=2")
    c.eq("驳回后状态为已驳回", row["status"], "REJECTED")
    c.ok("驳回记录了审批人、时间与理由",
         row["reviewer_person_id"] == 5 and row["reviewed_at"] is not None
         and row["comment"] == "理由不充分，请补充复现步骤")
    c.eq("驳回写入审计日志",
         one("""SELECT COUNT(*) AS n FROM operation_log
                WHERE object_type='ACCESS_REQUEST' AND object_id=2 AND action='REJECT'""")["n"], 1)
    c.contains("申请人能看到驳回理由", reader.get("/sharing")[1], "理由不充分，请补充复现步骤")
    c.status("被驳回的版本仍不能下载", reader.get("/download/5")[0], 403)
    c.contains("已驳回的申请不能再批准",
               admin.post("/sharing/2/approve", {"days": "7"})[1], "申请不存在或已处理")
    c.eq("已驳回的申请没有获准明细",
         one("SELECT COUNT(*) AS n FROM access_request_item WHERE request_id=2 AND granted=1")["n"], 0)

    # ---------------------------------------------------------------- 授权下载次数的统计口径
    def granted_downloads():
        row = re.search(r"申请 #1<(.*?)</tr>", admin.get("/sharing")[1], re.S).group(1)
        return int(re.search(r"(\d+) 次", row).group(1))

    c.eq("演示数据中代码 V1 的授权已下载 2 次", granted_downloads(), 2)
    owner.get("/download/3")
    owner.get("/download/3")
    c.eq("负责人凭公开范围下载，不计入数据使用者的授权下载次数", granted_downloads(), 2)
    reader.get("/download/3")
    c.eq("数据使用者凭授权下载后累计下载加一", granted_downloads(), 3)

    # ---------------------------------------------------------------- 文件本体缺失
    path = os.path.join(common.ENV["upload_dir"], "rawdata_medical_image_V1.zip")
    os.rename(path, path + ".moved")
    try:
        st, body = owner.get("/download/4")
    finally:
        os.rename(path + ".moved", path)
    c.status("文件本体缺失时下载返回 404 而不是 403", st, 404)
    c.contains("文件缺失的提示说明原因", body, "文件本体不在本地存储目录中")
    c.status("文件恢复后可以下载", owner.get("/download/4")[0], 200)

    return c.rows
