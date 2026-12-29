# -*- coding: utf-8 -*-
"""录入与创建流程测试：人员/账号 → 论文 → 作者名单 → 材料上传 → 实验登记。"""
import pymysql

from common import Checker, db_connect, login, one


def run():
    c = Checker("录入与创建")
    admin = login("wangjianguo")

    # ---------------------------------------------------------------- 人员与账号
    st, body = admin.get("/people/new")
    c.status("打开录入人员页", st)
    st, body = admin.post("/people/new", [
        ("name", "测试成员"), ("employee_no", "T-9001"), ("contact", "test@example.edu"),
        ("person_type", "INTERNAL"), ("title_grade", "工程师"), ("join_date", "2026-12-01"),
        ("login_name", "testmember"), ("password", "abc123456"), ("role_ids", "3"),
    ])
    c.contains("管理员录入人员并开通账号", body, "已录入人员")
    c.ok("新账号可登录", login("testmember", "abc123456") is not None)

    st, body = admin.post("/people/new", [
        ("name", "重复登录名"), ("employee_no", "T-9002"), ("login_name", "testmember"),
        ("person_type", "INTERNAL"), ("password", "123456"),
    ])
    c.contains("重复登录名被拒绝", body, "登录名已被占用")

    # ---------------------------------------------------------------- 论文
    owner = login("lisiyuan")
    st, body = owner.post("/papers/new", [
        ("title", "测试论文：可复现性验证"), ("abstract", "用于验证创建流程的测试论文。"),
        ("keywords", "测试; 复现"), ("research_field", "软件工程"), ("venue", "测试会议"),
        ("submission_status", "DRAFT"), ("doi", "10.0000/test.001"),
        ("public_level", "PROJECT"), ("owner_person_id", "1"),
    ])
    c.contains("负责人创建论文", body, "论文已创建")
    paper = one("SELECT * FROM paper WHERE title = '测试论文：可复现性验证'")
    c.ok("论文写入数据库", paper is not None)
    paper_id = paper["paper_id"] if paper else None

    st, body = login("zhangmin").post("/papers/new", [
        ("title", "越权创建"), ("owner_person_id", "1"),
    ])
    c.status("非负责人创建论文被拒", st, 403)

    # ---------------------------------------------------------------- 作者
    st, body = owner.get("/papers/%d/authors" % paper_id)
    c.status("打开作者维护页", st)
    st, body = owner.post("/papers/%d/authors" % paper_id, [
        ("person_id", "1"), ("person_id", "2"), ("person_id", "5"), ("person_id", "6"),
        ("author_order", "1"), ("author_order", "2"), ("author_order", ""), ("author_order", ""),
        ("corresponding", "1"),
        ("affiliation", "智能计算研究所"), ("affiliation", "智能计算研究所"),
        ("affiliation", ""), ("affiliation", ""),
    ])
    c.contains("保存作者名单", body, "作者名单已保存")
    c.eq("作者名单写入 2 人",
         one("SELECT COUNT(*) AS n FROM paper_author WHERE paper_id=%s", (paper_id,))["n"], 2)
    c.ok("通讯作者标记正确",
         one("""SELECT is_corresponding FROM paper_author
                WHERE paper_id=%s AND person_id=1""", (paper_id,))["is_corresponding"] == 1)

    st, body = owner.post("/papers/%d/authors" % paper_id, [
        ("person_id", "1"), ("person_id", "2"),
        ("author_order", "1"), ("author_order", "1"),
    ])
    c.contains("作者顺序重复被拒绝", body, "顺序不能重复")

    st, body = login("zhangmin").post("/papers/%d/authors" % paper_id, [
        ("person_id", "1"), ("author_order", "1"),
    ])
    c.contains("非负责人不能修改作者名单", body, "没有维护该论文作者名单的权限")

    # ---------------------------------------------------------------- 材料
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "CODE", "name": "测试代码", "change_note": "测试代码 V1"},
        {"file": ("test_code.zip", b"PK\x03\x04 test code")})
    c.contains("上传 CODE 材料", body, "已新建材料")
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "RAW_DATA", "name": "测试数据", "change_note": "测试数据 V1"},
        {"file": ("test_data.zip", b"PK\x03\x04 test data")})
    c.contains("上传 RAW_DATA 材料", body, "已新建材料")
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "RESULT", "name": "测试结果", "change_note": "结果文件 V1"},
        {"file": ("test_result.csv", b"a,b\n1,2\n")})
    c.contains("上传 RESULT 材料", body, "已新建材料")

    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "CODE", "name": "坏类型", "change_note": "不支持的类型"},
        {"file": ("evil.exe", b"MZ")})
    c.contains("非法扩展名被拒绝", body, "不支持的文件类型")

    # ---------------------------------------------------------------- 实验
    # 运行必须关联配置与日志版本，登记前先把这两类材料传齐
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "CONFIG", "name": "测试配置", "change_note": "测试配置 V1"},
        {"file": ("test_config.yaml", b"lr: 1e-4\n")})
    c.contains("上传 CONFIG 材料", body, "已新建材料")
    st, body = owner.post_multipart(
        "/papers/%d/materials/upload" % paper_id,
        {"material_type": "LOG", "name": "测试日志", "change_note": "测试日志 V1"},
        {"file": ("test_run.log", b"epoch 1 done\n")})
    c.contains("上传 LOG 材料", body, "已新建材料")

    path = "/papers/%d/experiments/new" % paper_id
    st, body = owner.get(path)
    c.status("打开实验登记页", st)
    c.contains("登记页把实验目的标为任务名称", body, "实验目的（即任务名称）")
    st, body = owner.post(path, [
        ("purpose", "测试实验目的"), ("plan", "固定种子重复三次"), ("metric", "Dice"),
    ])
    c.contains("缺少版本选择时拒绝", body, "必须选择本次运行实际使用的代码版本与数据版本")

    def version_of(kind):
        return one("""SELECT mv.version_id FROM material_version mv JOIN material m
                      ON m.material_id=mv.material_id
                      WHERE m.paper_id=%s AND m.material_type=%s""", (paper_id, kind))["version_id"]

    code, data, config, log, result = (version_of(k) for k in
                                       ("CODE", "RAW_DATA", "CONFIG", "LOG", "RESULT"))
    full = [
        ("purpose", "测试实验目的"), ("plan", "固定种子重复三次"), ("metric", "Dice"),
        ("code_version_id", str(code)), ("data_version_id", str(data)),
        ("config_version_id", str(config)), ("log_version_id", str(log)),
        ("params_text", "seed=2026"), ("hw_env", "CPU"), ("sw_env", "Python 3.12"),
        ("started_at", "2026-12-21T09:00"), ("ended_at", "2026-12-21T10:00"),
        ("run_status", "SUCCESS"),
        ("result_version_id", str(result)),
        ("metric_value", "Dice 0.9"), ("conclusion", "测试结论"),
    ]

    # 任务与运行写入后不可修改，所以缺任何一项都必须在登记时拒绝，并且不留下记录
    for name, drop, tip in (
        ("缺少配置版本", ("config_version_id",), "配置版本"),
        ("缺少日志版本", ("log_version_id",), "日志版本"),
        ("缺少参数", ("params_text",), "请填写运行参数"),
        ("缺少软件环境", ("sw_env",), "请填写软件环境"),
        ("缺少开始时间", ("started_at",), "请填写开始时间"),
        ("成功的运行缺少结束时间", ("ended_at",), "必须填写结束时间"),
        ("新建任务缺少实验方案", ("plan",), "请填写实验方案"),
        ("新建任务缺少评价指标", ("metric",), "请填写评价指标"),
    ):
        st, body = owner.post(path, [pair for pair in full if pair[0] not in drop])
        c.contains(name + "被拒绝", body, tip)
    st, body = owner.post(path, [(k, "   " if k == "sw_env" else v) for k, v in full])
    c.contains("软件环境只有空白被拒绝", body, "请填写软件环境")
    st, body = owner.post(path, [(k, v) for k, v in full if k != "run_status"] + [("run_status", "RUNNING")])
    c.contains("不再提供运行中状态，提交时被拒绝", body, "运行状态不合法")
    c.eq("缺项被拒后没有留下任务", one("SELECT COUNT(*) AS n FROM experiment_task")["n"], 1)
    c.eq("缺项被拒后没有留下运行",
         one("""SELECT COUNT(*) AS n FROM experiment_run r
                 JOIN experiment_task t ON t.task_id = r.task_id
                WHERE t.paper_id=%s""", (paper_id,))["n"], 0)
    c.contains("校验失败后保留已填内容", body, 'value="测试实验目的"')

    st, body = owner.post(path, full)
    c.contains("登记实验与运行", body, "实验与运行已登记")
    run_row = one("""SELECT r.* FROM experiment_run r
                     JOIN experiment_task t ON t.task_id = r.task_id
                     WHERE t.paper_id=%s""", (paper_id,))
    c.ok("运行记录绑定代码/数据/配置/日志版本",
         run_row and run_row["code_version_id"] == code and run_row["data_version_id"] == data
         and run_row["config_version_id"] == config and run_row["log_version_id"] == log)
    c.ok("结果记录关联到运行",
         one("SELECT COUNT(*) AS n FROM experiment_result WHERE run_id=%s",
             (run_row["run_id"],))["n"] == 1)

    st, body = owner.get("/papers/%d?tab=experiments" % paper_id)
    c.contains("实验页展示运行与结果", body, "图表编号")
    # 图表编号属于“这一版稿件引用了这项结果”：结果还没被任何稿件引用时，这一列留空
    c.ok("结果还没被任何稿件引用时，实验页的图表编号列留空",
         "<td class=\"small\">—</td>" in body)
    c.ok("图表编号不再在登记实验时写入结果",
         one("SELECT figure_no FROM experiment_result WHERE run_id=%s", (run_row["run_id"],))["figure_no"] is None)
    c.contains("实验页任务卡片标题带任务编号与目的", body,
               "任务 #%d · 测试实验目的" % run_row["task_id"])
    c.contains("实验页运行标题说明是任务的第几次运行", body, "第 1 次运行")
    c.ok("实验页任务卡片默认全部收起",
         '<details class="card">' in body and '<details class="card" open' not in body)

    # 从任务卡片的“追加运行”进入时预选所属任务
    st, body = owner.get("%s?task_id=%d" % (path, run_row["task_id"]))
    c.status("打开追加运行页", st)
    c.contains("追加运行页预选所属任务", body, 'value="%d" selected' % run_row["task_id"])
    st, body = owner.post(path, [
        ("task_id", str(run_row["task_id"])),
        ("code_version_id", str(code)), ("data_version_id", str(data)),
        ("config_version_id", str(config)), ("log_version_id", str(log)),
        ("params_text", "seed=7"), ("hw_env", "GPU"), ("sw_env", "Ubuntu"),
        ("started_at", "2026-12-21T11:00"), ("ended_at", "2026-12-21T12:00"), ("run_status", "SUCCESS"),
    ])
    c.contains("选中已有任务后不再要求任务信息即可追加运行", body, "实验与运行已登记")
    c.eq("追加的运行保存了结束时间",
         str(one("SELECT ended_at AS e FROM experiment_run WHERE task_id=%s ORDER BY run_no DESC LIMIT 1",
                 (run_row["task_id"],))["e"])[:16], "2026-12-21 12:00")

    # 非法跨论文版本组合
    other_code = one("""SELECT mv.version_id FROM material_version mv JOIN material m
                        ON m.material_id=mv.material_id
                        WHERE m.paper_id=1 AND m.material_type='CODE'""")
    st, body = owner.post(path, [
        ("purpose", "跨论文版本测试"), ("plan", "方案"), ("metric", "指标"),
        ("code_version_id", str(other_code["version_id"])),
        ("data_version_id", str(data)),
        ("config_version_id", str(config)), ("log_version_id", str(log)),
        ("params_text", "seed=1"), ("hw_env", "CPU"), ("sw_env", "Python"),
        ("started_at", "2026-12-21T09:00"), ("ended_at", "2026-12-21T10:00"), ("run_status", "SUCCESS"),
    ])
    c.contains("跨论文的材料版本不能用于本次运行", body, "代码版本必须选择本论文")

    # ------------------------------------------------- 数据库层约束（绕过页面直接写入）
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            base = dict(task_id=run_row["task_id"], run_no=50, code_version_id=code,
                        data_version_id=data, config_version_id=config, log_version_id=log,
                        params_text="x", hw_env="GPU", sw_env="Linux",
                        started_at="2026-12-21 09:00:00", ended_at="2026-12-21 10:00:00",
                        run_status="SUCCESS", operator_person_id=1)

            def write_run(**overrides):
                row = dict(base, **overrides)
                try:
                    cur.execute("INSERT INTO experiment_run (%s) VALUES (%s)"
                                % (", ".join(row), ", ".join(["%s"] * len(row))), tuple(row.values()))
                    return None
                except pymysql.MySQLError as exc:
                    return exc.args[0]

            c.eq("数据版本用作代码版本被触发器拒绝", write_run(code_version_id=data), 1644)
            c.eq("代码版本用作日志版本被触发器拒绝", write_run(log_version_id=code), 1644)
            c.eq("缺少配置版本被拒绝", write_run(config_version_id=None), 1644)
            c.eq("硬件环境只有空白被检查约束拒绝", write_run(hw_env="   "), 3819)
            c.eq("运行没有结束时间被非空约束拒绝", write_run(ended_at=None), 1048)
            c.eq("运行中状态已从状态枚举中删除",
                 one("""SELECT COLUMN_TYPE AS t FROM information_schema.COLUMNS
                        WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='experiment_run'
                          AND COLUMN_NAME='run_status'""")["t"],
                 "enum('SUCCESS','FAILED')")
            try:
                cur.execute("INSERT INTO experiment_result (run_id,result_version_id) VALUES (%s,%s)",
                            (run_row["run_id"], code))
                errno = None
            except pymysql.MySQLError as exc:
                errno = exc.args[0]
            c.eq("结果指向代码版本被触发器拒绝", errno, 1644)
    finally:
        conn.close()

    return c.rows
