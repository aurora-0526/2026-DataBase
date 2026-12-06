# -*- coding: utf-8 -*-
"""录入与创建流程测试：人员/账号 → 论文 → 作者名单 → 材料上传 → 实验登记。"""
from common import Checker, login, one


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
    st, body = owner.get("/papers/%d/experiments/new" % paper_id)
    c.status("打开实验登记页", st)
    st, body = owner.post("/papers/%d/experiments/new" % paper_id, [
        ("purpose", "测试实验目的"), ("plan", "固定种子重复三次"), ("metric", "Dice"),
    ])
    c.contains("缺少版本选择时拒绝", body, "必须选择本次运行实际使用的代码版本与数据版本")

    code = one("""SELECT mv.version_id FROM material_version mv JOIN material m
                  ON m.material_id=mv.material_id
                  WHERE m.paper_id=%s AND m.material_type='CODE'""", (paper_id,))
    data = one("""SELECT mv.version_id FROM material_version mv JOIN material m
                  ON m.material_id=mv.material_id
                  WHERE m.paper_id=%s AND m.material_type='RAW_DATA'""", (paper_id,))
    result = one("""SELECT mv.version_id FROM material_version mv JOIN material m
                    ON m.material_id=mv.material_id
                    WHERE m.paper_id=%s AND m.material_type='RESULT'""", (paper_id,))

    st, body = owner.post("/papers/%d/experiments/new" % paper_id, [
        ("purpose", "测试实验目的"), ("plan", "固定种子重复三次"), ("metric", "Dice"),
        ("code_version_id", str(code["version_id"])),
        ("data_version_id", str(data["version_id"])),
        ("params_text", "seed=2026"), ("hw_env", "CPU"), ("sw_env", "Python 3.12"),
        ("run_status", "SUCCESS"),
        ("result_version_id", str(result["version_id"])),
        ("figure_no", "测试图 1"), ("metric_value", "Dice 0.9"), ("conclusion", "测试结论"),
    ])
    c.contains("登记实验与运行", body, "实验与运行已登记")
    run_row = one("""SELECT r.* FROM experiment_run r
                     JOIN experiment_task t ON t.task_id = r.task_id
                     WHERE t.paper_id=%s""", (paper_id,))
    c.ok("运行记录绑定代码/数据版本",
         run_row and run_row["code_version_id"] == code["version_id"]
         and run_row["data_version_id"] == data["version_id"])
    c.ok("结果记录关联到运行",
         one("SELECT COUNT(*) AS n FROM experiment_result WHERE run_id=%s",
             (run_row["run_id"],))["n"] == 1)

    st, body = owner.get("/papers/%d?tab=experiments" % paper_id)
    c.contains("实验页展示运行与结果", body, "测试图 1")

    # 非法跨论文版本组合
    other_code = one("""SELECT mv.version_id FROM material_version mv JOIN material m
                        ON m.material_id=mv.material_id
                        WHERE m.paper_id=1 AND m.material_type='CODE'""")
    st, body = owner.post("/papers/%d/experiments/new" % paper_id, [
        ("purpose", "跨论文版本测试"),
        ("code_version_id", str(other_code["version_id"])),
        ("data_version_id", str(data["version_id"])),
    ])
    c.contains("跨论文的材料版本不能用于本次运行", body, "代码版本必须选择本论文")

    return c.rows
