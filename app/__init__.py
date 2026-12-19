# -*- coding: utf-8 -*-
"""应用工厂：读取配置、注册蓝图、注册模板过滤器。"""
import os

from dotenv import load_dotenv
from flask import Flask, g, redirect, render_template, url_for


def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__, template_folder="templates", static_folder="static")

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    upload_dir = os.getenv("UPLOAD_DIR", os.path.join(project_root, "uploads"))
    # Flask 的 send_file 按 app.root_path 解析相对路径，这里统一转成绝对路径，
    # 避免“存在性检查通过、发送时却 404”的不一致。
    if not os.path.isabs(upload_dir):
        upload_dir = os.path.abspath(os.path.join(project_root, upload_dir))

    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-change-me"),
        DB_HOST=os.getenv("DB_HOST", "127.0.0.1"),
        DB_PORT=int(os.getenv("DB_PORT", "3306")),
        DB_USER=os.getenv("DB_USER", "root"),
        DB_PASSWORD=os.getenv("DB_PASSWORD", ""),
        DB_NAME=os.getenv("DB_NAME", "paper_hj"),
        UPLOAD_DIR=upload_dir,
        # 普通上传的大小上限（默认 100 MB），超过时返回 413 并给出友好提示
        MAX_CONTENT_LENGTH=int(os.getenv("UPLOAD_MAX_MB", "100")) * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)

    from . import auth, batches, db, experiments, main, papers, people, security, sharing

    db.init_app(app)
    security.register(app)

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(papers.bp)
    app.register_blueprint(batches.bp)
    app.register_blueprint(experiments.bp)
    app.register_blueprint(sharing.bp)
    app.register_blueprint(people.bp)

    from .services import CONFIRM_META, REQUEST_META, STATUS_META

    app.jinja_env.filters["status_label"] = lambda s: STATUS_META.get(s, (s or "", "gray"))[0]
    app.jinja_env.filters["status_class"] = lambda s: STATUS_META.get(s, (s or "", "gray"))[1]
    app.jinja_env.filters["confirm_label"] = lambda s: CONFIRM_META.get(s, ("待确认", "orange"))[0]
    app.jinja_env.filters["confirm_class"] = lambda s: CONFIRM_META.get(s, ("待确认", "orange"))[1]
    app.jinja_env.filters["req_label"] = lambda s: REQUEST_META.get(s, (s or "", "gray"))[0]
    app.jinja_env.filters["req_class"] = lambda s: REQUEST_META.get(s, (s or "", "gray"))[1]

    @app.route("/")
    def index():
        return redirect(url_for("main.todo"))

    @app.errorhandler(413)
    def too_large(_err):
        limit_mb = app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024)
        return render_template(
            "error.html", message="上传文件超过大小上限（%d MB），请压缩后重试。" % limit_mb
        ), 413

    return app
