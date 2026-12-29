# -*- coding: utf-8 -*-
"""第五部分补充自动化测试：实验追溯、共享授权与视图查询的缺陷回归和已登记缺口。"""
import os
import re

import pymysql

import common
from common import Checker, execute_sql, login, one


def _text_width(text, cjk, other):
    """估算 SVG 文本的显示宽度：全角字符明显宽于半角字符。"""
    return sum(cjk if ord(ch) > 0x2E7F else other for ch in text)


def _review_refused(batch_id, person_id):
    """绕过页面直接调用三个审核存储过程，返回是否都被数据库以业务错误（1644）拒绝。"""
    conn = common.db_connect()
    try:
        with conn.cursor() as cur:
            codes = []
            for name, args in (("sp_accept_batch", (batch_id, person_id)),
                               ("sp_pass_batch", (batch_id, person_id)),
                               ("sp_return_batch", (batch_id, person_id, "绕过页面直接退回"))):
                try:
                    cur.callproc(name, args)
                    codes.append(None)
                except pymysql.MySQLError as exc:
                    codes.append(exc.args[0])
        return codes == [1644, 1644, 1644]
    finally:
        conn.close()


# 论文列表改读汇交总览视图之前的查询，原样留在这里，作为与现行查询比对的基准。
LEGACY_PAPER_LIST_SQL = """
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


def _compare_paper_lists():
    """在全部筛选组合下，把现行的论文列表查询与原先的查询逐行逐字段比对。

    返回（比较次数, 是否全部相同, 第一处差异）。
    """
    from app import create_app, services

    def legacy(owner_id, author_id, batch_status, keyword):
        sql, args = LEGACY_PAPER_LIST_SQL, []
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
            args.extend(["%%%s%%" % keyword] * 2)
        sql += " ORDER BY p.paper_id"
        return services.query(sql, tuple(args))

    app = create_app({
        "DB_HOST": common.ENV["host"], "DB_PORT": common.ENV["port"],
        "DB_USER": common.ENV["user"], "DB_PASSWORD": common.ENV["password"],
        "DB_NAME": common.DB_NAME, "UPLOAD_DIR": common.ENV["upload_dir"],
    })
    compared, same, first_diff = 0, True, None
    with app.app_context():
        for owner_id in (None, 1, 5, 8):
            for author_id in (None, 1, 4, 6):
                for batch_status in (None, "NONE") + tuple(services.STATUS_META):
                    for keyword in (None, "分割"):
                        old = legacy(owner_id, author_id, batch_status, keyword)
                        new = services.list_papers(owner_id, author_id, batch_status, keyword)
                        compared += 1
                        if old != new and first_diff is None:
                            same, first_diff = False, (owner_id, author_id, batch_status, keyword, old[:1], new[:1])
    return compared, same, first_diff


def _labels_on_nodes(body):
    """返回追溯图里压在节点矩形上的参数/环境标签。"""
    rects = [(float(x), float(y), float(w), float(h)) for x, y, w, h in re.findall(
        r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"', body)]
    hits = []
    for x, y, text in re.findall(
            r'<text x="([\d.]+)" y="([\d.]+)" font-size="10.5"[^>]*>(.*?)</text>', body):
        x, y, right = float(x), float(y), float(x) + _text_width(text, 10.5, 5.6)
        if any(rx < right and x < rx + rw and y - 9 < ry + rh and y + 2 > ry
               for rx, ry, rw, rh in rects):
            hits.append(text[:24])
    return hits


def run():
    c = Checker("第五部分补充测试")
    owner, admin, outsider, reader = map(login, ("lisiyuan", "wangjianguo", "sunli", "liuyang"))
    c.ok("前置：负责人、本所管理员、外所管理员、数据使用者均可登录", all([owner, admin, outsider, reader]))

    # ---------------------------------------------------------------- 论文列表读取汇交总览视图
    # 论文列表的最近一轮批次与确认进度取自 v_handover_overview；与原查询在全部筛选组合下逐行逐字段比对
    compared, same, diff = _compare_paper_lists()
    c.ok("论文列表改读汇交总览视图后，在 %d 种筛选组合下与原查询逐行逐字段相同（演示数据）" % compared,
         same, actual=diff)

    page = reader.get("/sharing")[1]
    c.ok("申请表单用可勾选的清单选材料版本，不再靠多选下拉框",
         page.count('type="checkbox" name="version_ids"') >= 2 and "multiple" not in page)
    c.contains("审批框写明有效期输入框的含义", admin.get("/sharing")[1], "授权有效期")

    # ---------------------------------------------------------------- 能申请哪些材料
    # 可以申请的版本：未公开、本人按其他规则看不到、属于本所论文、没有有效授权也没有待审批的申请
    c.ok("刘洋的清单列出他看不到的未公开版本", all('value="%d"' % v in page for v in (1, 2, 4, 6, 7, 8)))
    c.ok("清单不列已公开的版本、已有有效授权的版本和已有待审批申请的版本",
         all('value="%d"' % v not in page for v in (3, 5, 11)))
    owner_page = owner.get("/sharing")[1]
    c.ok("负责人能看到本所全部未公开材料，清单为空并说明原因",
         'name="version_ids"' not in owner_page and "没有需要申请的材料版本" in owner_page)
    before_block = one("SELECT COUNT(*) AS n FROM access_request")["n"]
    for name, vid, why in (("已公开的版本", "11", "已公开或你已有访问权限"),
                           ("已有有效授权的版本", "3", "你已有有效授权"),
                           ("已有待审批申请的版本", "5", "已有待审批的申请"),
                           ("外所论文的版本", "9", "不属于本研究所的论文")):
        c.contains("绕过页面提交%s被拒绝" % name,
                   reader.post("/sharing/apply", {"version_ids": vid, "reason": "绕过页面提交的申请"})[1],
                   "申请未提交：版本 #%s %s" % (vid, why))
    c.eq("被拒绝的申请都没有写入", one("SELECT COUNT(*) AS n FROM access_request")["n"], before_block)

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

    # ---------------------------------------------------------------- 材料上传入口
    page = owner.get("/papers/1?tab=materials")[1]
    block = page[page.index('<summary class="card-head">'):page.index("</details>")]
    c.eq("上传区先选上传方式，两个单选项都提供", block.count('name="upload_mode"'), 2)
    c.ok("默认停在“新建材料”，新版本表单先隐藏",
         '<form id="upload-new" method="post"' in block and '<form id="upload-new" hidden' not in block
         and '<form id="upload-version" hidden method="post"' in block)
    c.eq("两种方式的说明是同一个字段，都限制 500 字", block.count('name="change_note" maxlength="500"'), 2)
    c.contains("说明字段统一叫“版本说明”并写明字数范围", block, "版本说明（2 至 500 个字）")
    c.ok("上传区不再出现“修改说明”的叫法", "修改说明" not in block)
    c.eq("两种方式的提交按钮同为蓝色主按钮", block.count('class="btn btn-primary btn-sm" type="submit"'), 2)

    versions = one("SELECT COUNT(*) AS n FROM material_version")["n"]
    st, body = owner.post_multipart("/papers/1/materials/upload",
                                    {"material_id": "6", "change_note": "短"},
                                    {"file": ("res_metrics_V2.csv", b"a,b\n1,2\n")})
    c.contains("新版本的说明不足 2 字时给出统一提示", body, "请填写 2 至 500 字的版本说明")
    c.ok("出错后上传区重新展开并停留在“新版本”方式",
         '<details class="card" open>' in body and '<form id="upload-new" hidden method="post"' in body
         and '<form id="upload-version" method="post"' in body)
    st, body = owner.post_multipart("/papers/1/materials/upload",
                                    {"material_type": "CODE", "name": "训练代码", "change_note": "短"},
                                    {"file": ("train.py", b"print(1)\n")})
    c.contains("新材料的说明不足 2 字时给出同一提示", body, "请填写 2 至 500 字的版本说明")
    c.ok("出错后停留在“新建材料”方式",
         '<details class="card" open>' in body and '<form id="upload-new" method="post"' in body
         and '<form id="upload-version" hidden method="post"' in body)
    c.eq("两次被拒的上传都没有写入版本", one("SELECT COUNT(*) AS n FROM material_version")["n"], versions)

    # 本所管理员只负责审核、人员与账号、审批共享，不再能上传材料或登记实验
    c.ok("本所管理员看不到上传入口", 'name="upload_mode"' not in admin.get("/papers/1?tab=materials")[1])
    c.status("本所管理员直接打开登记实验页被拒绝", admin.get("/papers/1/experiments/new")[0], 403)
    st, body = admin.post_multipart("/papers/1/materials/upload",
                                    {"material_id": "6", "change_note": "管理员不应能上传"},
                                    {"file": ("x.csv", b"a,b\n1,2\n")})
    c.status("本所管理员直接提交上传被拒绝", st, 403)
    c.eq("管理员的上传没有写入版本", one("SELECT COUNT(*) AS n FROM material_version")["n"], versions)

    # 作者名单由论文负责人维护，管理员不能改
    c.ok("管理员看不到“维护作者名单”入口", "维护作者名单" not in admin.get("/papers/1?tab=authors")[1])
    author_rows = one("SELECT COUNT(*) AS n FROM paper_author WHERE paper_id=1")["n"]
    st, body = admin.post("/papers/1/authors", [("person_id", "1"), ("author_order", "1")])
    c.contains("管理员直接提交作者名单被拒绝", body, "你没有维护该论文作者名单的权限")
    c.eq("作者名单没有变化", one("SELECT COUNT(*) AS n FROM paper_author WHERE paper_id=1")["n"], author_rows)

    # 管理员只审核已冻结的内容：材料版本只看得到、下载得到冻结进批次的（含已结束的历史批次）
    page = admin.get("/papers/1?tab=materials")[1]
    c.contains("管理员看得到冻结进批次的材料", page, "rawdata_medical_image_V1.zip")
    c.ok("管理员看不到没有冻结进批次的工作材料", "rawdata_medical_image_V2.zip" not in page)
    c.status("管理员下载冻结进批次的版本", admin.get("/download/4")[0], 200)
    c.status("管理员下载没有冻结进批次的版本被拒绝", admin.get("/download/5")[0], 403)
    c.status("负责人下载没有冻结进批次的版本不受影响", owner.get("/download/5")[0], 200)

    # ---------------------------------------------------------------- 实验登记与追溯
    c.status("追溯页访问不存在的论文返回 404", owner.get("/trace?paper_id=999")[0], 404)
    c.eq("演示数据的追溯图中标签不压住节点", _labels_on_nodes(owner.get("/trace?paper_id=1")[1]), [])

    long_name = "面向多模态医学影像的弱监督分割方法研究消融实验结果指标汇总表_V2.csv"
    st, body = owner.post_multipart(
        "/papers/1/materials/upload",
        {"material_id": "6", "change_note": "长文件名的结果版本"}, {"file": (long_name, b"a,b\n1,2\n")})
    c.contains("上传长文件名的结果版本", body, "已上传新版本")
    result_version = one("SELECT MAX(version_id) AS v FROM material_version")["v"]

    st, body = owner.post("/papers/1/experiments/new", {
        "task_id": "1", "code_version_id": "3", "data_version_id": "5", "config_version_id": "6",
        "log_version_id": "7", "params_text": "seed=2026, " + "很长的参数说明" * 12,
        "hw_env": "NVIDIA RTX 4090 / Intel Xeon 8358 / 128 GB 内存 / " * 6,
        "sw_env": "Ubuntu 22.04 / CUDA 12.1 / PyTorch 2.3.0", "started_at": "2026-11-27T08:00",
        "ended_at": "2026-11-27T20:00",
        "result_version_id": str(result_version), "run_status": "SUCCESS"})
    c.contains("追加一次运行（含结束时间）", body, "实验与运行已登记")
    form = owner.get("/papers/1/experiments/new")[1]
    c.ok("登记表单不再提供运行中状态", "运行中" not in form and "RUNNING" not in form)
    c.ok("登记表单不再提供图表编号输入，并说明去稿件引用页登记",
         'name="figure_no"' not in form and "请到论文的“稿件引用”页签登记" in form)
    c.ok("结论说明仍可在登记时填写", 'name="conclusion"' in form)

    # 追加运行时带出该任务最近一次运行的参数与软硬件环境，作为默认值
    last_run = one("SELECT params_text, hw_env, sw_env FROM experiment_run "
                   "WHERE task_id=1 ORDER BY run_no DESC LIMIT 1")
    form = owner.get("/papers/1/experiments/new?task_id=1")[1]
    for name, column, attr in (("运行参数", "params_text", "params"), ("硬件环境", "hw_env", "hw"),
                               ("软件环境", "sw_env", "sw")):
        c.contains("追加运行的选项带着该任务最近一次运行的" + name, form,
                   'data-%s="%s"' % (attr, last_run[column]))
    trace = owner.get("/trace?paper_id=1")[1]
    c.eq("长文件名、长参数与长环境下标签仍不压住节点", _labels_on_nodes(trace), [])
    node_lines = re.findall(r'<text x="[\d.]+" y="[\d.]+" font-size="11"[^>]*>(.*?)</text>', trace)
    name_lines = [t for t in node_lines if t.startswith("面向多模态")]
    c.eq("结果节点里只保留一行长文件名", len(name_lines), 1)
    c.ok("节点内的长文件名按显示宽度截断并带省略号",
         name_lines[0].endswith("…") and _text_width(name_lines[0], 11, 6) <= 206,
         actual=name_lines[0] if name_lines else None)
    labels = [t for t in re.findall(r'<text x="[\d.]+" y="[\d.]+" font-size="10.5"[^>]*>(.*?)</text>', trace)]
    env_label = [t for t in labels if t.startswith("环境：")][-1]
    # 按最宽的半角字符估算，截断后的标签右端仍在画布（宽 960）以内。
    c.ok("超长的参数与环境按显示宽度截断并带省略号",
         env_label.endswith("…") and 330 + _text_width(env_label, 10.5, 6.8) <= 960,
         actual=env_label[-24:])
    demo_label = [t for t in labels if t == "参数：batch size=8, lr=1e-4, epochs=100, 随机种子=2026"]
    c.eq("演示数据里的默认参数说明完整显示，不被截断", len(demo_label), 1)
    # 环境一行在卡片里是“加粗标签 + 文本”，去掉标记后再比对；追溯页还要排除链路图里的标签。
    env_text = "环境：NVIDIA RTX 4090 / Intel Xeon 8358"
    paper_page = owner.get("/papers/1?tab=experiments")[1]
    c.contains("论文页显示硬件与软件环境行", re.sub(r"<[^>]+>", "", paper_page), env_text)
    trace_cards = re.sub(r"<[^>]+>", "", re.sub(r"<svg.*?</svg>", "", trace, flags=re.S))
    c.contains("追溯页卡片显示硬件与软件环境行", trace_cards, env_text)
    for name, page in (("追溯页", trace), ("论文页", paper_page)):
        c.ok("%s不再出现运行中状态" % name, "RUNNING" not in page and "运行中" not in page)

    # ---------------------------------------------------------------- 汇交总览视图
    def last_activity(paper_id):
        # 视图里的 GREATEST 表达式以字符串返回，统一截成“年-月-日 时:分:秒”再比较。
        return str(one("SELECT last_activity_at FROM v_handover_overview WHERE paper_id=%s",
                       (paper_id,))["last_activity_at"])[:19]

    c.eq("视图的最近更新时间取最近一次确认操作，而不是数据导入时刻",
         last_activity(1), "2026-11-21 09:08:00")
    c.eq("外所论文的最近更新时间同样是确认操作时间",
         last_activity(2), "2026-11-26 10:20:00")
    started = str(one("SELECT NOW() AS now")["now"])[:19]
    login("zhaoyiming").post("/batches/2/confirm")
    c.ok("作者确认后视图的最近更新时间随之更新", last_activity(1) >= started,
         actual=last_activity(1))

    # ---------------------------------------------------------------- 不能审批自己的提交
    # 共享申请：管理员提交的申请，本人不能批准或驳回
    admin.post("/sharing/apply", {"version_ids": "5", "reason": "管理员本人申请尚未冻结的原始数据"})
    own_request = one("SELECT MAX(request_id) AS id FROM access_request")["id"]
    page = admin.get("/sharing")[1]
    c.contains("管理员本人的申请在待审批里注明不能自批", page, "这是你本人提交的申请，需由本所另一位管理员审批")
    c.ok("管理员本人的申请不显示同意与驳回按钮",
         'action="/sharing/%d/approve"' % own_request not in page
         and 'action="/sharing/%d/reject"' % own_request not in page)
    c.contains("管理员直接批准本人的申请被拒绝",
               admin.post("/sharing/%d/approve" % own_request, {"days": "7"})[1], "不能审批本人提交的共享申请")
    c.contains("管理员直接驳回本人的申请被拒绝",
               admin.post("/sharing/%d/reject" % own_request, {"comment": "自己驳回自己的申请"})[1],
               "不能审批本人提交的共享申请")
    c.eq("本人的申请仍停在待审批",
         one("SELECT status FROM access_request WHERE request_id=%s", (own_request,))["status"], "PENDING")

    # 批次审核：管理员同时是论文负责人时，不能受理、通过或退回自己论文的批次
    c.contains("负责人提交批次（供下面检查自审）", owner.post("/batches/2/submit")[1], "已提交审核")
    execute_sql("UPDATE paper SET owner_person_id=5 WHERE paper_id=1")
    page = admin.get("/batches/2")[1]
    c.contains("审核卡片注明无权审核自己负责的论文", page, "你是这篇论文的负责人，无权")
    c.ok("审核卡片不再显示受理、通过与退回按钮",
         ">受理</button>" not in page and ">通过并归档</button>" not in page
         and ">退回修改</button>" not in page)
    c.contains("管理员受理自己负责的论文被拒绝", admin.post("/batches/2/accept")[1], "无权受理自己负责的论文")
    c.contains("管理员通过自己负责的论文被拒绝", admin.post("/batches/2/pass")[1], "无权通过自己负责的论文")
    c.contains("管理员退回自己负责的论文被拒绝",
               admin.post("/batches/2/return", {"comment": "自己退回自己的批次"})[1], "无权退回自己负责的论文")
    c.ok("绕过页面直接调用存储过程，受理、通过、退回同样被数据库拒绝", _review_refused(2, 5))
    c.eq("批次仍停在待管理员审核", one("SELECT status FROM batch WHERE batch_id=2")["status"], "PENDING_REVIEW")
    c.ok("批次列表对自己负责的批次不再显示“去审核”", "去审核" not in admin.get("/batches")[1])
    c.ok("看板对自己负责的批次不再显示“去审核”", "去审核" not in admin.get("/board")[1])

    # 流程走完后批次状态已经变化（已提交审核等），再做一次同样的比对
    compared, same, diff = _compare_paper_lists()
    c.ok("论文列表改读汇交总览视图后，在 %d 种筛选组合下与原查询逐行逐字段相同（流程走完后）" % compared,
         same, actual=diff)
    return c.rows
