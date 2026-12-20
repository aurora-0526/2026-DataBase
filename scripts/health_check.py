# -*- coding: utf-8 -*-
"""系统健康巡检：Flask 登录入口、MySQL、上传目录与最近一次备份。

用法（项目根目录）：
    .venv\\Scripts\\python.exe scripts\\health_check.py
    .venv\\Scripts\\python.exe scripts\\health_check.py --base-url http://127.0.0.1:5000
    scripts\\health_check.bat

检查项：
1. GET <base-url>/login 是否返回 200；
2. MySQL 是否可连接（使用 .env 的 DB_*，执行 SELECT 1）；
3. uploads/ 是否可写、所在磁盘剩余空间是否不少于 --min-free-mb；
4. 最近一次备份是否不超过 --max-backup-age-hours。

每行以 [OK]/[WARN]/[FAIL] 标记，结果同时追加写入 --log（默认 logs\\health_check.log）。
退出码：0 表示全部通过，非 0 表示存在失败或警告。这是一个定时巡检脚本，
不是常驻监控平台，也不主动发邮件/短信通知。
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from make_demo_files import load_config  # noqa: E402


def check_http(base_url):
    url = base_url.rstrip("/") + "/login"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=8) as resp:
            code = resp.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    except Exception as exc:
        return "FAIL", "无法访问 %s：%s" % (url, exc)
    return ("OK" if code == 200 else "FAIL"), "GET %s -> HTTP %s" % (url, code)


def check_mysql(cfg):
    try:
        conn = pymysql.connect(
            host=cfg["host"], port=cfg["port"], user=cfg["user"],
            password=cfg["password"], database=cfg["db"],
            charset="utf8mb4", connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            conn.close()
    except Exception as exc:
        return "FAIL", "无法连接 MySQL：%s" % exc
    return "OK", "MySQL %s@%s:%s 可连接，SELECT 1 成功" % (
        cfg["db"], cfg["host"], cfg["port"])


def check_uploads(path, min_free_mb):
    if not os.path.isdir(path):
        return "FAIL", "上传目录不存在：%s" % path
    try:
        fd, probe = tempfile.mkstemp(prefix=".health_", dir=path)
        os.close(fd)
        os.remove(probe)
    except OSError as exc:
        return "FAIL", "上传目录不可写：%s（%s）" % (path, exc)
    usage = shutil.disk_usage(path)
    free_mb = usage.free / (1024 * 1024)
    if free_mb < min_free_mb:
        return "FAIL", "磁盘剩余 %.0f MB，低于要求 %d MB（%s）" % (
            free_mb, min_free_mb, path)
    return "OK", "上传目录 %s 可写；磁盘剩余 %.0f MB（要求 >= %d MB）" % (
        path, free_mb, min_free_mb)


def find_latest_backup(backup_root, db_name):
    if not os.path.isdir(backup_root):
        return None
    pattern = re.compile(r"^%s_\d{8}_\d{6}(?:_\d+)?$" % re.escape(db_name))
    best = None
    for name in os.listdir(backup_root):
        path = os.path.join(backup_root, name)
        if not pattern.match(name) or not os.path.isdir(path):
            continue
        created = None
        manifest = os.path.join(path, "manifest.json")
        if os.path.isfile(manifest):
            try:
                with open(manifest, encoding="utf-8") as fh:
                    created = datetime.strptime(json.load(fh)["created_at"],
                                                "%Y-%m-%d %H:%M:%S")
            except Exception:
                created = None
        if created is None:
            created = datetime.fromtimestamp(os.path.getmtime(path))
        if best is None or created > best[0]:
            best = (created, path)
    return best


def check_backup(backup_root, db_name, max_age_hours):
    latest = find_latest_backup(backup_root, db_name)
    if latest is None:
        return "WARN", "尚未找到备份（%s）" % backup_root
    created, path = latest
    age_hours = (datetime.now() - created).total_seconds() / 3600.0
    if age_hours > max_age_hours:
        return "WARN", "最近备份 %s 已 %.1f 小时前（最大允许 %.0f 小时）" % (
            path, age_hours, max_age_hours)
    return "OK", "最近备份 %s（%.1f 小时前；最大允许 %.0f 小时）" % (
        path, age_hours, max_age_hours)


def main():
    parser = argparse.ArgumentParser(description="科研论文汇交平台健康巡检")
    parser.add_argument("--base-url", default="http://127.0.0.1:5000",
                        help="Flask 服务地址（默认 http://127.0.0.1:5000）")
    parser.add_argument("--min-free-mb", type=int, default=512,
                        help="上传目录所在磁盘至少保留的可用空间（MB，默认 512）")
    parser.add_argument("--backup-dir", default=os.path.join(ROOT, "backups"),
                        help="备份根目录（默认：项目根目录下的 backups）")
    parser.add_argument("--max-backup-age-hours", type=float, default=26,
                        help="最近一次备份最大允许年龄（小时，默认 26）")
    parser.add_argument("--log", default=os.path.join(ROOT, "logs", "health_check.log"),
                        help="巡检日志（默认：logs\\health_check.log）")
    args = parser.parse_args()

    cfg = load_config()
    backup_root = os.path.abspath(
        args.backup_dir if os.path.isabs(args.backup_dir)
        else os.path.join(ROOT, args.backup_dir))

    results = [
        check_http(args.base_url),
        check_mysql(cfg),
        check_uploads(cfg["upload_dir"], args.min_free_mb),
        check_backup(backup_root, cfg["db"], args.max_backup_age_hours),
    ]
    ok = all(level == "OK" for level, _msg in results)
    counts = {level: sum(1 for item in results if item[0] == level)
              for level in ("OK", "WARN", "FAIL")}
    lines = []
    for level, message in results:
        lines.append("%s [%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), level, message))
    lines.append("%s [%s] 合计 %d 项检查：OK %d，WARN %d，FAIL %d" % (
        time.strftime("%Y-%m-%d %H:%M:%S"),
        "OK" if ok else "FAIL", len(results),
        counts["OK"], counts["WARN"], counts["FAIL"]))
    for line in lines:
        print(line)

    if args.log:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)), exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as out:
                out.write("\n".join(lines) + "\n")
        except OSError as exc:
            print("写入巡检日志失败：%s" % exc, file=sys.stderr)
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
