# -*- coding: utf-8 -*-
"""实验登记与结果追溯。"""

from datetime import datetime

import pymysql
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .access import (
    can_edit_material as _can_edit_material,
    can_view_paper,
    filter_experiments,
)
from .db import BusinessError, proc_error_message, query, tx
from .security import login_required
from .services import experiments_of, get_paper, trace_graph

bp = Blueprint("experiments", __name__)

RUN_STATUSES = ("SUCCESS", "FAILED")


def _text(name, label, required=True):
    """读取文本字段并去掉首尾空白：留空一律按 NULL 入库，不把空字符串写进数据库。"""
    value = (request.form.get(name) or "").strip()
    if required and not value:
        raise BusinessError("请填写" + label + "。")
    return value or None


def _moment(name, label):
    """解析表单里的本地时间（datetime-local，精确到分或秒）。"""
    value = (request.form.get(name) or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise BusinessError(label + "的格式不正确，请重新选择。")


@bp.route("/papers/<int:paper_id>/experiments/new", methods=("GET", "POST"))
@login_required
def new_experiment(paper_id):
    """登记实验任务与一次运行，并可同时登记结果（指标 / 结论）。

    任务与运行写入后不可修改或删除，所以登记时就要求信息完整，运行也一律在结束后登记：
    任务的目的、方案、评价指标必填；运行的代码、数据、配置、日志版本、参数、
    软硬件环境、起止时间和状态（成功或失败）必填。结果在论文中的图表编号不在这里登记，
    它属于某一版稿件对这项结果的引用，在论文的“稿件引用”页签登记。
    校验不通过时回到表单并保留已填内容。
    """
    paper = get_paper(paper_id)
    if paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if not can_view_paper(paper):
        return render_template("error.html", message="当前账号无权访问该论文。"), 403
    if not _can_edit_material(paper):
        return render_template("error.html", message="你没有登记该论文实验的权限。"), 403

    versions = query(
        """SELECT mv.version_id, mv.version_no, mv.file_name, m.material_type
           FROM material_version mv JOIN material m ON m.material_id = mv.material_id
           WHERE m.paper_id = %s ORDER BY m.material_type, mv.version_no DESC""",
        (paper_id,),
    )

    def _options(kind):
        return [v for v in versions if v["material_type"] == kind]

    def _render(values=None, status=200):
        # 每个任务带上它最近一次运行的参数与软硬件环境：追加运行时把它们作为默认值带出
        tasks = query(
            """SELECT t.task_id, t.purpose, r.params_text, r.hw_env, r.sw_env
               FROM experiment_task t
               LEFT JOIN experiment_run r ON r.run_id = (
                   SELECT r2.run_id FROM experiment_run r2
                   WHERE r2.task_id = t.task_id ORDER BY r2.run_no DESC LIMIT 1)
               WHERE t.paper_id=%s ORDER BY t.task_id""",
            (paper_id,),
        )
        return render_template(
            "experiment_new.html", paper=paper, versions=versions, values=values or {},
            tasks=tasks,
            code_versions=_options("CODE"), data_versions=_options("RAW_DATA"),
            config_versions=_options("CONFIG"), log_versions=_options("LOG"),
            result_versions=_options("RESULT"), run_statuses=RUN_STATUSES,
        ), status

    if request.method == "GET":
        # 从任务卡片的“追加运行”进入时预选所属任务
        preselect = request.args.get("task_id", type=int)
        return _render({"task_id": str(preselect)} if preselect else None)

    form = request.form
    valid = {v["version_id"]: v["material_type"] for v in versions}
    try:
        if form.get("task_id"):
            purpose = plan = metric = None
        else:
            purpose = _text("purpose", "实验目的")
            plan = _text("plan", "实验方案")
            metric = _text("metric", "评价指标")

        def _version(field, label, kind):
            value = form.get(field + "_version_id", type=int)
            if value and valid.get(value) != kind:
                raise BusinessError(label + "版本必须选择本论文的 " + kind + " 材料。")
            return value

        code_id = _version("code", "代码", "CODE")
        data_id = _version("data", "数据", "RAW_DATA")
        missing = [label for label, value in (("代码版本", code_id), ("数据版本", data_id)) if not value]
        if missing:
            raise BusinessError("必须选择本次运行实际使用的" + "与".join(missing) + "。")
        config_id = _version("config", "配置", "CONFIG")
        log_id = _version("log", "日志", "LOG")
        result_id = _version("result", "结果", "RESULT")
        missing = [label for label, value in (("配置版本", config_id), ("日志版本", log_id)) if not value]
        if missing:
            raise BusinessError("运行必须关联本次实际使用的" + "与".join(missing) + "，请先上传对应材料。")

        params_text = _text("params_text", "运行参数")
        hw_env = _text("hw_env", "硬件环境")
        sw_env = _text("sw_env", "软件环境")
        run_status = form.get("run_status") or "SUCCESS"
        if run_status not in RUN_STATUSES:
            raise BusinessError("运行状态不合法，请重新选择。")
        started_at = _moment("started_at", "开始时间")
        if started_at is None:
            raise BusinessError("请填写开始时间。")
        ended_at = _moment("ended_at", "结束时间")
        if ended_at is None:
            raise BusinessError("运行必须填写结束时间。")
        if ended_at < started_at:
            raise BusinessError("结束时间不能早于开始时间。")
        metric_value = _text("metric_value", "指标值", required=False)
        conclusion = _text("conclusion", "结论说明", required=False)

        with tx() as db, db.cursor() as cur:
            if form.get("task_id"):
                task_id = int(form["task_id"])
                cur.execute("SELECT task_id FROM experiment_task WHERE task_id=%s AND paper_id=%s FOR UPDATE",
                            (task_id, paper_id))
                if not cur.fetchone():
                    raise BusinessError("实验任务不属于该论文。")
                cur.execute("""SELECT run_no FROM experiment_run WHERE task_id=%s
                               ORDER BY run_no DESC LIMIT 1 FOR UPDATE""", (task_id,))
                run_no = (cur.fetchone() or {}).get("run_no", 0) + 1
            else:
                cur.execute("""INSERT INTO experiment_task (paper_id,purpose,plan,metric,created_by)
                               VALUES (%s,%s,%s,%s,%s)""",
                            (paper_id, purpose, plan, metric, g.user["person_id"]))
                task_id, run_no = cur.lastrowid, 1
            cur.execute("""INSERT INTO experiment_run (task_id,run_no,code_version_id,data_version_id,
                           config_version_id,params_text,hw_env,sw_env,started_at,ended_at,run_status,
                           log_version_id,operator_person_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (task_id, run_no, code_id, data_id, config_id, params_text, hw_env, sw_env,
                         started_at, ended_at, run_status, log_id, g.user["person_id"]))
            if result_id:
                # 图表编号属于“这一版稿件引用了这项结果”，在论文的“稿件引用”页签登记，这里不写
                cur.execute("""INSERT INTO experiment_result
                               (run_id,result_version_id,metric_value,conclusion)
                               VALUES (%s,%s,%s,%s)""",
                            (cur.lastrowid, result_id, metric_value, conclusion))
    except (BusinessError, ValueError, pymysql.MySQLError) as exc:
        # 校验失败时回到表单并回填，用户不必从头再填一遍
        flash(str(exc) if isinstance(exc, BusinessError)
              else proc_error_message(exc, "登记失败，请核对版本、状态和起止时间。"), "error")
        return _render(form, 400)
    flash("实验与运行已登记，可从结果反查实际使用的版本。", "success")
    return redirect(url_for("papers.paper_detail", paper_id=paper_id, tab="experiments"))


@bp.route("/trace")
@login_required
def trace():
    all_papers = query(
        """
        SELECT p.paper_id, p.title, p.institute_id, p.owner_person_id, p.public_level
        FROM paper p ORDER BY p.paper_id
        """
    )
    papers = [row for row in all_papers if can_view_paper(row)]
    paper_id = request.args.get("paper_id", type=int)
    if paper_id is None and papers:
        paper_id = papers[0]["paper_id"]
    paper = get_paper(paper_id) if paper_id else None
    if paper_id and paper is None:
        return render_template("error.html", message="论文不存在。"), 404
    if paper is not None and not can_view_paper(paper):
        return render_template("error.html", message="当前账号无权追溯该论文。"), 403
    result_id = request.args.get("result_id", type=int)
    experiments = filter_experiments(experiments_of(paper_id)) if paper else []
    results = [r for exp in experiments for run in exp["runs"] for r in run["results"]]
    if result_id:
        for exp in experiments:
            for run in exp["runs"]:
                run["results"] = [r for r in run["results"] if r["result_id"] == result_id]
            exp["runs"] = [run for run in exp["runs"] if run["results"]]
        experiments = [exp for exp in experiments if exp["runs"]]
        if not experiments:
            return render_template("error.html", message="该论文无此结果。"), 404
    for exp in experiments:
        exp["graph"] = trace_graph(exp)
    return render_template("trace.html", papers=papers, paper=paper, experiments=experiments,
                           results=results, result_id=result_id)
