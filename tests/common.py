# -*- coding: utf-8 -*-
"""测试公共设施：数据库重置、HTTP 会话、断言记录。

设计目标：测试可重复执行——每个套件开始前把当前测试库（默认 paper_hj，
`--isolated` 模式为 paper_hj_test_* 临时库）重建为演示初始状态，
因此测试之间互不影响，也不依赖执行顺序。
"""
import glob
import http.cookiejar
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.environ.get("TEST_BASE_URL", "http://127.0.0.1:5000")
DB_NAME = "paper_hj"
MYSQL_CANDIDATES = [
    r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe",
    r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe",
    "mysql",
]


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
def load_env():
    cfg = {
        "host": "127.0.0.1", "port": 3306, "user": "root", "password": "",
        "db": DB_NAME, "upload_dir": os.path.join(ROOT, "uploads"),
    }
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = [part.strip() for part in line.split("=", 1)]
            if key in ("DB_HOST",):
                cfg["host"] = value
            elif key == "DB_PORT":
                cfg["port"] = int(value)
            elif key == "DB_USER":
                cfg["user"] = value
            elif key == "DB_PASSWORD":
                cfg["password"] = value
            elif key == "DB_NAME":
                cfg["db"] = value
            elif key == "UPLOAD_DIR":
                cfg["upload_dir"] = value if os.path.isabs(value) else os.path.join(ROOT, value)
    cfg["db"] = DB_NAME
    return cfg


ENV = load_env()


def mysql_bin():
    for candidate in MYSQL_CANDIDATES:
        if os.path.isabs(candidate) and os.path.exists(candidate):
            return candidate
        if not os.path.isabs(candidate):
            found = shutil.which(candidate)
            if found:
                return found
    raise RuntimeError("找不到 mysql 客户端，请把 MySQL bin 目录加入 PATH")


def run_mysql(args, sql_text=None, script=None, database=None):
    """执行 SQL 或脚本文件；SQL 从标准输入传入，连接参数取自 .env。"""
    cmd = [
        mysql_bin(), "--protocol=TCP",
        "-h", ENV["host"], "-P", str(ENV["port"]),
        "-u", ENV["user"], "--default-character-set=utf8mb4",
    ]
    if database:
        cmd.append("--database=%s" % database)

    if script is not None:
        with open(script, encoding="utf-8") as fh:
            sql = fh.read()
    else:
        sql = sql_text or ""
    child_env = dict(os.environ, MYSQL_PWD=ENV["password"])
    result = subprocess.run(cmd, input=sql.encode("utf-8"), capture_output=True,
                            env=child_env, timeout=180)
    if result.returncode != 0:
        raise RuntimeError("mysql 执行失败：%s\n%s\n%s"
                           % (" ".join(cmd),
                              result.stdout.decode("utf-8", "replace"),
                              result.stderr.decode("utf-8", "replace")))
    return result.stdout.decode("utf-8", "replace")


SCRIPTS = [
    ("01_schema.sql", None),
    ("02_init_data.sql", DB_NAME),
    ("03_views.sql", DB_NAME),
    ("05_procedures.sql", DB_NAME),
    ("06_triggers.sql", DB_NAME),
]


def reset_database(with_files=True):
    """重建当前测试数据库；可选清理并重新生成演示材料文件。"""
    run_mysql(None, sql_text="DROP DATABASE IF EXISTS `%s`" % DB_NAME)
    for script, database in SCRIPTS:
        with open(os.path.join(ROOT, "db", script), encoding="utf-8") as fh:
            sql = fh.read()
        # 隔离模式使用 paper_hj_test_* 临时库，建库/切库语句中的库名同步替换
        if DB_NAME != "paper_hj":
            sql = sql.replace("paper_hj", DB_NAME)
        run_mysql(None, sql_text=sql, database=(DB_NAME if database is not None else None))
    if with_files:
        upload_dir = ENV["upload_dir"]
        os.makedirs(upload_dir, exist_ok=True)
        for path in glob.glob(os.path.join(upload_dir, "*")):
            if os.path.isfile(path):
                os.remove(path)
        child_env = dict(
            os.environ,
            DB_HOST=ENV["host"], DB_PORT=str(ENV["port"]), DB_USER=ENV["user"],
            DB_PASSWORD=ENV["password"], DB_NAME=DB_NAME, UPLOAD_DIR=upload_dir,
        )
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_files.py")],
                              cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=child_env)
        if proc.returncode != 0:
            raise RuntimeError("生成演示文件失败：\n%s\n%s" % (proc.stdout, proc.stderr))


def db_connect():
    return pymysql.connect(host=ENV["host"], port=ENV["port"], user=ENV["user"],
                           password=ENV["password"], database=DB_NAME, charset="utf8mb4",
                           cursorclass=pymysql.cursors.DictCursor, autocommit=True)


def one(sql, args=None):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.fetchone()
    finally:
        conn.close()


def all_rows(sql, args=None):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.fetchall()
    finally:
        conn.close()


def execute_sql(sql, args=None):
    conn = db_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.lastrowid
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def login(self, name, password="123456"):
        data = urllib.parse.urlencode({"login_name": name, "password": password}).encode()
        try:
            resp = self.opener.open(BASE + "/login", data=data, timeout=20)
        except urllib.error.HTTPError as exc:
            return False, exc.code
        body = resp.read().decode("utf-8", "ignore")
        ok = not any(x in body for x in ("口令不正确", "账号不存在", "已停用"))
        return ok, resp.status

    def get(self, path):
        try:
            resp = self.opener.open(BASE + path, timeout=25)
            return resp.status, resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "ignore")

    def post(self, path, pairs=None):
        data = urllib.parse.urlencode(pairs or {}, doseq=True).encode()
        try:
            resp = self.opener.open(BASE + path, data=data, timeout=25)
            return resp.status, resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "ignore")

    def post_multipart(self, path, fields=None, files=None):
        boundary = "----dshtestboundary"
        body = io.BytesIO()
        for key, value in (fields or {}).items():
            body.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                        % (boundary, key, value)).encode("utf-8"))
        for key, (fname, content) in (files or {}).items():
            body.write(("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\n"
                        "Content-Type: application/octet-stream\r\n\r\n"
                        % (boundary, key, fname)).encode("utf-8"))
            body.write(content)
            body.write(b"\r\n")
        body.write(("--%s--\r\n" % boundary).encode("utf-8"))
        request = urllib.request.Request(BASE + path, data=body.getvalue())
        request.add_header("Content-Type", "multipart/form-data; boundary=%s" % boundary)
        try:
            resp = self.opener.open(request, timeout=40)
            return resp.status, resp.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "ignore")


def login(name, password="123456"):
    client = Client()
    ok, _ = client.login(name, password)
    return client if ok else None


# ---------------------------------------------------------------------------
# 结果记录
# ---------------------------------------------------------------------------
class Checker:
    def __init__(self, suite):
        self.suite = suite
        self.rows = []

    def add(self, name, passed, expected, actual):
        passed = bool(passed)
        self.rows.append({
            "suite": self.suite, "name": name, "expected": str(expected),
            "actual": str(actual), "passed": passed,
        })
        flag = "PASS" if passed else "FAIL"
        print("  [%s] %s" % (flag, name))
        if not passed:
            print("         期望：%s\n         实际：%s" % (expected, actual))
        return passed

    def ok(self, name, condition, expected="成立", actual=None):
        return self.add(name, condition, expected, expected if condition else (actual or "不成立"))

    def eq(self, name, actual, expected):
        return self.add(name, actual == expected, expected, actual)

    def contains(self, name, text, needle, expected=None):
        found = needle in (text or "")
        return self.add(name, found, expected or ("包含「%s」" % needle),
                        "包含" if found else "未包含")

    def status(self, name, actual, expected=200):
        return self.add(name, actual == expected, expected, actual)


def write_results(path, rows, meta=None):
    payload = {"meta": meta or {}, "results": rows,
               "total": len(rows), "passed": sum(1 for r in rows if r["passed"])}
    with open(path, "w", encoding="utf-8") as out:
        json.dump(payload, out, ensure_ascii=False, indent=2)
    return payload
