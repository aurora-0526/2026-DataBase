# -*- coding: utf-8 -*-
"""数据库连接与查询工具：每个请求一个连接，事务由调用方显式提交。"""
import time
from contextlib import contextmanager
from functools import wraps

import pymysql
from flask import current_app, g

DEADLOCK_ERRNOS = (1213, 1205)
DEADLOCK_RETRY_ATTEMPTS = 3


class BusinessError(Exception):
    """业务校验失败：事务回滚后按普通提示返回，不作为 500 处理。"""


def proc_error_message(exc, fallback):
    """存储过程与触发器用 SIGNAL SQLSTATE '45000' 报业务错误，MySQL 客户端错误码为 1644。

    这类错误的消息是写给用户看的中文提示，直接返回；其余数据库错误用 fallback。
    """
    if isinstance(exc, pymysql.err.OperationalError) and exc.args and exc.args[0] == 1644:
        return exc.args[1]
    return fallback


def is_retryable_conflict(exc):
    """MySQL 死锁或被锁等待超时后，可以安全重放整个事务。"""
    return (isinstance(exc, pymysql.MySQLError) and bool(exc.args)
            and exc.args[0] in DEADLOCK_ERRNOS)


def retry_on_deadlock(fn):
    """只对 1213/1205 重跑整个函数；被装饰函数必须能从头重放。"""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        for attempt in range(1, DEADLOCK_RETRY_ATTEMPTS + 1):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                if attempt >= DEADLOCK_RETRY_ATTEMPTS or not is_retryable_conflict(exc):
                    raise
                time.sleep(0.05 * attempt)
    return wrapper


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


@retry_on_deadlock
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
    连接在进入事务前可能已有登录/待办查询产生的隐式事务，先重新 BEGIN
    丢弃其一致性读视图，避免锁等待拿到行锁后仍用旧快照判断数据。
    注意：MySQL 的 BEGIN 会结束连接上已有事务，因此进入 tx() 前应只有
    读取、没有未提交的写入。
    """
    db = get_db()
    try:
        db.begin()
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
