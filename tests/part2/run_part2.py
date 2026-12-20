# -*- coding: utf-8 -*-
"""第二部分补充自动化测试入口（独立于 tests/run_all.py 的 175 项主套件）。

用法（项目根目录，先启动 Flask 服务）：
    .venv\\Scripts\\python.exe tests\\part2\\run_part2.py

注意：本入口会按现有测试框架重建 paper_hj 为演示初始状态；运行前如需保留数据，请先备份。
"""
import os
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS_DIR = os.path.join(ROOT, "tests")
PART2_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, TESTS_DIR)
sys.path.insert(0, PART2_DIR)

import common
import test_part2


def _run_mysql(args, sql_text=None, script=None, database=None):
    """用 stdin 执行 SQL 脚本，避免中文路径经 mysql -e source 时失效。"""
    cmd = [common.mysql_bin(), "-u", common.ENV["user"], "--default-character-set=utf8mb4"]
    if database:
        cmd.append("--database=%s" % database)
    env = dict(os.environ, MYSQL_PWD=common.ENV["password"])
    if sql_text is not None:
        res = subprocess.run(cmd + ["-e", sql_text], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", env=env)
        if res.returncode:
            raise RuntimeError("mysql 执行失败：%s\n%s" % (sql_text, res.stderr))
        return res.stdout
    if script is not None:
        with open(script, "rb") as fp:
            res = subprocess.run(cmd, input=fp.read(), capture_output=True, env=env)
        if res.returncode:
            raise RuntimeError("mysql 脚本执行失败：%s\n%s"
                               % (script, res.stderr.decode("utf-8", "replace")))
        return ""
    return ""


def server_ok():
    try:
        import urllib.request
        with urllib.request.urlopen(common.BASE + "/login", timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


def main():
    if not server_ok():
        print("错误：无法连接 %s，请先启动服务（run.py 或 start.bat）。" % common.BASE)
        return 2
    common.run_mysql = _run_mysql
    print("=== 第二部分补充测试 ===")
    common.reset_database()
    started = time.time()
    try:
        rows = test_part2.run()
    except Exception:
        traceback.print_exc()
        rows = [{
            "suite": "第二部分补充测试",
            "name": "套件异常中断",
            "expected": "正常执行",
            "actual": traceback.format_exc()[-300:],
            "passed": False,
        }]
    passed = sum(1 for row in rows if row["passed"])
    total = len(rows)
    print("\n第二部分补充测试：%d/%d 通过，用时 %.1f 秒"
          % (passed, total, time.time() - started))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
