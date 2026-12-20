# -*- coding: utf-8 -*-
"""测试入口：按顺序执行 录入/主流程/异常/版本/并发 五个套件，输出 JSON 与 Markdown 结果。

用法（项目根目录）：
    .venv\\Scripts\\python.exe tests\\run_all.py            # 全部（预先启动 Flask：默认 127.0.0.1:5000）
    .venv\\Scripts\\python.exe tests\\run_all.py main       # 只跑主流程
    .venv\\Scripts\\python.exe tests\\run_all.py --no-reset # 不重建数据库（仅调试用）
    .venv\\Scripts\\python.exe tests\\run_all.py --isolated # 临时库 + 临时上传目录，自动启动 Flask

前提：MySQL 已启动、.env 配置正确。常规模式复用 TEST_BASE_URL（默认 127.0.0.1:5000）
上已启动的服务；隔离模式自行在随机端口启动服务，不修改 paper_hj 与 uploads/。
"""
import argparse
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common
import test_concurrency
import test_exception
import test_main_flow
import test_setup_flow
import test_versions

SUITES = [
    ("setup", "录入与创建", test_setup_flow, True),
    ("main", "主流程（任务书第七节 6 步）", test_main_flow, True),
    ("exception", "异常场景（8 条）", test_exception, True),
    ("versions", "版本管理", test_versions, True),
    ("concurrency", "并发场景（送审/撤回/重复提交）", test_concurrency, False),
]


def server_ok():
    try:
        import urllib.request

        with urllib.request.urlopen(common.BASE + "/login", timeout=5) as resp:
            return resp.status == 200
    except Exception:
        return False


@contextmanager
def isolated_environment():
    """为 --isolated 创建临时库与临时上传目录，并在当前进程内启动 Flask。"""
    sys.path.insert(0, common.ROOT)
    from app import create_app
    from werkzeug.serving import make_server

    database = "paper_hj_test_%s" % uuid4().hex[:8]
    uploads = tempfile.mkdtemp(prefix="paper_hj_uploads_")
    old = (common.BASE, common.DB_NAME, common.ENV["db"], common.ENV["upload_dir"])
    server = thread = None
    try:
        app = create_app({
            "DB_HOST": common.ENV["host"], "DB_PORT": common.ENV["port"],
            "DB_USER": common.ENV["user"], "DB_PASSWORD": common.ENV["password"],
            "DB_NAME": database, "UPLOAD_DIR": uploads,
        })
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        common.BASE = "http://127.0.0.1:%d" % server.server_port
        common.DB_NAME = database
        common.ENV["db"] = database
        common.ENV["upload_dir"] = uploads
        common.reset_database()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        print("隔离模式：临时库 %s，临时上传目录 %s，Flask %s" % (database, uploads, common.BASE))
        yield
    finally:
        if thread is not None and thread.is_alive():
            server.shutdown()
            thread.join()
        if server is not None:
            server.server_close()
        try:
            common.run_mysql(None, sql_text="DROP DATABASE IF EXISTS `%s`" % database)
        except Exception as exc:
            print("清理临时库失败：%s" % exc)
        shutil.rmtree(uploads, ignore_errors=True)
        common.BASE, common.DB_NAME, common.ENV["db"], common.ENV["upload_dir"] = old
        print("隔离模式清理完成。")


def run_suites(args):
    if not server_ok():
        print("错误：无法连接 %s，请先启动服务（start.bat 或 python run.py），或加 --isolated。"
              % common.BASE)
        return 2

    selected = [s for s in SUITES if args.suite == "all" or s[0] == args.suite]
    if not selected:
        print("未知套件：%s" % args.suite)
        return 2

    all_rows = []
    started = time.time()
    for key, title, module, needs_reset in selected:
        print("\n=== %s %s ===" % (key, title))
        if needs_reset and not args.no_reset:
            common.reset_database()
        try:
            rows = module.run()
        except Exception:
            traceback.print_exc()
            rows = [{"suite": title, "name": "%s 套件异常中断" % key,
                     "expected": "正常执行", "actual": traceback.format_exc()[-300:],
                     "passed": False}]
        all_rows.extend(rows)
        passed = sum(1 for r in rows if r["passed"])
        print("--- %s：%d/%d 通过" % (title, passed, len(rows)))

    elapsed = time.time() - started
    total = len(all_rows)
    passed = sum(1 for r in all_rows if r["passed"])
    print("\n================ 汇总 ================")
    print("用例 %d 项，通过 %d 项，失败 %d 项，用时 %.1f 秒"
          % (total, passed, total - passed, elapsed))

    docs = os.path.join(common.ROOT, "docs")
    os.makedirs(docs, exist_ok=True)
    payload = common.write_results(
        os.path.join(docs, "测试结果.json"), all_rows,
        meta={"base_url": common.BASE, "elapsed_seconds": round(elapsed, 1),
              "generated_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    with open(os.path.join(docs, "测试结果.md"), "w", encoding="utf-8") as out:
        out.write("# 自动化测试结果\n\n")
        out.write("生成时间：%s　服务地址：%s　用时：%.1f 秒\n\n"
                  % (payload["meta"]["generated_at"], common.BASE, elapsed))
        out.write("合计 **%d** 项，通过 **%d** 项，失败 **%d** 项。\n\n"
                  % (total, passed, total - passed))
        current = None
        for row in all_rows:
            if row["suite"] != current:
                current = row["suite"]
                out.write("\n## %s\n\n| 用例 | 预期 | 实际 | 结果 |\n|---|---|---|---|\n" % current)
            out.write("| %s | %s | %s | %s |\n"
                      % (row["name"], row["expected"].replace("|", "\\|"),
                         row["actual"].replace("|", "\\|"),
                         "通过" if row["passed"] else "**失败**"))
    print("结果已写入 docs/测试结果.json 与 docs/测试结果.md")
    return 0 if passed == total else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", nargs="?", default="all", help="setup|main|exception|versions|concurrency|all")
    parser.add_argument("--no-reset", action="store_true", help="不重建数据库（仅调试）")
    parser.add_argument("--isolated", action="store_true",
                        help="使用 paper_hj_test_* 临时库与临时上传目录，并自动启动 Flask")
    args = parser.parse_args()
    if args.isolated:
        with isolated_environment():
            return run_suites(args)
    return run_suites(args)


if __name__ == "__main__":
    sys.exit(main())
