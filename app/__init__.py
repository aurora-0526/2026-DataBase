# -*- coding: utf-8 -*-
"""应用工厂：读取配置、注册蓝图、注册模板过滤器。"""
import os

from dotenv import load_dotenv
from flask import Flask, g, redirect, url_for


def create_app(test_config=None):
    load_dotenv()
    app = Flask(__name__, template_folder="templates", static_folder="static")

    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "dev-secret-change-me"),
        DB_HOST=os.getenv("DB_HOST", "127.0.0.1"),
        DB_PORT=int(os.getenv("DB_PORT", "3306")),
        DB_USER=os.getenv("DB_USER", "root"),
        DB_PASSWORD=os.getenv("DB_PASSWORD", ""),
        DB_NAME=os.getenv("DB_NAME", "paper_hj"),
        UPLOAD_DIR=os.getenv(
            "UPLOAD_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
        ),
    )
    if test_config:
        app.config.update(test_config)

    from . import auth, db, main, people, security, sharing

    db.init_app(app)
    security.register(app)

    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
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

    return app
