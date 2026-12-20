# -*- coding: utf-8 -*-
"""第五部分补充自动化测试入口：复用主套件的隔离模式，不改动 paper_hj 与 uploads/。

用法（项目根目录，需要 PATH 中有 mysql 客户端）：
    python tests/part5/run_part5.py

隔离模式会新建 paper_hj_test_* 临时库与临时上传目录、在当前进程内启动 Flask，结束后全部清理。
"""
import os
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import run_all  # noqa: E402
import test_part5  # noqa: E402


def main():
    started = time.time()
    with run_all.isolated_environment():
        try:
            rows = test_part5.run()
        except Exception:
            traceback.print_exc()
            rows = [{"name": "套件异常中断", "expected": "正常执行",
                     "actual": traceback.format_exc()[-300:], "passed": False}]
    passed = sum(1 for row in rows if row["passed"])
    print("\n第五部分补充测试：%d/%d 通过，用时 %.1f 秒"
          % (passed, len(rows), time.time() - started))
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
