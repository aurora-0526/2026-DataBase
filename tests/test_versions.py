"""版本链路与授权回归。只在 run_all.py 的独立测试库中运行。"""
import hashlib
from concurrent.futures import ThreadPoolExecutor

from common import Checker, all_rows, execute_sql, login, one


def run():
    c = Checker("版本管理")
    owner, author, member, admin, reader = map(login, (
        "lisiyuan", "zhaoyiming", "zhangmin", "wangjianguo", "liuyang"))

    def upload(client, mid, name, content):
        return client.post_multipart("/papers/1/materials/upload",
                                     {"material_id": mid, "change_note": "验收上传"},
                                     {"file": (name, content)})

    # 同一材料并发重名上传，文件内容、摘要及下载名均应保持。
    def send(data):
        return upload(login("lisiyuan"), 3, "same.csv", data)[0]
    with ThreadPoolExecutor(2) as pool:
        c.eq("并发重名上传均成功", list(pool.map(send, [b"first", b"second"])), [200, 200])
    rows = all_rows("SELECT * FROM material_version WHERE material_id=3 AND version_no>2 ORDER BY version_no")
    c.eq("版本号递增", [r["version_no"] for r in rows], [3, 4])
    c.eq("物理文件独立", len({r["storage_key"] for r in rows}), 2)
    contents = []
    for r in rows:
        st, content = owner.get("/download/%d" % r["version_id"])
        c.ok("上传版本 V%d 摘要一致" % r["version_no"],
             st == 200 and hashlib.sha256(content.encode()).hexdigest() == r["sha256"])
        contents.append(content)
    c.eq("下载两个原始文件", sorted(contents), ["first", "second"])

    new_path = "/download/%d" % rows[0]["version_id"]
    c.status("外部作者可读本轮冻结数据", author.get("/download/4")[0])
    c.status("外部作者不能读取未纳入批次的新版本", author.get(new_path)[0], 403)
    c.status("研究所内部普通人员允许下载", member.get(new_path)[0])
    c.status("公开稿件允许下载", reader.get("/download/11")[0])
    reader.post("/sharing/apply", {"version_ids": rows[0]["version_id"], "reason": "验证版本隔离"})
    req = one("SELECT MAX(request_id) AS id FROM access_request")["id"]
    admin.post("/sharing/%d/approve" % req, {"days": 20})
    c.status("指定人员获批版本可下载", reader.get(new_path)[0])
    upload(owner, 3, "later.csv", b"later")
    later = one("SELECT MAX(version_id) AS v FROM material_version")["v"]
    c.status("后续版本不继承批准", reader.get("/download/%d" % later)[0], 403)

    execute_sql("UPDATE paper SET public_level='CUSTOM' WHERE paper_id=1")
    c.status("指定人员范围不向普通作者开放未冻结版", member.get(new_path)[0], 403)
    execute_sql("UPDATE paper SET public_level='PROJECT' WHERE paper_id=1")
    c.status("项目内部作者可读", member.get(new_path)[0])
    execute_sql("INSERT INTO account_role(account_id,role_id) VALUES(6,4)")
    c.contains("仅有维护角色不能跨项目维护", upload(reader, 3, "test.csv", b"x")[1], "没有维护")
    owner.post("/papers/1/maintainers", {"person_id": 6, "action": "grant"})
    c.contains("负责人授予项目维护权限", upload(reader, 3, "test.csv", b"x")[1], "已上传新版本")
    c.status("维护成员可查看作者页", reader.get("/papers/1/authors")[0], 200)
    c.contains("维护成员不能修改作者名单",
               reader.post("/papers/1/authors", {"person_id": 6, "author_order": 1})[1], "没有维护")
    owner.post("/papers/1/maintainers", {"person_id": 6, "action": "remove"})
    c.status("撤销项目维护权限", reader.get("/download/%d" % later)[0], 403)

    # 在论文中增加两条运行，其中一条追加到同一任务。
    upload(owner, 6, "comparison.csv", b"metrics")
    result_version = one("SELECT MAX(version_id) AS v FROM material_version")["v"]
    form = dict(purpose="第二项实验", plan="第二项实验的方案", metric="Dice",
                code_version_id=3, data_version_id=5, config_version_id=6,
                log_version_id=7, params_text="seed=42", hw_env="GPU", sw_env="Linux",
                started_at="2026-11-24T08:00", ended_at="2026-11-24T09:00",
                result_version_id=result_version, figure_no="图 6")
    owner.post("/papers/1/experiments/new", dict(form, result_version_id=10))
    c.eq("无效结果不能留下部分任务", one("SELECT COUNT(*) n FROM experiment_task")["n"], 1)
    owner.post("/papers/1/experiments/new", form)
    second = one("SELECT result_id,run_id FROM experiment_result WHERE result_version_id=%s", (result_version,))
    result_id = second["result_id"]
    # 图表编号属于“这一版稿件引用了这项结果”，在稿件引用页登记；登记时即使带上也不写入
    c.ok("登记时的图表编号不再写入结果",
         one("SELECT figure_no FROM experiment_result WHERE result_id=%s", (result_id,))["figure_no"] is None)
    # 追加到同一任务：日志版本同为必填，不能再留空
    owner.post("/papers/1/experiments/new", dict(form, task_id=1, result_version_id=""))
    c.eq("同一任务追加运行", one("SELECT MAX(run_no) n FROM experiment_run WHERE task_id=1")["n"], 2)
    trace = owner.get("/trace?paper_id=1&result_id=%d" % result_id)[1]
    # 选择器应保留其它结果供切换，以下检查仅针对追溯正文。
    c.contains("选择器可切换回第一任务", trace.partition("</select>")[0], "res_metrics.csv")
    trace = trace.partition("</select>")[2]
    for text in ("comparison.csv", "run_R1_train.log", "rawdata_medical_image_V2", "seed=42"):
        c.contains("追溯第二任务 "+text, trace, text)
    c.ok("结果筛选不混入第一任务", "res_metrics.csv" not in trace)
    c.status("跨论文结果不可追溯", owner.get("/trace?paper_id=3&result_id=1")[0], 404)

    url = "/papers/1/new-batch"
    c.contains("可查看稿件核对页", owner.get(url)[1], "comparison.csv")
    # 稿件 V1、V2 已被前面的批次冻结，图表引用随稿件版本定下来，不能再改；
    # 手工构造请求去改也会被拒绝，上传新版论文稿之后才能登记新的引用
    frozen_figure = one("SELECT figure_no FROM paper_version_result WHERE paper_version_id=2 AND result_id=1")["figure_no"]
    body = owner.post(url, {"paper_version_id": 2, "result_id": 1, "figure_1": "图 7",
                            "conclusion_1": "想改已冻结稿件的引用", "action": "save"})[1]
    c.contains("已被批次冻结的稿件不能改引用", body, "已被汇交批次")
    c.eq("被拒绝后冻结稿件的引用不变",
         one("SELECT figure_no FROM paper_version_result WHERE paper_version_id=2 AND result_id=1")["figure_no"],
         frozen_figure)
    upload(owner, 1, "P-2026-001_论文稿_V3.pdf", b"%PDF-1.4 demo v3")
    manuscript = one("SELECT MAX(version_id) AS v FROM material_version WHERE material_id=1")["v"]
    selection = {"paper_version_id": manuscript, "result_id": [1, result_id], "figure_1": "图 5",
                 "conclusion_1": "修改稿结论", "env_1": "Ubuntu / CUDA 12.1 / RTX 4090"}
    owner.post(url, dict(selection, action="save"))
    c.contains("同稿件引用可回读", owner.get(url + "?paper_version_id=%d" % manuscript)[1], "图 5")
    c.ok("另一份稿件的图号独立", "图 5" not in owner.get(url + "?paper_version_id=1")[1])
    owner.post("/batches/2/withdraw", {"reason": "准备新一轮汇交"})
    for key, val in [("paper_version_id", 9), ("result_id", 9000), ("extra_id", 10), ("params_1", " ")]:
        owner.post(url, dict(selection, **{key: val}))
        c.eq("拒绝无效 %s 且整批回滚" % key,
             one("SELECT COUNT(*) n FROM batch WHERE paper_id=1")["n"], 2)
    c.status("非负责人无权冻结", member.post(url, selection)[0], 403)
    st, body = owner.post(url, selection)
    c.contains("新批次显示稿件图号", body, "图 5")
    c.contains("新批次显示修改稿结论", body, "修改稿结论")
    bid = one("SELECT batch_id FROM batch WHERE open_key=1")["batch_id"]
    c.eq("一次冻结多个运行", one("SELECT COUNT(*) n FROM batch_run WHERE batch_id=%s", (bid,))["n"], 2)
    c.eq("仅纳入两个实际数据版本", [r["version_id"] for r in all_rows(
        "SELECT version_id FROM batch_material WHERE batch_id=%s AND material_type_snap='RAW_DATA' ORDER BY version_id",
        (bid,))], [4, 5])
    c.eq("保留外部身份", one("SELECT author_type FROM batch_author WHERE batch_id=%s AND person_id=4",
                          (bid,))["author_type"], "EXTERNAL")
    body = owner.post(url, dict(selection, action="save", figure_1="图 7"))[1]
    c.contains("稿件被本轮冻结后不能再改引用", body, "已被汇交批次")
    c.contains("冻结批次的图号不受影响", owner.get("/batches/%d/confirm" % bid)[1], "图 5")
    c.contains("退回前稿件仍引用原图", owner.get("/batches/2/confirm")[1], "论文图 3")
    owner.post("/papers/1/authors", {"person_id": 1, "author_order": 1})
    c.status("外部作者离开当前名单仍能读取本轮材料", author.get("/download/4")[0])
    c.status("移出名单后仍只能读冻结范围", author.get(new_path)[0], 403)
    for client in [owner, member, author, login("chenhao")]:
        client.post("/batches/%d/confirm" % bid)
    c.contains("多运行完整批次送审成功", owner.post("/batches/%d/submit" % bid)[1], "已提交审核")

    admin.post("/batches/%d/accept" % bid)
    admin.post("/batches/%d/pass" % bid)
    c.eq("完整快照成功归档", one("SELECT batch_id FROM archive WHERE batch_id=%s", (bid,))["batch_id"], bid)
    execute_sql("UPDATE paper SET public_level='PUBLIC' WHERE paper_id=1")
    c.status("调整当前公开范围不扩大历史档案权限", reader.get("/download/4")[0], 403)
    body = owner.post(url, dict(selection, result_id=1))[1]
    c.contains("归档后稿件已冻结，改动引用再发起被拒", body, "已被汇交批次")
    c.eq("被拒绝的发起不新增批次", one("SELECT COUNT(*) n FROM batch WHERE paper_id=1")["n"], 3)
    st, body = owner.post(url, selection)
    c.contains("引用不变时可以沿用已冻结的稿件发起新一轮", body, "已冻结本轮内容")
    c.eq("沿用冻结稿件发起的是新一轮", one("SELECT COUNT(*) n FROM batch WHERE paper_id=1")["n"], 4)
    c.contains("新批次不替换历史图号", owner.get("/batches/%d/confirm" % bid)[1], "图 5")
    c.eq("新批次不改变已有档案", one("SELECT batch_id FROM archive WHERE paper_id=1")["batch_id"], bid)
    # 直接构造缺少科研材料的已确认批次，验证存储过程独立校验。
    bad = execute_sql("""INSERT INTO batch (paper_id,round_no,status,initiator_person_id,snap_author_count)
                          VALUES (3,1,'READY_TO_SUBMIT',1,1)""")
    execute_sql("INSERT INTO batch_author VALUES (%s,1,1,1,'INTERNAL',NULL)", (bad,))
    execute_sql("INSERT INTO batch_material VALUES (%s,11,'PAPER_FINAL')", (bad,))
    execute_sql("INSERT INTO confirmation (batch_id,person_id,status,confirmed_at) VALUES (%s,1,'CONFIRMED',NOW())",
                (bad,))
    c.contains("只有论文稿时拒绝送审", owner.post("/batches/%d/submit" % bad)[1], "请核对本论文")
    c.eq("校验失败无审核任务", one("SELECT COUNT(*) n FROM review WHERE batch_id=%s", (bad,))["n"], 0)
    return c.rows
