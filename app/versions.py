"""按稿件维护引用，按批次冻结实际运行和版本。"""
from .db import BusinessError, query, retry_on_deadlock, tx
from .services import materials, experiments_of


def frozen_manuscript(cur, manuscript):
    """这版稿件最近一次被哪个批次冻结；没有被任何批次收录过时返回 None。

    图表编号属于“这一版稿件引用了这项结果”，稿件一旦被批次冻结，引用就随稿件版本定下来：
    同一版稿件的文件不会再变，引用也不该再变；要改必须上传新版论文稿。
    """
    cur.execute(
        """SELECT b.batch_id, b.round_no, b.status FROM batch_material bm
           JOIN batch b USING(batch_id)
           WHERE bm.version_id = %s ORDER BY b.batch_id DESC LIMIT 1""",
        (manuscript,),
    )
    return cur.fetchone()


def frozen_manuscripts(paper_id):
    """这篇论文里已经被批次冻结过的各版稿件，返回版本号集合。"""
    return {row["version_id"] for row in query(
        """SELECT DISTINCT mv.version_id FROM batch_material bm
           JOIN material_version mv ON mv.version_id = bm.version_id
           JOIN material m ON m.material_id = mv.material_id
           WHERE m.paper_id = %s AND LEFT(m.material_type, 6) = 'PAPER_'""", (paper_id,))}


def frozen_citations(paper_id):
    """已被批次冻结的各版稿件及其图表引用，供稿件引用页只读展示。"""
    return query(
        """SELECT mv.version_id, mv.version_no, mv.file_name AS manuscript, x.result_id,
                  x.figure_no, x.conclusion, er.metric_value, er.result_version_id,
                  rv.file_name AS result_file, rv.version_no AS result_version_no,
                  (SELECT MAX(b.batch_id) FROM batch_material bm JOIN batch b USING(batch_id)
                    WHERE bm.version_id = mv.version_id) AS batch_id
           FROM paper_version_result x
           JOIN material_version mv ON mv.version_id = x.paper_version_id
           JOIN material m ON m.material_id = mv.material_id
           JOIN experiment_result er ON er.result_id = x.result_id
           JOIN material_version rv ON rv.version_id = er.result_version_id
           WHERE m.paper_id = %s
             AND EXISTS (SELECT 1 FROM batch_material bm WHERE bm.version_id = mv.version_id)
           ORDER BY mv.version_no, x.result_id""",
        (paper_id,),
    )


def choices(paper_id, manuscript=None):
    versions = [v for v in materials(paper_id) if v["version_id"]]
    papers = sorted((v for v in versions if v["material_type"].startswith("PAPER_")),
                    key=lambda v: v["version_id"], reverse=True)
    if manuscript is None and papers:
        manuscript = papers[0]["version_id"]
    if manuscript is not None and not any(v["version_id"] == manuscript for v in papers):
        raise BusinessError("请选择本论文的稿件版本。")
    refs = {r["result_id"]: r for r in query(
        "SELECT * FROM paper_version_result WHERE paper_version_id=%s", (manuscript,))}
    runs = []
    for task in experiments_of(paper_id):
        for run in task["runs"]:
            run["purpose"] = task["task"]["purpose"]
            run["environment"] = " / ".join(filter(None, (run["hw_env"], run["sw_env"])))
            for result in run["results"]:
                ref = refs.get(result["result_id"])
                result["selected"] = bool(ref) if refs else run["run_status"] == "SUCCESS"
                if ref:
                    result.update(ref)
                else:
                    # 图表编号属于“这一版稿件引用了这项结果”，登记实验时填的备注不能当作默认图号
                    result["figure_no"] = None
            runs.append(run)
    return dict(papers=papers, manuscript=manuscript, runs=runs, has_refs=bool(refs),
                versions={v["version_id"]: v for v in versions},
                extras=[v for v in versions if not v["material_type"].startswith("PAPER_")
                        and v["material_type"] != "RESULT"])


def _text(form, key, default, limit=500):
    value = form.get(key, default or "").strip()
    if len(value) > limit:
        raise BusinessError("请缩短图表编号或说明。")
    return value or None


@retry_on_deadlock
def save_selection(paper_id, person_id, form):
    """串行化同论文的名单和批次操作。任何检查失败时保留原稿件引用。"""
    manuscript = int(form.get("paper_version_id") or 0)
    selected = {int(v) for v in form.getlist("result_id")}
    extras = {int(v) for v in form.getlist("extra_id")}
    if not manuscript or not selected:
        raise BusinessError("请选择稿件并至少勾选一项实验结果。")
    with tx() as db, db.cursor() as cur:
        # tx() 已重新 BEGIN 并建立新事务视图；先锁论文，再读取当前名单与引用。
        cur.execute("SELECT * FROM paper WHERE paper_id=%s FOR UPDATE", (paper_id,))
        paper = cur.fetchone()
        if not paper or paper["owner_person_id"] != person_id:
            raise BusinessError("仅负责人可以维护稿件引用。")
        options = choices(paper_id, manuscript)
        if not extras <= {v["version_id"] for v in options["extras"]}:
            raise BusinessError("附加版本不属于本论文或类型错误。")
        frozen_batch = frozen_manuscript(cur, manuscript)
        citations, snapshots = [], []
        frozen = extras | {manuscript}
        for run in options["runs"]:
            results = [r for r in run["results"] if r["result_id"] in selected]
            if not results:
                continue
            rid = run["run_id"]
            for result in results:
                k = result["result_id"]
                citations.append((manuscript, k, _text(form, f"figure_{k}", result["figure_no"], 50),
                                  _text(form, f"conclusion_{k}", result["conclusion"])))
                frozen.add(result["result_version_id"])
            for field in ("code_version_id", "data_version_id", "config_version_id", "log_version_id"):
                if run[field]:
                    frozen.add(run[field])
            if form.get("action") != "save" and (not run["started_at"] or not run["ended_at"]
                    or not (run["hw_env"] or "").strip()
                    or not (run["sw_env"] or "").strip() or len(run["versions"]) != 4):
                raise BusinessError(f"运行 #{rid} 的登记信息不完整，请登记含时间、环境、配置和日志的完整运行。")
            snapshots.append((rid, _text(form, f"params_{rid}", run["params_text"], 16000),
                              _text(form, f"env_{rid}", run["environment"], 16000)))
        if len(citations) != len(selected) or not frozen <= options["versions"].keys():
            raise BusinessError("请核对实验结果及其文件是否属于本论文。")
        if frozen_batch:
            # 稿件已被批次冻结：图表引用不能再改，所以不重写。发起下一轮时可以继续选用它，
            # 但提交上来的引用必须与冻结时保存的逐项一致。
            cur.execute(
                """SELECT result_id, figure_no, conclusion FROM paper_version_result
                   WHERE paper_version_id=%s""", (manuscript,))
            saved = {(r["result_id"], r["figure_no"] or "", r["conclusion"] or "") for r in cur.fetchall()}
            submitted = {(k, fig or "", con or "") for _, k, fig, con in citations}
            if form.get("action") == "save" or submitted != saved:
                version = options["versions"][manuscript]
                raise BusinessError(
                    "稿件 V%d（%s）已被汇交批次 #%d 冻结，图表引用不能再修改；要修改引用，请先上传新版论文稿。"
                    % (version["version_no"], version["file_name"], frozen_batch["batch_id"]))
        else:
            cur.execute("DELETE FROM paper_version_result WHERE paper_version_id=%s", (manuscript,))
            cur.executemany("""INSERT INTO paper_version_result (paper_version_id,result_id,figure_no,conclusion)
                               VALUES (%s,%s,%s,%s)""", citations)
        if form.get("action") == "save":
            return None

        cur.execute("SELECT batch_id FROM batch WHERE open_key=%s FOR UPDATE", (paper_id,))
        if cur.fetchone():
            raise BusinessError("当前仍有未结束的批次，请先结束原批次。")
        authors = query("""SELECT a.*,p.person_type FROM paper_author a JOIN person p USING(person_id)
                           WHERE a.paper_id=%s ORDER BY a.author_order FOR SHARE""", (paper_id,))
        if not authors:
            raise BusinessError("作者名单不能为空。")
        cur.execute(
            """SELECT p.name, a.author_order
               FROM paper_author a
               JOIN person p ON p.person_id = a.person_id
               LEFT JOIN account acc ON acc.person_id = a.person_id
               WHERE a.paper_id = %s
                 AND (acc.account_id IS NULL OR acc.status NOT IN ('ENABLED', 'AUTHOR_ONLY'))
               ORDER BY a.author_order""",
            (paper_id,),
        )
        disabled_authors = cur.fetchall()
        if disabled_authors:
            names = "、".join(row["name"] for row in disabled_authors)
            raise BusinessError(
                "当前作者名单中以下人员没有启用的登录账号：%s。请先由管理员启用账号或调整作者名单，再发起汇交。" % names
            )
        cur.execute("SELECT round_no FROM batch WHERE paper_id=%s ORDER BY round_no DESC LIMIT 1 FOR UPDATE",
                    (paper_id,))
        number = (cur.fetchone() or {}).get("round_no", 0) + 1
        cur.execute("""INSERT INTO batch (paper_id,round_no,status,initiator_person_id,initiated_at,
                       snap_title,snap_abstract,snap_public_level,snap_author_count)
                       VALUES (%s,%s,'PENDING_AUTHORS',%s,NOW(),%s,%s,%s,%s)""",
                    (paper_id, number, person_id, paper["title"], paper["abstract"],
                     paper["public_level"], len(authors)))
        bid = cur.lastrowid
        cur.executemany("""INSERT INTO batch_author
                           (batch_id,person_id,author_order,is_corresponding,author_type,affiliation)
                           VALUES (%s,%s,%s,%s,%s,%s)""",
                        [(bid, a["person_id"], a["author_order"], a["is_corresponding"],
                          a["person_type"], a["affiliation"]) for a in authors])
        cur.executemany("INSERT INTO batch_material (batch_id,version_id,material_type_snap) VALUES (%s,%s,%s)",
                        [(bid, vid, options["versions"][vid]["material_type"]) for vid in sorted(frozen)])
        cur.executemany("""INSERT INTO batch_run
                           (batch_id,run_id,params_snap,env_snap)
                           VALUES (%s,%s,%s,%s)""", [(bid, *row) for row in snapshots])
        cur.executemany("""INSERT INTO batch_result (batch_id,paper_version_id,result_id,figure_no,conclusion)
                           VALUES (%s,%s,%s,%s,%s)""", [(bid, *row) for row in citations])
        cur.execute("CALL sp_check_snapshot(%s)", (bid,))
        return bid


def frozen_results(batch_id):
    """本批次冻结的结果及其所属运行；带上任务目的与任务内序号，快照里能看出运行属于哪个任务。"""
    return query("""SELECT x.*,br.run_id,br.params_snap,br.env_snap,r.run_no,t.purpose,
                    r.code_version_id,r.data_version_id,r.config_version_id,r.log_version_id,
                    er.result_version_id,er.metric_value,
                    v.file_name,v.version_no,pv.file_name AS manuscript,pv.version_no AS manuscript_no
                    FROM batch_result x JOIN experiment_result er USING(result_id)
                    JOIN batch_run br ON br.batch_id=x.batch_id AND br.run_id=er.run_id
                    JOIN experiment_run r ON r.run_id=br.run_id
                    JOIN experiment_task t ON t.task_id=r.task_id
                    JOIN material_version v ON v.version_id=er.result_version_id
                    JOIN material_version pv ON pv.version_id=x.paper_version_id
                    WHERE x.batch_id=%s ORDER BY br.run_id,x.result_id""", (batch_id,))
