# -*- coding: utf-8 -*-
"""测试入口：按顺序执行 录入/主流程/异常/版本/并发 五个套件，输出 JSON 与 Markdown 结果。

用法（项目根目录）：
    .venv\\Scripts\\python.exe tests\\run_all.py            # 全部
    .venv\\Scripts\\python.exe tests\\run_all.py main       # 只跑主流程
    .venv\\Scripts\\python.exe tests\\run_all.py --no-reset # 不重建数据库（仅调试用）

前提：MySQL 已启动、.env 配置正确、Flask 服务运行在 TEST_BASE_URL（默认 127.0.0.1:5000）。
"""
import argparse
import os
import sys
import time
import traceback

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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", nargs="?", default="all", help="setup|main|exception|versions|concurrency|all")
    parser.add_argument("--no-reset", action="store_true", help="不重建数据库（仅调试）")
    args = parser.parse_args()

    if not server_ok():
        print("错误：无法连接 %s，请先启动服务（start.bat 或 python run.py）。" % common.BASE)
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


if __name__ == "__main__":
    sys.exit(main())
