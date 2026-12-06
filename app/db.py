# -*- coding: utf-8 -*-
"""数据库连接与查询工具：每个请求一个连接，事务由调用方显式提交。"""
from contextlib import contextmanager

import pymysql
from flask import current_app, g


class BusinessError(Exception):
    """业务校验失败：事务回滚后按普通提示返回，不作为 500 处理。"""


def connect():
    cfg = current_app.config
    return pymysql.connect(
        host=cfg["DB_HOST"],
        port=cfg["DB_PORT"],
        user=cfg["DB_USER"],
        password=cfg["DB_PASSWORD"],
        database=cfg["DB_NAME"],
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)


def query(sql, args=None, one=False):
    """查询多行；one=True 时返回首行或 None。"""
    with get_db().cursor() as cur:
        cur.execute(sql, args or ())
        rows = cur.fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=None):
    """执行写入并提交，返回自增主键（无则 None）。"""
    db = get_db()
    with db.cursor() as cur:
        cur.execute(sql, args or ())
        new_id = cur.lastrowid
    db.commit()
    return new_id


def call_proc(name, args=()):
    """调用存储过程。过程内用 SIGNAL 抛出业务错误，SQLSTATE 45000 → errno 1644。"""
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.callproc(name, args)
        db.commit()
    except Exception:
        db.rollback()
        raise


@contextmanager
def tx():
    """显式事务：正常结束提交，异常回滚。

    用于“先锁批次行、再改确认状态”的场景，保证与提交审核串行化。
    """
    db = get_db()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
