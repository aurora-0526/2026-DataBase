# -*- coding: utf-8 -*-
"""第四部分旧库升级路径验收脚本。

用 git 历史中的 aeae3ba、489f9ca、7687d0a 的建表和演示数据重建临时库，
按部署文档的三条路径执行 08/10/06/09/05，并验证 10 的可信来源回填、失败
续跑、无结论行残留结论人清理，以及迁移前后 operation_log 与旧档案号不变。
只创建和删除 upgrade_* 临时库，不触碰 paper_hj。

用法（项目根目录，MySQL 已启动，仓库有上述提交）：
    .venv\\Scripts\\python.exe scripts\\verify_part4_upgrade.py [结果.json]
"""
import json
import os
import subprocess
import sys
import traceback
from uuid import uuid4

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import common  # noqa: E402

MYSQL = common.mysql_bin()
USER = common.ENV["user"]
PASSWORD = common.ENV["password"]
HOST = common.ENV["host"]
PORT = common.ENV["port"]
OUT = sys.argv[1] if len(sys.argv) > 1 else None
results = []


def record(name, passed, detail=""):
    results.append({"name": name, "passed": bool(passed), "detail": str(detail)})
    print(("PASS " if passed else "FAIL ") + name)


def run_sql(db, sql, expect_error=False, label=""):
    sql = sql.replace("paper_hj", db)
    env = dict(os.environ, MYSQL_PWD=PASSWORD)
    proc = subprocess.run(
        [MYSQL, "--protocol=TCP", "-h", HOST, "-P", str(PORT), "-u", USER,
         "--default-character-set=utf8mb4"],
        input=sql.encode("utf-8"), capture_output=True, env=env, timeout=180)
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    if expect_error:
        if proc.returncode == 0:
            raise RuntimeError("%s unexpectedly succeeded" % label)
    elif proc.returncode != 0:
        raise RuntimeError("%s failed (%s):\n%s" % (label, proc.returncode, out))
    return proc.returncode, out


def git_show(rev, path):
    proc = subprocess.run(["git", "-C", ROOT, "show", "%s:%s" % (rev, path)],
                          capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError("git show failed: %s:%s\n%s" % (
            rev, path, proc.stderr.decode("utf-8", "replace")))
    return proc.stdout.decode("utf-8")


def read_repo(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


def create_db(label):
    db = "upgrade_%s_%s" % (label, uuid4().hex)
    run_sql(db, "CREATE DATABASE `%s` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;" % db,
            label="create temporary database")
    return db


def drop_db(db):
    if db == "paper_hj" or not db.startswith("upgrade_"):
        raise RuntimeError("refuse to drop non-temporary database: %s" % db)
    run_sql(db, "DROP DATABASE IF EXISTS `%s`;" % db, label="drop temporary database")


def query(db, sql, args=()):
    conn = pymysql.connect(host=HOST, port=PORT, user=USER, password=PASSWORD,
                           database=db, charset="utf8mb4",
                           cursorclass=pymysql.cursors.DictCursor, autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()
    finally:
        conn.close()


def scalar(db, sql, args=()):
    rows = query(db, sql, args)
    return next(iter(rows[0].values())) if rows else None


def history_snapshot(db):
    return {
        "operation_log": query(
            db, "SELECT log_id, operator_person_id, object_type, object_id, "
                "action, detail, created_at FROM operation_log ORDER BY log_id"),
        "archive": query(
            db, "SELECT archive_id, batch_id, paper_id, archive_no, archived_by, "
                "archived_at FROM archive ORDER BY archive_id"),
    }


def seed_old_archive(db):
    """旧演示库通常没有档案行；插入一条带旧编号的合成档案，用于验证迁移不改旧号。"""
    if scalar(db, "SELECT COUNT(*) FROM archive") > 0:
        return
    rows = query(db, """SELECT b.batch_id, b.paper_id
                        FROM batch b LEFT JOIN archive a ON a.batch_id=b.batch_id
                        WHERE a.archive_id IS NULL ORDER BY b.batch_id LIMIT 1""")
    if not rows:
        return
    row = rows[0]
    run_sql(db, "USE `%s`; INSERT INTO archive (batch_id, paper_id, archive_no, archived_by) "
                "VALUES (%s, %s, 'OLD-HIST-0001', 5);" % (
                    db, row["batch_id"], row["paper_id"]),
            label="seed old archive row")


def check_upgraded(db, label, history_before):
    proc_count = scalar(db, """SELECT COUNT(*) FROM information_schema.routines
                               WHERE routine_schema=%s AND routine_type='PROCEDURE'""", (db,))
    trigger_count = scalar(db, """SELECT COUNT(*) FROM information_schema.triggers
                                 WHERE trigger_schema=%s""", (db,))
    table_count = scalar(db, """SELECT COUNT(*) FROM information_schema.tables
                                WHERE table_schema=%s AND table_type='BASE TABLE'""", (db,))
    bad_review = scalar(db, """
        SELECT COUNT(*) FROM review r
        LEFT JOIN archive a ON a.batch_id=r.batch_id
        LEFT JOIN batch b ON b.batch_id=r.batch_id
        WHERE (r.decision='PASS'
               AND (a.archived_by IS NULL OR NOT (r.decider_person_id <=> a.archived_by)))
           OR (r.decision='RETURN'
               AND (b.ended_by IS NULL OR NOT (r.decider_person_id <=> b.ended_by)))""")
    constraints = scalar(db, """
        SELECT COUNT(*) FROM information_schema.table_constraints
        WHERE constraint_schema=%s AND table_name='review'
          AND constraint_name IN ('fk_review_decider','ck_review_decider')""", (db,))
    old_run_cols = scalar(db, """
        SELECT COUNT(*) FROM information_schema.columns
        WHERE table_schema=%s AND table_name='batch_run'
          AND column_name IN ('code_version_id','data_version_id')""", (db,))
    history_ok = history_snapshot(db) == history_before
    ok = (proc_count == 5 and trigger_count == 15 and table_count == 27
          and bad_review == 0 and constraints == 2 and old_run_cols == 0 and history_ok)
    detail = ("procs=%s triggers=%s tables=%s bad_review=%s constraints=%s "
              "old_run_cols=%s history_preserved=%s"
              % (proc_count, trigger_count, table_count, bad_review, constraints,
                 old_run_cols, history_ok))
    record(label + " 结构/数据/历史验收", ok, detail)
    return ok


def build_old_db(db, rev):
    run_sql(db, git_show(rev, "db/01_schema.sql"), label="%s 01" % rev)
    run_sql(db, "USE `%s`;\n%s" % (db, git_show(rev, "db/02_init_data.sql")),
            label="%s 02" % rev)
    for script in ("05_procedures.sql", "06_triggers.sql"):
        run_sql(db, git_show(rev, "db/" + script), label="%s %s" % (rev, script))


def apply_current(db, script, label):
    run_sql(db, read_repo(os.path.join("db", script)), label=label)


def path_aeae3ba():
    db = create_db("aeae")
    try:
        build_old_db(db, "aeae3ba")
        seed_old_archive(db)
        history = history_snapshot(db)
        apply_current(db, "08_upgrade_versions.sql", "aeae3ba 08")
        apply_current(db, "10_review_decider.sql", "aeae3ba 10")
        apply_current(db, "06_triggers.sql", "aeae3ba 06")
        apply_current(db, "09_normalize_batch_run.sql", "aeae3ba 09")
        apply_current(db, "05_procedures.sql", "aeae3ba 05")
        check_upgraded(db, "aeae3ba 路径", history)
    finally:
        drop_db(db)


def path_489f9ca():
    db = create_db("489")
    try:
        build_old_db(db, "489f9ca")
        seed_old_archive(db)
        history = history_snapshot(db)
        apply_current(db, "10_review_decider.sql", "489f9ca 10")
        apply_current(db, "06_triggers.sql", "489f9ca 06")
        apply_current(db, "09_normalize_batch_run.sql", "489f9ca 09")
        apply_current(db, "05_procedures.sql", "489f9ca 05")
        check_upgraded(db, "489f9ca 路径", history)
    finally:
        drop_db(db)


def path_post09():
    db = create_db("768")
    try:
        build_old_db(db, "7687d0a")
        seed_old_archive(db)
        history = history_snapshot(db)
        apply_current(db, "10_review_decider.sql", "7687d0a 10")
        apply_current(db, "06_triggers.sql", "7687d0a 06")
        apply_current(db, "05_procedures.sql", "7687d0a 05")
        check_upgraded(db, "7687d0a（已执行 09）路径", history)
        # 09 已执行后重跑应给出明确守卫错误，不改结构。
        code, out = run_sql(db, read_repo(os.path.join("db", "09_normalize_batch_run.sql")),
                            expect_error=True, label="post-09 重跑 09")
        record("post-09 重跑 09 被守卫拒绝", code != 0 and "已无旧版本列" in out, out.strip()[-200:])
    finally:
        drop_db(db)


def make_minimal(db):
    sql = """
    USE `%s`;
    CREATE TABLE person (person_id BIGINT PRIMARY KEY) ENGINE=InnoDB;
    CREATE TABLE batch (batch_id BIGINT PRIMARY KEY, status VARCHAR(32) NOT NULL,
      ended_by BIGINT NULL,
      CONSTRAINT fk_b_ended FOREIGN KEY (ended_by) REFERENCES person(person_id)) ENGINE=InnoDB;
    CREATE TABLE archive (archive_id BIGINT PRIMARY KEY, batch_id BIGINT NOT NULL,
      archived_by BIGINT NOT NULL,
      CONSTRAINT fk_a_batch FOREIGN KEY (batch_id) REFERENCES batch(batch_id),
      CONSTRAINT fk_a_user FOREIGN KEY (archived_by) REFERENCES person(person_id)) ENGINE=InnoDB;
    CREATE TABLE review (review_id BIGINT PRIMARY KEY, batch_id BIGINT NOT NULL,
      reviewer_person_id BIGINT NULL, submitted_at DATETIME NOT NULL,
      accepted_at DATETIME NULL, decision ENUM('PASS','RETURN') NULL,
      comment VARCHAR(500) NULL, decided_at DATETIME NULL,
      CONSTRAINT fk_r_batch FOREIGN KEY (batch_id) REFERENCES batch(batch_id),
      CONSTRAINT fk_r_user FOREIGN KEY (reviewer_person_id) REFERENCES person(person_id)) ENGINE=InnoDB;
    """ % db
    run_sql(db, sql, label="minimal schema")


def migration_edge_tests():
    good = create_db("mig_good")
    try:
        make_minimal(good)
        run_sql(good, """
        USE `%s`;
        INSERT INTO person VALUES (1),(2),(3);
        INSERT INTO batch (batch_id, status, ended_by) VALUES (1,'RETURNED',2),(2,'ARCHIVED',NULL);
        INSERT INTO archive (archive_id, batch_id, archived_by) VALUES (1,2,3);
        INSERT INTO review (review_id, batch_id, reviewer_person_id, submitted_at,
                            accepted_at, decision, comment, decided_at) VALUES
          (1,1,1,NOW(),NOW(),'RETURN',NULL,NOW()),
          (2,2,NULL,NOW(),NOW(),'PASS',NULL,NOW());
        """ % good, label="minimal data")
        apply_current(good, "10_review_decider.sql", "minimal 10")
        rows = query(good, "SELECT review_id, decision, decider_person_id, reviewer_person_id "
                           "FROM review ORDER BY review_id")
        record("10 回填：PASS 取 archived_by、RETURN 取 ended_by（含 reviewer NULL）",
               [(r["review_id"], r["decider_person_id"]) for r in rows] == [(1,2),(2,3)],
               rows)

    finally:
        drop_db(good)

    bad = create_db("mig_bad")
    try:
        make_minimal(bad)
        run_sql(bad, """
        USE `%s`;
        INSERT INTO person VALUES (1),(2);
        INSERT INTO batch (batch_id, status, ended_by) VALUES (1,'ARCHIVED',1),(2,'WITHDRAWN',1);
        INSERT INTO review (review_id, batch_id, reviewer_person_id, submitted_at,
                            accepted_at, decision, comment, decided_at)
          VALUES (1,1,NULL,NOW(),NOW(),'PASS',NULL,NOW()),
                 (2,2,1,NOW(),NOW(),'RETURN',NULL,NOW());
        """ % bad, label="bad data")
        code, out = run_sql(bad, read_repo(os.path.join("db", "10_review_decider.sql")),
                            expect_error=True, label="unresolved 10")
        col = scalar(bad, """SELECT COUNT(*) FROM information_schema.columns
                             WHERE table_schema=%s AND table_name='review'
                               AND column_name='decider_person_id'""", (bad,))
        cons = scalar(bad, """SELECT COUNT(*) FROM information_schema.table_constraints
                              WHERE constraint_schema=%s AND table_name='review'
                                AND constraint_name IN ('fk_review_decider','ck_review_decider')""", (bad,))
        record("10 遇无法回填记录：列已加、约束未加、脚本中止并列出记录",
               code != 0 and "无法确定结论人" in out and col == 1 and cons == 0,
               "col=%s cons=%s out=%s" % (col, cons, out.strip()[-300:]))
        run_sql(bad, "USE `%s`; UPDATE review SET decider_person_id=1;" % bad,
                label="simulate obsolete fallback")
        migration = read_repo(os.path.join("db", "10_review_decider.sql"))
        code, out = run_sql(bad, migration, expect_error=True, label="unverified legacy decider")
        record("10 拒绝缺少来源的旧非空回填，也不将撤回人当作结论人",
               code != 0 and "无法确定结论人" in out and "2\t2\tRETURN\t1\t1" in out, out)

        verified = 'SET @verified_review_deciders = \'[{"review_id":1,"person_id":1},{"review_id":2,"person_id":2}]\';\n'
        run_sql(bad, verified + migration, label="resume 10 with verified operators")
        cons = scalar(bad, """SELECT COUNT(*) FROM information_schema.table_constraints
                              WHERE constraint_schema=%s AND table_name='review'
                                AND constraint_name IN ('fk_review_decider','ck_review_decider')""", (bad,))
        rows = query(bad, "SELECT review_id, decider_person_id FROM review ORDER BY review_id")
        record("10 凭人工核对清单续跑：按清单回填并补加外键与检查约束",
               cons == 2 and [tuple(r.values()) for r in rows] == [(1, 1), (2, 2)],
               "constraints=%s rows=%s" % (cons, rows))
        run_sql(bad, verified + migration, label="rerun successful migration 10")
        record("10 同一人工核对清单可安全重跑",
               query(bad, "SELECT review_id, decider_person_id FROM review ORDER BY review_id") == rows)
    finally:
        drop_db(bad)

    dirty = create_db("mig_null")
    try:
        make_minimal(dirty)
        run_sql(dirty, """
        USE `%s`;
        INSERT INTO person VALUES (1),(2);
        INSERT INTO batch (batch_id, status, ended_by) VALUES (1,'ARCHIVED',NULL);
        INSERT INTO review (review_id, batch_id, reviewer_person_id, submitted_at)
        VALUES (1,1,1,NOW());
        ALTER TABLE review ADD COLUMN decider_person_id BIGINT NULL AFTER reviewer_person_id;
        UPDATE review SET decider_person_id=2 WHERE review_id=1;
        """ % dirty, label="null-decision dirty data")
        run_sql(dirty, read_repo(os.path.join("db", "10_review_decider.sql")),
                label="null-decision 10")
        row = query(dirty, "SELECT decision, decider_person_id FROM review WHERE review_id=1")[0]
        cons = scalar(dirty, """SELECT COUNT(*) FROM information_schema.table_constraints
                                WHERE constraint_schema=%s AND table_name='review'
                                  AND constraint_name IN ('fk_review_decider','ck_review_decider')""",
                      (dirty,))
        record("10 无结论行残留结论人：先清空再补加约束",
               row["decision"] is None and row["decider_person_id"] is None and cons == 2,
               "row=%s constraints=%s" % (row, cons))
    finally:
        drop_db(dirty)


if __name__ == "__main__":
    exit_code = 0
    try:
        path_aeae3ba()
        path_489f9ca()
        path_post09()
        migration_edge_tests()
    except Exception:
        traceback.print_exc()
        exit_code = 1
    finally:
        if OUT:
            with open(OUT, "w", encoding="utf-8") as fh:
                json.dump(results, fh, ensure_ascii=False, indent=2)
        passed = sum(1 for r in results if r["passed"])
        print("RESULTS=%d PASS=%d FAIL=%d" % (
            len(results), passed, len(results) - passed))
        if passed != len(results):
            exit_code = 1
    sys.exit(exit_code)
