# -*- coding: utf-8 -*-
"""实验登记与结果追溯。"""

import pymysql
from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .access import (
    can_edit_material as _can_edit_material,
    can_view_paper,
    filter_experiments,
)
from .db import BusinessError, query, tx
from .security import login_required
from .services import experiments_of, get_paper, trace_graph

bp = Blueprint("experiments", __name__)

@bp.route("/papers/<int:paper_id>/experiments/new", methods=("GET", "POST"))
@login_required
def new_experiment(paper_id):
    """登记实验任务与一次运行，并可同时登记结果（图表编号 / 指标 / 结论）。"""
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

    if request.method == "GET":
        return render_template(
            "experiment_new.html", paper=paper, versions=versions,
            tasks=query("SELECT task_id,purpose FROM experiment_task WHERE paper_id=%s", (paper_id,)),
            code_versions=_options("CODE"), data_versions=_options("RAW_DATA"),
            config_versions=_options("CONFIG"), log_versions=_options("LOG"),
            result_versions=_options("RESULT"),
        )

    purpose = (request.form.get("purpose") or "").strip()
    code_id = request.form.get("code_version_id", type=int)
    data_id = request.form.get("data_version_id", type=int)
    if not purpose and not request.form.get("task_id"):
        flash("请填写实验目的或选择已有任务。", "error")
        return redirect(url_for("experiments.new_experiment", paper_id=paper_id))
    if not code_id or not data_id:
        flash("必须选择本次运行实际使用的代码版本与数据版本。", "error")
        return redirect(url_for("experiments.new_experiment", paper_id=paper_id))

    valid = {v["version_id"]: v["material_type"] for v in versions}
    form = request.form
    try:
        for field, kind, label in (("code", "CODE", "代码"), ("data", "RAW_DATA", "数据"),
                                   ("config", "CONFIG", "配置"), ("log", "LOG", "日志"),
                                   ("result", "RESULT", "结果")):
            value = form.get(field + "_version_id")
            if value and valid.get(int(value)) != kind:
                raise BusinessError(label + "版本必须选择本论文的 " + kind + " 材料。")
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
                            (paper_id, purpose, form.get("plan"), form.get("metric"), g.user["person_id"]))
                task_id, run_no = cur.lastrowid, 1
            cur.execute("""INSERT INTO experiment_run (task_id,run_no,code_version_id,data_version_id,
                           config_version_id,params_text,hw_env,sw_env,started_at,ended_at,run_status,
                           log_version_id,operator_person_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (task_id, run_no, code_id, data_id, form.get("config_version_id") or None,
                         form.get("params_text"), form.get("hw_env"), form.get("sw_env"),
                         form.get("started_at") or None, form.get("ended_at") or None,
                         form.get("run_status") or "SUCCESS", form.get("log_version_id") or None,
                         g.user["person_id"]))
            if form.get("result_version_id"):
                cur.execute("""INSERT INTO experiment_result
                               (run_id,result_version_id,metric_value,figure_no,conclusion)
                               VALUES (%s,%s,%s,%s,%s)""",
                            (cur.lastrowid, form["result_version_id"], form.get("metric_value"),
                             form.get("figure_no"), form.get("conclusion")))
    except (BusinessError, ValueError, pymysql.MySQLError) as exc:
        flash(str(exc) if isinstance(exc, BusinessError) else "登记失败，请核对版本、状态和起止时间。", "error")
        return redirect(url_for("experiments.new_experiment", paper_id=paper_id))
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
