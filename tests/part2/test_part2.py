# -*- coding: utf-8 -*-
"""第二部分补充自动化测试：论文、作者、材料版本与批次冻结相关改动。"""
import io
from urllib.parse import quote

from common import Checker, all_rows, execute_sql, login, one


def run():
    c = Checker("第二部分补充测试")
    owner = login("lisiyuan")
    admin = login("wangjianguo")
    zhoumin = login("zhoumin")
    liuyang = login("liuyang")
    author = login("zhaoyiming")
    execute_sql(
        """INSERT INTO account_role (account_id, role_id, granted_by, granted_at)
           SELECT 2, role_id, 5, NOW() FROM role WHERE role_code = 'AUTHOR_OWNER'"""
    )

    # ------------------------------------------------------------------ 论文列表口径与筛选
    body = owner.get("/papers")[1]
    c.ok("论文列表展示本所可见论文", "面向多模态医学影像" in body and "科研数据治理实践指南" in body)
    c.ok("论文列表不展示不可见的外所 PROJECT 论文", "跨机构科研数据可信共享机制研究" not in body)

    body = zhoumin.get("/papers")[1]
    c.ok("第二研究所账号可看到本所论文与外所 PUBLIC 论文",
         "跨机构科研数据可信共享机制研究" in body and "科研数据治理实践指南" in body
         and "面向多模态医学影像" not in body)

    body = liuyang.get("/papers")[1]
    c.ok("外部数据使用者只看到 PUBLIC 论文",
         "科研数据治理实践指南" in body and "面向多模态医学影像" not in body)

    body = owner.get("/papers?q=%s&owner_id=1&author_id=2&status=PENDING_AUTHORS" % quote("医学"))[1]
    c.ok("论文列表四条件组合筛选", "面向多模态医学影像" in body and "科研数据治理实践指南" not in body)

    body = owner.get("/papers?q=%s" % quote("不存在关键词xyz"))[1]
    c.ok("关键词无匹配时列表为空", "面向多模态医学影像" not in body and "科研数据治理实践指南" not in body)

    body = owner.get("/papers?status=NONE")[1]
    c.ok("status=NONE 筛选未发起汇交的论文",
         "科研数据治理实践指南" in body and "面向多模态医学影像" not in body)

    archived_paper = execute_sql(
        """INSERT INTO paper (institute_id, owner_person_id, title, public_level)
           VALUES (1, 1, '归档状态筛选测试论文', 'INSTITUTE')"""
    )
    execute_sql(
        """INSERT INTO batch (paper_id, round_no, status, initiator_person_id,
                             initiated_at, ended_at, snap_title, snap_public_level, snap_author_count)
           VALUES (%s, 1, 'ARCHIVED', 1, NOW(), NOW(), '归档状态筛选测试论文', 'INSTITUTE', 0)""",
        (archived_paper,),
    )
    body = owner.get("/papers?status=ARCHIVED")[1]
    c.ok("已归档论文可按最新批次状态筛选", "归档状态筛选测试论文" in body)

    # ------------------------------------------------------------------ 新建论文校验与负责人限制
    body = owner.get("/papers/new")[1]
    c.ok("新建论文负责人固定为当前账号",
         "当前登录账号" in body and "李思远" in body
         and 'name="owner_person_id"' not in body)
    body = admin.get("/papers")[1]
    c.ok("无论文负责人角色的管理员看不到新建论文入口", "新建论文" not in body)
    body = admin.post("/papers/new", {
        "title": "管理员无权直接创建论文", "public_level": "INSTITUTE",
        "submission_status": "DRAFT",
    })[1]
    c.contains("无论文负责人角色的管理员不能创建论文", body, "论文负责人角色")

    before_count = one("SELECT COUNT(*) AS n FROM paper")["n"]
    body = owner.post("/papers/new", {
        "title": "超" * 201, "owner_person_id": "1",
        "public_level": "INSTITUTE", "submission_status": "DRAFT",
    })[1]
    c.contains("新建论文超长标题被拒", body, "论文标题不能超过 200 个字")
    body = owner.post("/papers/new", {
        "title": "非法枚举测试", "owner_person_id": "1",
        "public_level": "BAD", "submission_status": "BAD",
    })[1]
    c.contains("新建论文非法投稿状态被拒", body, "投稿状态不合法")
    c.contains("新建论文非法公开级别被拒", body, "公开级别不合法")
    c.eq("校验失败不写入新论文", one("SELECT COUNT(*) AS n FROM paper")["n"], before_count)

    body = owner.post("/papers/new", {
        "title": "第二部分测试论文", "owner_person_id": "2",
        "public_level": "INSTITUTE", "submission_status": "DRAFT",
    })[1]
    c.contains("新建论文成功", body, "论文已创建")
    new_paper = one("SELECT * FROM paper WHERE title = '第二部分测试论文'")
    paper_id = new_paper["paper_id"]
    c.ok("新建论文写入数据库", new_paper is not None)
    c.eq("新建论文始终以当前登录账号为负责人",
         new_paper["owner_person_id"], 1)

    # ------------------------------------------------------------------ 作者名单
    body = owner.get("/papers/%d/authors" % paper_id)[1]
    form_pos = body.find('action="/papers/%d/authors"' % paper_id)
    tbody_pos = body.find("<tbody>")
    c.ok("作者维护页表单位于表格外", 0 <= form_pos < tbody_pos)
    c.ok("作者维护页表格内没有嵌套表单",
         "<form" not in body[tbody_pos:body.find("</tbody>")])
    c.contains("作者维护页默认填入研究所单位", body, "智能计算研究所")

    body = owner.post("/papers/%d/authors" % paper_id, {
        "person_id": ["1", "2"], "author_order": ["1", "3"],
        "affiliation": ["智能计算研究所", "智能计算研究所"],
    })[1]
    c.contains("作者顺序跳号被拒", body, "作者顺序必须从 1 开始连续")
    c.eq("跳号失败不写入作者", one("SELECT COUNT(*) AS n FROM paper_author WHERE paper_id=%s",
                                   (paper_id,))["n"], 0)

    body = owner.post("/papers/%d/authors" % paper_id, {
        "person_id": ["1", "2"], "author_order": ["1", "2"],
        "corresponding": ["1"],
        "affiliation": ["智能计算研究所", "智能计算研究所"],
    })[1]
    c.contains("作者名单保存成功", body, "作者名单已保存")
    c.eq("作者名单写入 2 人", one("SELECT COUNT(*) AS n FROM paper_author WHERE paper_id=%s",
                                 (paper_id,))["n"], 2)
    body = owner.get("/papers/1?tab=authors")[1]
    c.ok("维护成员入口直接显示可授权候选人",
         "本论文维护成员" in body and "无需管理员预先分配全局角色" in body and "张敏" in body)
    owner.post("/papers/1/maintainers", {"person_id": "6", "action": "grant"})
    c.ok("负责人可直接授权外部维护成员",
         one("SELECT 1 AS ok FROM paper_maintainer WHERE paper_id=1 AND person_id=6") is not None)
    direct_maintainer = login("liuyang")
    c.status("直接授权的维护成员可打开论文工作台", direct_maintainer.get("/papers/1")[0])
    owner.post("/papers/1/maintainers", {"person_id": "6", "action": "remove"})
    c.ok("负责人可撤销维护成员授权",
         one("SELECT 1 AS ok FROM paper_maintainer WHERE paper_id=1 AND person_id=6") is None)

    person2 = one("SELECT * FROM person WHERE person_id=2")
    body = admin.post("/people/2/edit", {
        "name": person2["name"], "employee_no": person2["employee_no"],
        "contact": person2["contact"] or "", "person_type": person2["person_type"],
        "title_grade": person2["title_grade"] or "",
        "join_date": str(person2["join_date"] or ""),
        "leave_date": "2026-12-20", "status": "LEFT",
    })[1]
    c.contains("离所作者保留确认登录权限", body, "保留仅作者确认登录权限")
    c.eq("离所作者账号为仅作者确认",
         one("SELECT status FROM account WHERE person_id=2")["status"], "AUTHOR_ONLY")
    c.ok("离所作者仍可登录", login("zhangmin") is not None)
    body = owner.get("/papers/%d/authors" % paper_id)[1]
    c.ok("已离所作者仍显示在当前名单", "张敏" in body and "已离所" in body)
    body = owner.post("/papers/%d/authors" % paper_id, {
        "person_id": ["1", "2"], "author_order": ["1", "2"],
        "affiliation": ["智能计算研究所", "智能计算研究所"],
    })[1]
    c.contains("已离所作者可保留在当前名单", body, "作者名单已保存")
    execute_sql("UPDATE person SET status='ACTIVE', leave_date=NULL WHERE person_id=2")
    admin.post("/people/2/account-status", {})
    c.eq("在职恢复后管理员可重新启用作者账号",
         one("SELECT status FROM account WHERE person_id=2")["status"], "ENABLED")

    # ------------------------------------------------------------------ 编辑论文信息
    body = owner.post("/papers/%d/edit" % paper_id, {
        "title": "第二部分测试论文（已修改）", "abstract": "编辑后的摘要",
        "keywords": "测试,论文", "research_field": "测试方向",
        "venue": "测试期刊", "doi": "10.0000/part2-test",
        "submission_status": "UNDER_REVIEW", "public_level": "PUBLIC",
        "owner_person_id": "1",
    })[1]
    c.contains("编辑页普通修改保存成功", body, "论文信息已更新")
    edited = one("SELECT * FROM paper WHERE paper_id=%s", (paper_id,))
    c.eq("编辑页普通修改写入标题", edited["title"], "第二部分测试论文（已修改）")
    c.eq("编辑页普通修改写入投稿状态与公开级别",
         (edited["submission_status"], edited["public_level"]), ("UNDER_REVIEW", "PUBLIC"))
    paper1_row = one("SELECT * FROM paper WHERE paper_id=1")
    body = owner.post("/papers/1/edit", {
        "title": paper1_row["title"], "abstract": paper1_row["abstract"] or "",
        "keywords": paper1_row["keywords"] or "", "research_field": paper1_row["research_field"] or "",
        "venue": paper1_row["venue"] or "", "doi": paper1_row["doi"] or "",
        "submission_status": paper1_row["submission_status"],
        "public_level": paper1_row["public_level"], "owner_person_id": "2",
    })[1]
    c.contains("未结束批次时负责人本人不能变更负责人", body, "未结束批次")
    c.eq("未结束批次被拒后负责人不变",
         one("SELECT owner_person_id FROM paper WHERE paper_id=1")["owner_person_id"], 1)

    # ------------------------------------------------------------------ 负责人转移与离所保护
    transfer_paper = execute_sql(
        """INSERT INTO paper (institute_id, owner_person_id, title, public_level)
           VALUES (1, 1, '负责人转移测试论文', 'INSTITUTE')"""
    )
    body = admin.get("/papers/%d" % transfer_paper)[1]
    c.contains("管理员论文概览显示变更负责人入口", body, "变更负责人")

    body = admin.post("/papers/%d/owner" % transfer_paper, {"owner_person_id": "3"})[1]
    c.contains("管理员不能把负责人转给无负责人角色人员", body, "论文负责人角色")
    body = admin.post("/papers/%d/owner" % transfer_paper, {"owner_person_id": "6"})[1]
    c.contains("管理员不能把负责人转给外部人员", body, "内部人员")
    c.eq("拒绝外部负责人后负责人不变",
         one("SELECT owner_person_id FROM paper WHERE paper_id=%s", (transfer_paper,))["owner_person_id"], 1)

    body = admin.post("/papers/%d/owner" % transfer_paper, {"owner_person_id": "2"})[1]
    c.contains("管理员可变更负责人为本所内部人员", body, "论文负责人已变更")
    c.eq("负责人转移写入论文",
         one("SELECT owner_person_id FROM paper WHERE paper_id=%s", (transfer_paper,))["owner_person_id"], 2)
    c.ok("负责人转移写入操作日志", one(
        """SELECT COUNT(*) AS n FROM operation_log
           WHERE object_type='PAPER' AND object_id=%s AND action='TRANSFER_OWNER'""",
        (transfer_paper,))["n"] == 1)

    person2 = one("SELECT * FROM person WHERE person_id=2")
    body = admin.post("/people/2/edit", {
        "name": person2["name"], "employee_no": person2["employee_no"],
        "contact": person2["contact"] or "", "person_type": person2["person_type"],
        "title_grade": person2["title_grade"] or "",
        "join_date": str(person2["join_date"] or ""),
        "leave_date": "2026-12-20", "status": "LEFT",
    })[1]
    c.contains("论文负责人不能直接办理离所", body, "仍是")
    c.contains("离所被拒后保留负责人提示", body, "变更负责人")
    c.eq("离所拦截不改变人员状态",
         one("SELECT status FROM person WHERE person_id=2")["status"], "ACTIVE")

    hidden_paper = execute_sql(
        """INSERT INTO paper (institute_id, owner_person_id, title, public_level)
           VALUES (1, 1, '转交后不可见测试', 'PROJECT')"""
    )
    body = owner.post("/papers/%d/edit" % hidden_paper, {
        "title": "转交后不可见测试", "abstract": "", "keywords": "",
        "research_field": "", "venue": "", "doi": "",
        "submission_status": "DRAFT", "public_level": "PROJECT",
        "owner_person_id": "2",
    })[1]
    c.ok("负责人转交后失去可见性时返回论文列表",
         "论文与材料" in body and "当前账号无权查看该论文" not in body)
    c.eq("编辑页转交负责人写入数据库",
         one("SELECT owner_person_id FROM paper WHERE paper_id=%s", (hidden_paper,))["owner_person_id"], 2)

    # ------------------------------------------------------------------ 独立稿件引用入口与新发起入口
    before_batches = one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"]
    # 稿件 V2 已被第 2 轮冻结：图表引用随稿件版本定下来，独立入口和手工构造的网址都改不了
    body = owner.post("/papers/1/citations", {
        "paper_version_id": "2", "result_id": "1",
        "figure_1": "补充测试图", "conclusion_1": "补充测试结论",
    })[1]
    c.contains("已被批次冻结的稿件不能从独立入口改引用", body, "已被汇交批次")
    c.eq("被拒绝的保存不创建批次",
         one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"], before_batches)
    c.eq("被拒绝的保存不改动稿件当前引用",
         one("""SELECT figure_no FROM paper_version_result
                WHERE paper_version_id=2 AND result_id=1""")["figure_no"], "论文图 3")
    c.eq("冻结批次的快照保持当时的内容",
         one("""SELECT figure_no FROM batch_result
                WHERE batch_id=2 AND paper_version_id=2 AND result_id=1""")["figure_no"],
         "论文图 3")
    body = owner.get("/papers/1?tab=citations")[1]
    c.contains("各版稿件都已冻结时，引用页提示先上传新版论文稿", body, "现有论文稿都已被汇交批次冻结")
    c.contains("引用页只读列出已冻结稿件的图号", body, "论文图 3")
    current, _, history = body.partition("历史批次引用详情")
    c.ok("当前批次直接展示第 2 轮的引用与指标",
         "当前批次引用详情" in current and "第 2 轮 · 批次 #2" in current
         and "论文图 3" in current and "Dice 0.8712" in current)
    c.ok("历史批次折叠展示第 1 轮的引用",
         '<details class="card">' in history and "第 1 轮 · 批次 #1" in history
         and "论文图 3" in history and "批次 #2" not in history)
    c.ok("引用页不再出现暂存修改标签", "暂存修改" not in body)
    body = owner.get("/papers/1?tab=citations&paper_version_id=2")[1]
    c.ok("在网址里手工指定已冻结的稿件，也拿不到可编辑的引用表单",
         "现有论文稿都已被汇交批次冻结" in body and 'name="figure_1"' not in body)

    # 新上传、还没有被任何批次冻结的稿件，才能从独立入口登记引用
    owner.post_multipart("/papers/1/materials/upload",
                         {"material_id": "1", "change_note": "加入新的结果图"},
                         {"file": ("P-2026-001_论文稿_V3.pdf", b"%PDF-1.4 demo")})
    manuscript = one("SELECT MAX(version_id) AS v FROM material_version WHERE material_id=1")["v"]
    body = owner.post("/papers/1/citations", {
        "paper_version_id": str(manuscript), "result_id": "1",
        "figure_1": "补充测试图", "conclusion_1": "补充测试结论",
    })[1]
    c.contains("新上传稿件的引用可以从独立入口保存", body, "稿件引用已保存")
    c.eq("保存稿件引用不创建批次",
         one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"], before_batches)
    c.eq("稿件引用写入新上传的稿件",
         one("""SELECT figure_no FROM paper_version_result
                WHERE paper_version_id=%s AND result_id=1""", (manuscript,))["figure_no"], "补充测试图")
    body = owner.get("/papers/1?tab=citations")[1]
    c.contains("有尚未冻结的稿件时，引用页可以切换到它", body, 'value="%d"' % manuscript)
    c.contains("新稿件的引用尚未纳入当前批次", body, "未纳入当前批次")
    body = owner.get("/papers/1?tab=materials")[1]
    c.ok("材料版本区分冻结与暂存版本",
         "本批次冻结" in body and "未纳入本批次" in body)

    author_rows = all_rows(
        """SELECT person_id, author_order, is_corresponding, affiliation
           FROM paper_author WHERE paper_id=1 ORDER BY author_order"""
    )
    changed_data = {
        "person_id": [str(r["person_id"]) for r in author_rows],
        "author_order": [str(r["author_order"]) for r in author_rows],
        "corresponding": [str(r["person_id"]) for r in author_rows if r["is_corresponding"]],
        "affiliation": ["暂存单位测试" if r["person_id"] == 1 else (r["affiliation"] or "")
                        for r in author_rows],
    }
    owner.post("/papers/1/authors", changed_data)
    body = owner.get("/papers/1?tab=authors")[1]
    c.contains("作者名单显示暂存修改标签", body, "暂存修改")
    c.eq("当前作者名单修改不改变冻结批次快照",
         one("""SELECT affiliation FROM batch_author
                WHERE batch_id=2 AND person_id=1""")["affiliation"],
         "智能计算研究所")
    restore_data = {
        "person_id": [str(r["person_id"]) for r in author_rows],
        "author_order": [str(r["author_order"]) for r in author_rows],
        "corresponding": [str(r["person_id"]) for r in author_rows if r["is_corresponding"]],
        "affiliation": [r["affiliation"] or "" for r in author_rows],
    }
    owner.post("/papers/1/authors", restore_data)
    body = owner.get("/papers/1?tab=authors")[1]
    c.ok("作者名单恢复后暂存标签消失", "暂存修改" not in body)

    c.status("新发起入口页面可打开", owner.get("/batches/new")[0])
    c.status("新发起入口选择论文可打开", owner.get("/batches/new?paper_id=3")[0])
    c.status("非负责人不能打开发起确认页", login("zhangmin").get("/batches/new?paper_id=1")[0], 403)

    # ------------------------------------------------------------------ 当前作者可见性与历史批次
    body = author.get("/papers")[1]
    c.ok("当前外部作者可在论文列表看到参与论文",
         "面向多模态医学影像" in body and "科研数据治理实践指南" in body)
    c.status("当前外部作者可打开论文详情", author.get("/papers/1")[0])
    body = author.get("/batches")[1]
    c.ok("批次入口显示进行中标签", "进行中" in body and "历史批次" in body)
    c.status("作者可切换查看历史批次", author.get("/batches?view=history")[0])

    body = author.get("/papers/1")[1]
    c.contains("论文概览显示开工检查", body, "开工检查")

    # ------------------------------------------------------------------ 手工停用、离所与仅作者确认
    person4 = one("SELECT * FROM person WHERE person_id=4")
    body = admin.get("/people/")[1]
    c.ok("人员页提示共同作者停用将保留确认权限",
         "当前账号仍是共同作者" in body and "保留仅作者确认登录权限" in body)
    body = admin.post("/people/4/account-status", {})[1]
    c.eq("手工停用共同作者后为仅作者确认",
         one("SELECT status FROM account WHERE person_id=4")["status"], "AUTHOR_ONLY")
    c.contains("手工停用共同作者提示", body, "保留仅作者确认登录权限")
    c.ok("仅作者确认账号仍可登录", login("zhaoyiming") is not None)

    body = admin.post("/people/4/edit", {
        "name": person4["name"], "employee_no": person4["employee_no"],
        "contact": person4["contact"] or "", "person_type": person4["person_type"],
        "title_grade": person4["title_grade"] or "",
        "join_date": str(person4["join_date"] or ""),
        "leave_date": "2026-12-20", "status": "LEFT",
    })[1]
    c.contains("离所批次作者保留仅作者确认权限", body, "保留仅作者确认登录权限")
    c.eq("离所批次作者账号仍为仅作者确认",
         one("SELECT status FROM account WHERE person_id=4")["status"], "AUTHOR_ONLY")

    owner.post("/batches/2/withdraw", {"reason": "补充测试结束当前批次"})
    c.eq("批次结束后仅作者确认账号彻底停用",
         one("SELECT status FROM account WHERE person_id=4")["status"], "DISABLED")
    c.ok("批次结束后仅作者确认账号不能登录", login("zhaoyiming") is None)

    before_disabled_count = one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"]
    # 稿件 V2 已被冻结，发起新一轮时提交的引用必须与冻结时保存的完全一致
    freeze_form = {
        "paper_id": "1", "paper_version_id": "2", "action": "freeze",
        "result_id": ["1"], "figure_1": "论文图 3",
        "conclusion_1": "25% 监督强度下达到全监督 94% 的性能",
        "params_1": "seed=42", "env_1": "Ubuntu / CUDA 12.1 / RTX 4090",
    }
    body = owner.post("/batches/new", dict(freeze_form, figure_1="图 5"))[1]
    c.contains("新发起入口不能改动已冻结稿件的引用", body, "已被汇交批次")
    c.eq("被拒绝的发起不新增批次",
         one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"], before_disabled_count)
    body = owner.post("/batches/new", freeze_form)[1]
    c.contains("作者账号彻底停用时不能冻结新批次", body, "没有启用的登录账号")
    c.eq("账号停用导致冻结失败不新增批次",
         one("SELECT COUNT(*) AS n FROM batch WHERE paper_id=1")["n"], before_disabled_count)

    admin.post("/people/4/account-status", {})
    c.eq("管理员可重新启用作者账号",
         one("SELECT status FROM account WHERE person_id=4")["status"], "ENABLED")
    body = owner.post("/batches/new", freeze_form)[1]
    c.contains("新发起入口可冻结新批次", body, "已冻结本轮内容")
    new_batch_id = one("SELECT batch_id FROM batch WHERE paper_id=1 AND open_key IS NOT NULL")["batch_id"]
    left_author = login("zhaoyiming")
    c.ok("离所作者账号重新启用后可登录", left_author is not None)
    if left_author:
        st, body = left_author.post("/batches/%d/confirm" % new_batch_id)
        c.status("离所作者可提交本人确认", st)
        c.contains("离所作者确认成功提示", body, "已确认本批次冻结内容")
    else:
        c.status("离所作者可提交本人确认", 0, 200)
        c.contains("离所作者确认成功提示", "", "已确认本批次冻结内容")
    c.ok("离所作者确认写入数据库", one(
        """SELECT 1 AS ok FROM confirmation
           WHERE batch_id=%s AND person_id=4 AND status='CONFIRMED'""",
        (new_batch_id,)) is not None)
    execute_sql("UPDATE person SET status='ACTIVE', leave_date=NULL WHERE person_id=4")

    # ------------------------------------------------------------------ 材料版本触发器
    try:
        execute_sql("UPDATE material_version SET file_name='x.pdf' WHERE version_id=1")
        update_blocked = False
        update_msg = ""
    except Exception as exc:  # noqa: BLE001
        update_blocked = True
        update_msg = str(exc)
    c.ok("材料版本触发器拒绝 UPDATE", update_blocked and "只增不改" in update_msg)

    try:
        execute_sql("DELETE FROM material_version WHERE version_id=1")
        delete_blocked = False
        delete_msg = ""
    except Exception as exc:  # noqa: BLE001
        delete_blocked = True
        delete_msg = str(exc)
    c.ok("材料版本触发器拒绝 DELETE", delete_blocked and "历史记录只读" in delete_msg)

    new_vid = execute_sql(
        """INSERT INTO material_version
           (material_id, version_no, file_name, file_format, file_size, storage_key,
            sha256, uploader_id, change_note)
           VALUES (1, 99, 'part2-trigger.pdf', 'pdf', 1, 'part2-trigger-key', %s, 1, '触发器测试')""",
        ("a" * 64,),
    )
    c.ok("材料新增版本触发器写入审计日志", one(
        """SELECT COUNT(*) AS n FROM operation_log
           WHERE object_type='MATERIAL_VERSION' AND object_id=%s AND action='CREATE'""",
        (new_vid,))["n"] == 1)

    # ------------------------------------------------------------------ 100 MB 上传上限（临时降低后恢复）
    from app import create_app
    app = create_app()
    original_limit = app.config["MAX_CONTENT_LENGTH"]
    c.eq("应用默认上传上限为 100 MB", original_limit, 100 * 1024 * 1024)
    version_count_before = one("SELECT COUNT(*) AS n FROM material_version")["n"]
    try:
        app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024
        with app.test_client() as test_client:
            test_client.post("/login", data={"login_name": "lisiyuan", "password": "123456"})
            st, body = 0, ""
            resp = test_client.post(
                "/papers/1/materials/upload",
                data={
                    "material_id": "1", "change_note": "413测试",
                    "file": (io.BytesIO(b"x" * (2 * 1024 * 1024)), "overlimit.pdf"),
                },
                content_type="multipart/form-data",
            )
            st = resp.status_code
            body = resp.get_data(as_text=True)
        c.eq("超过上传上限返回 413", st, 413)
        c.contains("上传超限页面友好提示", body, "上传文件超过大小上限（1 MB）")
        c.eq("上传超限不新增材料版本",
             one("SELECT COUNT(*) AS n FROM material_version")["n"], version_count_before)
    finally:
        app.config["MAX_CONTENT_LENGTH"] = original_limit
    c.eq("上传上限检查后恢复 100 MB",
         app.config["MAX_CONTENT_LENGTH"], 100 * 1024 * 1024)

    return c.rows
