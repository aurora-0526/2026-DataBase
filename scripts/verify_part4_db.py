# -*- coding: utf-8 -*-
"""第四部分数据库层验收脚本（不是 run_all 的 175 项常规套件）。

用途：在 MySQL 客户端层面复核存储过程直调、身份校验、触发器、事务回滚、
归档锁顺序、锁冲突重试和并发压测。脚本启动独立的本地 Flask 服务，只在
本次新建的 part4_* 临时库写入，退出时清理。

前置：按 .env 配置 MySQL，账号可以创建、删除临时库。在项目根目录执行：
    .venv\\Scripts\\python.exe scripts\\verify_part4_db.py [结果.json]

其中锁顺序检查读取 performance_schema，需要当前 MySQL 账号有相应权限
（本项目的 .env 默认使用 root）。
"""
import json
import logging
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from uuid import uuid4

import pymysql
from werkzeug.serving import make_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import common  # noqa: E402
from common import all_rows, execute_sql, login, one  # noqa: E402
from app import create_app  # noqa: E402
from app.db import get_db, is_retryable_conflict, retry_on_deadlock, tx  # noqa: E402

STRESS_SESSIONS = 20
STRESS_ROUNDS = 3
RESULTS = []


def run_mysql(sql, *, database=None):
    config = common.ENV
    cmd = [common.mysql_bin(), "--protocol=TCP", "-h", config["host"], "-P",
           str(config["port"]), "-u", config["user"], "--default-character-set=utf8mb4"]
    if database is not None:
        cmd += ["--database", database]
    env = dict(os.environ, MYSQL_PWD=common.ENV["password"])
    result = subprocess.run(cmd, input=sql.encode("utf-8"), capture_output=True,
                            env=env, timeout=180)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))


def reset_database():
    """重置本次验收库，SQL 从标准输入导入以兼容中文项目路径。"""
    database = common.DB_NAME
    if not database.startswith("part4_"):
        raise RuntimeError("专项脚本只能重置本次 part4_* 临时库")
    run_mysql("DROP DATABASE IF EXISTS `%s`;" % database)
    for script, target in common.SCRIPTS:
        with open(os.path.join(ROOT, "db", script), encoding="utf-8") as fh:
            sql = fh.read().replace("paper_hj", database)
        run_mysql(sql, database=database if target is not None else None)


def record(name, passed, actual=""):
    RESULTS.append({"name": name, "passed": bool(passed), "actual": str(actual)})
    print("[%s] %s" % ("PASS" if passed else "FAIL", name))
    if not passed:
        print("       实际：%s" % actual)


def err_text(exc):
    args = getattr(exc, "args", ())
    if len(args) >= 2:
        return "errno=%s msg=%s" % (args[0], args[1])
    return repr(exc)


def call_direct(proc, args):
    """直调过程；出错时保留连接用于观察同一连接里的事务状态。"""
    conn = common.db_connect()
    try:
        with conn.cursor() as cur:
            cur.callproc(proc, args)
        return conn, None
    except Exception as exc:  # noqa: BLE001
        return conn, exc


def prepare_ready_batch():
    """重置数据库并让批次 2 全员确认。"""
    reset_database()
    for name in ("lisiyuan", "zhangmin", "chenhao", "zhaoyiming"):
        login(name).post("/batches/2/confirm")
    return one("SELECT status FROM batch WHERE batch_id=2")["status"]


def prepare_in_review():
    """准备一个通过完整性校验的 IN_REVIEW 批次 2，返回批次状态。"""
    prepare_ready_batch()
    login("lisiyuan").post("/batches/2/submit")
    login("wangjianguo").post("/batches/2/accept")
    return one("SELECT status FROM batch WHERE batch_id=2")["status"]


def login_many(name, count):
    clients = []
    for _ in range(count):
        client = login(name)
        if client is None:
            raise RuntimeError("login failed: %s" % name)
        clients.append(client)
    return clients


def concurrent_posts(clients, path):
    barrier = threading.Barrier(len(clients))
    results = [None] * len(clients)

    def worker(i, client):
        barrier.wait()
        try:
            results[i] = client.post(path)
        except Exception as exc:  # noqa: BLE001
            results[i] = ("EXC", repr(exc))

    threads = [threading.Thread(target=worker, args=(i, c))
               for i, c in enumerate(clients)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# ---------------------------------------------------------------- 检查部分
def check_objects():
    procs = all_rows(
        "SELECT ROUTINE_NAME FROM information_schema.ROUTINES "
        "WHERE ROUTINE_SCHEMA=%s AND ROUTINE_TYPE='PROCEDURE' "
        "ORDER BY ROUTINE_NAME", (common.DB_NAME,))
    triggers = all_rows(
        "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS "
        "WHERE TRIGGER_SCHEMA=%s ORDER BY TRIGGER_NAME", (common.DB_NAME,))
    record("对象清点：5 个存储过程、15 个触发器",
           len(procs) == 5 and len(triggers) == 15,
           "存储过程=%d，触发器=%d" % (len(procs), len(triggers)))


def check_direct_messages():
    reset_database()
    conn, exc = call_direct("sp_submit_batch", (2, 1))
    record("直调 sp_submit_batch(2,1)：3/4 的 PENDING_AUTHORS 被状态校验拒绝",
           bool(exc) and "1644" in err_text(exc) and "当前状态不可提交" in err_text(exc)
           and one("SELECT COUNT(*) n FROM review WHERE batch_id=2")["n"] == 0
           and one("SELECT status FROM batch WHERE batch_id=2")["status"] == "PENDING_AUTHORS",
           err_text(exc) if exc else "调用成功")
    conn.rollback()
    conn.close()

    reset_database()
    execute_sql("UPDATE batch SET status='READY_TO_SUBMIT' WHERE batch_id=2")
    conn, exc = call_direct("sp_submit_batch", (2, 1))
    record("直调 sp_submit_batch(2,1)：READY_TO_SUBMIT 但 3/4 仍被拒",
           bool(exc) and "1644" in err_text(exc) and "仍有作者未确认" in err_text(exc),
           err_text(exc) if exc else "调用成功")
    conn.rollback()
    conn.close()

    reset_database()
    conn, exc = call_direct("sp_pass_batch", (1, 5))
    record("直调 sp_pass_batch(1,5)：已结束批次被拒",
           bool(exc) and "1644" in err_text(exc) and "批次未处于审核中" in err_text(exc),
           err_text(exc) if exc else "调用成功")
    conn.rollback()
    conn.close()


def check_triggers():
    reset_database()
    before = one("SELECT change_note FROM material_version WHERE version_id=1")["change_note"]
    conn = common.db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE material_version SET change_note='SHOULD-NOT-APPLY' "
                        "WHERE version_id=1")
        exc = None
    except Exception as err:  # noqa: BLE001
        exc = err
    after = one("SELECT change_note FROM material_version WHERE version_id=1")["change_note"]
    record("触发器：material_version 禁止原地更新",
           bool(exc) and "只增不改" in err_text(exc) and before == after,
           err_text(exc) if exc else "UPDATE 成功")
    conn.rollback()
    conn.close()

    before_log = one("SELECT COUNT(*) n FROM operation_log")["n"]
    execute_sql("INSERT INTO confirmation (batch_id, person_id, status, confirmed_at) "
                "VALUES (3, 9, 'CONFIRMED', NOW())")
    after_log = one("SELECT COUNT(*) n FROM operation_log")["n"]
    latest = one("SELECT object_type, action FROM operation_log "
                 "ORDER BY log_id DESC LIMIT 1")
    record("触发器：确认插入写 operation_log",
           after_log == before_log + 1 and latest
           and latest["object_type"] == "CONFIRMATION"
           and latest["action"] == "CONFIRMED",
           "before=%s after=%s latest=%s" % (before_log, after_log, latest))


def check_rollback():
    prepare_in_review()
    review_id = one("SELECT review_id FROM review WHERE batch_id=2")["review_id"]
    audit_sql = "SELECT COUNT(*) n FROM operation_log WHERE object_type='REVIEW' AND object_id=%s"
    before_log = one(audit_sql, (review_id,))["n"]
    archive_no = one("SELECT CONCAT('DA-', YEAR(NOW()), '-', LPAD(2, 4, '0')) AS no")["no"]
    execute_sql("INSERT INTO archive (batch_id, paper_id, archive_no, archived_by) "
                "VALUES (1, 1, %s, 5)", (archive_no,))
    conn, exc = call_direct("sp_pass_batch", (2, 5))
    same = {}
    active_trx = None
    if conn is not None:
        with conn.cursor() as cur:
            cur.execute("SELECT status FROM batch WHERE batch_id=2")
            same["batch"] = cur.fetchone()["status"]
            cur.execute("SELECT decision, decider_person_id FROM review WHERE batch_id=2")
            same.update(cur.fetchone())
            cur.execute("SELECT COUNT(*) n FROM archive WHERE batch_id=2")
            same["archive"] = cur.fetchone()["n"]
            cur.execute(audit_sql, (review_id,))
            same["audit"] = cur.fetchone()["n"]
            cur.execute("SELECT COUNT(*) n FROM information_schema.innodb_trx "
                        "WHERE trx_mysql_thread_id=CONNECTION_ID()")
            active_trx = cur.fetchone()["n"]
        conn.rollback()
        conn.close()
    new = {
        "batch": one("SELECT status FROM batch WHERE batch_id=2")["status"],
        **one("SELECT decision, decider_person_id FROM review WHERE batch_id=2"),
        "archive": one("SELECT COUNT(*) n FROM archive WHERE batch_id=2")["n"],
        "audit": one(audit_sql, (review_id,))["n"],
    }
    record("直调 sp_pass_batch 归档冲突：失败后不残留半条记录",
           isinstance(exc, pymysql.err.IntegrityError) and exc.args[0] == 1062
           and "uk_archive_no" in exc.args[1]
           and active_trx == 0 and same == new
           and new == {"batch": "IN_REVIEW", "decision": None, "decider_person_id": None,
                       "archive": 0, "audit": before_log},
           "err=%s 活动事务=%s 同连接=%s 新连接=%s" % (
               err_text(exc) if exc else None, active_trx, same, new))


def check_admin_roles():
    prepare_ready_batch()
    login("lisiyuan").post("/batches/2/submit")
    sunli_id = one("""SELECT p.person_id FROM person p
                      JOIN account a ON a.person_id=p.person_id
                      WHERE a.login_name='sunli'""")["person_id"]
    for label, person_id in (("非管理员", 6), ("外所管理员", sunli_id)):
        conn, exc = call_direct("sp_accept_batch", (2, person_id))
        record("直调受理：%s 被拒" % label,
               bool(exc) and "1644" in err_text(exc) and "仅本研究所管理员" in err_text(exc),
               err_text(exc) if exc else "调用成功")
        conn.rollback()
        conn.close()
    login("wangjianguo").post("/batches/2/accept")
    record("本所管理员正常受理", one("SELECT status FROM batch WHERE batch_id=2")["status"] == "IN_REVIEW",
           one("SELECT status FROM batch WHERE batch_id=2")["status"])
    for proc, args, label in (
        ("sp_pass_batch", (2, 6), "通过"),
        ("sp_return_batch", (2, 6, "越权退回测试"), "退回"),
    ):
        conn, exc = call_direct(proc, args)
        record("直调%s：非管理员被拒" % label,
               bool(exc) and "1644" in err_text(exc) and "仅本研究所管理员" in err_text(exc),
               err_text(exc) if exc else "调用成功")
        conn.rollback()
        conn.close()
    record("越权调用后批次与结论不变",
           one("SELECT status FROM batch WHERE batch_id=2")["status"] == "IN_REVIEW"
           and one("SELECT decision FROM review WHERE batch_id=2")["decision"] is None,
           "decision=%s" % one("SELECT decision FROM review WHERE batch_id=2")["decision"])


def check_null_operator():
    prepare_ready_batch()
    conn, exc = call_direct("sp_submit_batch", (2, None))
    record("直调提交：NULL 操作人被拒",
           bool(exc) and "1644" in err_text(exc) and "仅论文负责人" in err_text(exc)
           and one("SELECT COUNT(*) n FROM review WHERE batch_id=2")["n"] == 0
           and one("SELECT status FROM batch WHERE batch_id=2")["status"] == "READY_TO_SUBMIT",
           err_text(exc) if exc else "调用成功")
    conn.rollback()
    conn.close()


def check_audit_attribution():
    prepare_ready_batch()
    # 临时把张敏(person_id=2) 也授为 ADMIN，模拟两名管理员分工。
    execute_sql("""INSERT INTO account_role (account_id, role_id, granted_by)
                   SELECT a.account_id, r.role_id, 5
                   FROM account a JOIN role r ON r.role_code='ADMIN'
                   WHERE a.person_id=2""")
    login("lisiyuan").post("/batches/2/submit")
    login("wangjianguo").post("/batches/2/accept")
    conn, exc = call_direct("sp_pass_batch", (2, 2))
    review_row = one("SELECT review_id, reviewer_person_id, decider_person_id, decision "
                     "FROM review WHERE batch_id=2")
    log_row = one("SELECT operator_person_id, action FROM operation_log "
                  "WHERE object_type='REVIEW' AND object_id=%s ORDER BY log_id DESC LIMIT 1",
                  (review_row["review_id"] if review_row else 0,))
    record("两名管理员分工：受理人=5、结论人=2",
           exc is None and review_row and review_row["reviewer_person_id"] == 5
           and review_row["decider_person_id"] == 2
           and review_row["decision"] == "PASS"
           and log_row and log_row["operator_person_id"] == 2,
           "err=%s review=%s log=%s" % (
               err_text(exc) if exc else None, review_row, log_row))
    conn.rollback()
    conn.close()


def check_deadlock_helper():
    calls = {"n": 0}

    @retry_on_deadlock
    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise pymysql.err.OperationalError(1213, "Deadlock found")
        return "ok"

    result = flaky()
    record("死锁重试装饰器：1213 重试至成功",
           result == "ok" and calls["n"] == 3, "calls=%s result=%r" % (calls["n"], result))

    calls["n"] = 0

    @retry_on_deadlock
    def business_error():
        calls["n"] += 1
        raise pymysql.err.OperationalError(1644, "业务校验失败")

    try:
        business_error()
        caught = None
    except Exception as exc:  # noqa: BLE001
        caught = exc
    record("死锁重试装饰器：1644 业务错误不重试",
           caught is not None and calls["n"] == 1
           and not is_retryable_conflict(caught),
           "calls=%s err=%s" % (calls["n"], err_text(caught) if caught else None))


def check_lock_timeout_retry(app):
    reset_database()
    blocker = common.db_connect()
    attempts = 0
    first_errno = None
    first_writes_after_error = None
    audit_sql = "SELECT action FROM operation_log WHERE object_type='PART4_LOCK_TEST' ORDER BY log_id"

    @retry_on_deadlock
    def write_then_lock():
        nonlocal attempts, first_errno, first_writes_after_error
        attempts += 1
        try:
            with tx() as db, db.cursor() as cur:
                cur.execute("""INSERT INTO operation_log (operator_person_id, object_type, object_id, action)
                               VALUES (5, 'PART4_LOCK_TEST', 3, %s)""", ("ATTEMPT_%d" % attempts,))
                cur.execute("SELECT batch_id FROM batch WHERE batch_id=3 FOR UPDATE")
        except pymysql.MySQLError as exc:
            if attempts != 1 or exc.args[0] != 1205:
                raise
            first_errno = exc.args[0]
            # 查同一连接，确保 tx() 已回滚先前写入，而非只回滚等锁的语句。
            with get_db().cursor() as cur:
                cur.execute(audit_sql)
                first_writes_after_error = cur.fetchall()
            blocker.rollback()
            raise

    try:
        blocker.begin()
        with blocker.cursor() as cur:
            cur.execute("SELECT batch_id FROM batch WHERE batch_id=3 FOR UPDATE")
        with app.app_context():
            with get_db().cursor() as cur:
                cur.execute("SET SESSION innodb_lock_wait_timeout=1")
            write_then_lock()
        final_writes = [row["action"] for row in all_rows(audit_sql)]
        record("真实 MySQL 1205：完整回滚首次写入后重试成功",
               first_errno == 1205 and attempts == 2 and not first_writes_after_error
               and first_writes_after_error is not None and final_writes == ["ATTEMPT_2"],
               "errno=%s attempts=%s first=%s final=%s" % (
                   first_errno, attempts, first_writes_after_error, final_writes))
    finally:
        blocker.close()


def check_archive_lock_order():
    """存档时若等 paper 行锁，不能同时持有 batch 行锁（否则与发起新批次反向）。"""
    prepare_in_review()
    blocker = pymysql.connect(
        host=common.ENV["host"], port=common.ENV["port"], user=common.ENV["user"],
        password=common.ENV["password"], database=common.DB_NAME, charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor, autocommit=False)
    try:
        with blocker.cursor() as cur:
            cur.execute("SELECT paper_id FROM paper WHERE paper_id=1 FOR UPDATE")
            if not cur.fetchone():
                raise RuntimeError("paper 1 missing")
        conn_id_queue = queue.Queue()
        done_queue = queue.Queue()

        def worker():
            conn = common.db_connect()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT CONNECTION_ID() AS id")
                    conn_id = cur.fetchone()["id"]
                    conn_id_queue.put(conn_id)
                    cur.callproc("sp_pass_batch", (2, 5))
                done_queue.put(("ok", None))
            except Exception as exc:  # noqa: BLE001
                done_queue.put(("err", err_text(exc)))
            finally:
                conn.close()

        thread = threading.Thread(target=worker)
        thread.start()
        conn_id = conn_id_queue.get(timeout=10)
        locked_wait = False
        for _ in range(200):
            row = one("SELECT COUNT(*) n FROM information_schema.innodb_trx "
                      "WHERE trx_mysql_thread_id=%s AND trx_state='LOCK WAIT'", (conn_id,))
            if row["n"]:
                locked_wait = True
                break
            if not thread.is_alive():
                break
            time.sleep(0.05)
        batch_locks = None
        if locked_wait:
            batch_locks = one("""
                SELECT COUNT(*) AS n FROM performance_schema.data_locks l
                JOIN performance_schema.threads th ON th.THREAD_ID = l.THREAD_ID
                WHERE th.PROCESSLIST_ID=%s AND l.OBJECT_SCHEMA=%s AND l.OBJECT_NAME='batch'
                  AND l.LOCK_TYPE='RECORD'""", (conn_id, common.DB_NAME))["n"]
    finally:
        blocker.rollback()
        blocker.close()
    thread.join(timeout=10)
    if thread.is_alive():
        record("归档锁顺序：等待 paper 时不持有 batch 行锁", False, "sp_pass_batch 线程未结束")
        return
    outcome = done_queue.get_nowait()
    status = one("SELECT status FROM batch WHERE batch_id=2")["status"]
    locked = one("SELECT COUNT(*) n FROM archive WHERE batch_id=2")["n"]
    record("归档锁顺序：等待 paper 时不持有 batch 行锁",
           locked_wait and batch_locks == 0 and outcome == ("ok", None)
           and status == "ARCHIVED" and locked == 1,
           "wait=%s batch_record_locks=%s outcome=%s batch=%s archive=%s" % (
               locked_wait, batch_locks, outcome, status, locked))


def check_high_concurrency():
    for round_no in range(1, STRESS_ROUNDS + 1):
        prepare_ready_batch()
        clients = login_many("lisiyuan", STRESS_SESSIONS)
        responses = concurrent_posts(clients, "/batches/2/submit")
        rej = sum(1 for st, body in responses if "当前状态不可提交" in body)
        ok = sum(1 for st, body in responses if "等待管理员受理" in body)
        clean = all(st == 200 and "操作失败" not in body and "Traceback" not in body
                    for st, body in responses)
        record("高并发重复提交 第%d轮（%d 会话）" % (round_no, STRESS_SESSIONS),
               clean and ok == 1 and rej == STRESS_SESSIONS - 1
               and one("SELECT COUNT(*) n FROM review WHERE batch_id=2")["n"] == 1
               and one("SELECT status FROM batch WHERE batch_id=2")["status"] == "PENDING_REVIEW",
               "成功=%s 被拒=%s status=%s" % (
                   ok, rej, one("SELECT status FROM batch WHERE batch_id=2")["status"]))

    reset_database()
    clients = login_many("zhaoyiming", STRESS_SESSIONS)
    responses = concurrent_posts(clients, "/batches/2/confirm")
    clean = all(st == 200 and "已确认本批次冻结内容" in body
                and "操作失败" not in body for st, body in responses)
    conf = one("SELECT status FROM confirmation WHERE batch_id=2 AND person_id=4")
    log_count = one("SELECT COUNT(*) n FROM confirmation_log "
                    "WHERE batch_id=2 AND person_id=4 AND action='CONFIRM'")["n"]
    record("高并发重复确认（%d 会话）" % STRESS_SESSIONS,
           clean and conf and conf["status"] == "CONFIRMED" and log_count == STRESS_SESSIONS
           and one("SELECT status FROM batch WHERE batch_id=2")["status"] == "READY_TO_SUBMIT",
           "响应成功=%s confirmation=%s log=%s" % (
               sum(1 for st, body in responses if "已确认本批次冻结内容" in body),
               conf["status"] if conf else None, log_count))


def run_checks(app):
    sections = [
        ("对象清点", check_objects),
        ("直调存储过程提示", check_direct_messages),
        ("触发器", check_triggers),
        ("事务回滚", check_rollback),
        ("管理员身份校验", check_admin_roles),
        ("空操作人", check_null_operator),
        ("审核归因", check_audit_attribution),
        ("死锁重试辅助", check_deadlock_helper),
        ("真实锁等待超时重试", lambda: check_lock_timeout_retry(app)),
        ("归档锁顺序", check_archive_lock_order),
        ("高并发", check_high_concurrency),
    ]
    for name, fn in sections:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            record(name + " 段执行异常", False, repr(exc))


def main():
    if not os.path.exists(os.path.join(ROOT, ".env")):
        print("没有 .env，先按部署说明配置数据库。")
        return 2

    database = "part4_%s" % uuid4().hex
    config = common.ENV
    with tempfile.TemporaryDirectory(prefix="part4_uploads_") as uploads:
        app = create_app({
            "DB_HOST": config["host"], "DB_PORT": config["port"], "DB_USER": config["user"],
            "DB_PASSWORD": config["password"], "DB_NAME": database, "UPLOAD_DIR": uploads,
        })
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            common.BASE = "http://127.0.0.1:%d" % server.server_port
            run_mysql("CREATE DATABASE `%s`;" % database)
            try:
                common.DB_NAME = database
                reset_database()
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with urllib.request.urlopen(common.BASE + "/login", timeout=5) as response:
                        if response.status != 200:
                            raise RuntimeError("HTTP %s" % response.status)
                    run_checks(app)
                finally:
                    server.shutdown()
                    thread.join()
            finally:
                run_mysql("DROP DATABASE IF EXISTS `%s`;" % database)

    passed = sum(1 for r in RESULTS if r["passed"])
    print("\nRESULT: %d/%d passed" % (passed, len(RESULTS)))
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as fh:
            json.dump({"total": len(RESULTS), "passed": passed, "results": RESULTS},
                      fh, ensure_ascii=False, indent=2)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
