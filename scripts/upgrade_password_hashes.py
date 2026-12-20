# -*- coding: utf-8 -*-
"""把旧库中仍为 SHA-256 十六进制串的口令散列升级为 werkzeug 加盐哈希。

背景：旧版 `db/02_init_data.sql` 用 `SHA2('123456',256)` 生成演示账号口令；
本版统一为 werkzeug 加盐哈希（scrypt）。旧库升级时运行本脚本即可，
不需要重新导入 02，不会清空业务表。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe scripts\\upgrade_password_hashes.py
    .venv\\Scripts\\python.exe scripts\\upgrade_password_hashes.py --dry-run
    .venv\\Scripts\\python.exe scripts\\upgrade_password_hashes.py --password 新口令

说明：
- 只处理 64 位十六进制（SHA-256）记录；已经是 werkzeug 加盐哈希的账号不动；
- 旧版只有演示账号使用 SHA-256，口令统一为 123456；如旧库改过口令，用 `--password` 指定；
- 无法从散列还原原口令，本操作等价于把命中账号重置为指定口令。
"""
import argparse
import os
import re
import sys

import pymysql
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_demo_files import load_config  # noqa: E402

LEGACY_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--password", default="123456",
                        help="命中账号重置后的口令（默认 123456，与演示账号一致）")
    parser.add_argument("--dry-run", action="store_true", help="只列出命中账号，不修改")
    args = parser.parse_args()

    cfg = load_config()
    conn = pymysql.connect(
        host=cfg["host"], port=cfg["port"], user=cfg["user"], password=cfg["password"],
        database=cfg["db"], charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT account_id, login_name, password_hash FROM account "
                "ORDER BY account_id FOR UPDATE"
            )
            rows = cur.fetchall()
            legacy = [row for row in rows if LEGACY_SHA256.match(row["password_hash"] or "")]
            print("账号总数 %d，其中仍为 SHA-256 旧格式的 %d 个：" % (len(rows), len(legacy)))
            for row in legacy:
                print("  - %s" % row["login_name"])

            if args.dry_run:
                print("--dry-run：未修改任何数据。")
                return
            if not legacy:
                print("无需升级。")
                return

            for row in legacy:
                cur.execute(
                    "UPDATE account SET password_hash = %s WHERE account_id = %s",
                    (generate_password_hash(args.password), row["account_id"]),
                )
        conn.commit()
        print("已把 %d 个账号升级为 werkzeug 加盐哈希（口令按 --password，默认演示口令 123456）。"
              % len(legacy))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
