# -*- coding: utf-8 -*-
"""一次性备份 paper_hj 数据库与 uploads/ 目录，便于用 Windows 任务计划定期执行。

用法（项目根目录）：
    .venv\\Scripts\\python.exe scripts\\backup_data.py
    .venv\\Scripts\\python.exe scripts\\backup_data.py --keep 14 --out backups
    scripts\\backup_data.bat

说明：
- 数据库用 mysqldump（--routines --triggers --single-transaction）导出，包含存储过程与触发器；
- uploads/ 整个目录复制到备份目录（数据库只存元数据，文件本体必须一起备份）；
- 每次生成 backups\\<库名>_<YYYYMMDD_HHMMSS>\\，包含 <库名>.sql、uploads\\ 与 manifest.json；
- 默认保留最近 7 份（--keep），--keep 0 表示全部保留；备份目录建议放在另一块磁盘或网络位置；
- 只在备份成功后清理旧备份；失败时不会破坏已有备份。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from make_demo_files import load_config  # noqa: E402

DUMP_CANDIDATES = [
    r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe",
    r"C:\Program Files\MySQL\MySQL Server 8.5\bin\mysqldump.exe",
    "mysqldump",
]


def find_mysqldump():
    for candidate in DUMP_CANDIDATES:
        if os.path.isabs(candidate):
            if os.path.exists(candidate):
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    raise RuntimeError("找不到 mysqldump，请把 MySQL bin 目录加入 PATH 或修改脚本里的路径")


def dump_database(dump_bin, cfg, target):
    """用 mysqldump 导出数据库，SQL 写到 target（utf-8）。"""
    cmd = [
        dump_bin, "--protocol=TCP", "-h", cfg["host"], "-P", str(cfg["port"]),
        "-u", cfg["user"], "--default-character-set=utf8mb4",
        "--routines", "--triggers", "--single-transaction", "--no-tablespaces",
        "--set-gtid-purged=OFF", "--databases", cfg["db"],
    ]
    env = dict(os.environ, MYSQL_PWD=cfg["password"])
    with open(target, "wb") as out:
        result = subprocess.run(cmd, stdout=out, stderr=subprocess.PIPE,
                                env=env, timeout=600)
    if result.returncode != 0:
        raise RuntimeError("mysqldump 失败：%s"
                           % result.stderr.decode("utf-8", "replace").strip())
    if not os.path.isfile(target) or os.path.getsize(target) == 0:
        raise RuntimeError("mysqldump 输出为空：%s" % target)


def copy_uploads(source, target):
    """复制上传目录，返回 (文件数, 总字节数)。"""
    if not os.path.isdir(source):
        raise RuntimeError("上传目录不存在：%s" % source)
    shutil.copytree(source, target)
    count = total = 0
    for base, _dirs, files in os.walk(target):
        for name in files:
            path = os.path.join(base, name)
            count += 1
            total += os.path.getsize(path)
    return count, total


def prune_backups(root, db_name, keep):
    """只删除符合命名规则的旧备份目录；keep<=0 时不清理。"""
    if keep <= 0:
        return []
    pattern = re.compile(r"^%s_\d{8}_\d{6}(?:_\d+)?$" % re.escape(db_name))
    names = sorted(
        name for name in os.listdir(root)
        if os.path.isdir(os.path.join(root, name)) and pattern.match(name)
    )
    removed = []
    for name in names[:-keep]:
        shutil.rmtree(os.path.join(root, name))
        removed.append(name)
    return removed


def main():
    parser = argparse.ArgumentParser(description="备份 paper_hj 数据库与 uploads/")
    parser.add_argument("--out", default=os.path.join(ROOT, "backups"),
                        help="备份根目录（默认：项目根目录下的 backups）")
    parser.add_argument("--keep", type=int, default=7,
                        help="保留最近多少份备份；0 表示全部保留（默认 7）")
    args = parser.parse_args()
    if args.keep < 0:
        parser.error("--keep 不能为负数")

    cfg = load_config()
    backup_root = os.path.abspath(
        args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out))
    upload_dir = os.path.realpath(cfg["upload_dir"])
    try:
        inside_uploads = os.path.commonpath(
            [os.path.realpath(backup_root), upload_dir]) == upload_dir
    except ValueError:
        inside_uploads = False
    if inside_uploads:
        raise RuntimeError("备份目录不能位于上传目录内：%s" % backup_root)
    os.makedirs(backup_root, exist_ok=True)

    dump_bin = find_mysqldump()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    final_path = os.path.join(backup_root, "%s_%s" % (cfg["db"], stamp))
    suffix = 1
    while os.path.exists(final_path):
        suffix += 1
        final_path = os.path.join(backup_root, "%s_%s_%d" % (cfg["db"], stamp, suffix))
    staging = os.path.join(backup_root, ".%s.tmp" % os.path.basename(final_path))
    if os.path.exists(staging):
        shutil.rmtree(staging)
    os.makedirs(staging)

    sql_size = upload_files = upload_bytes = 0
    try:
        sql_path = os.path.join(staging, "%s.sql" % cfg["db"])
        dump_database(dump_bin, cfg, sql_path)
        sql_size = os.path.getsize(sql_path)
        upload_files, upload_bytes = copy_uploads(
            cfg["upload_dir"], os.path.join(staging, "uploads"))
        manifest = {
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "database": cfg["db"],
            "sql_file": os.path.basename(sql_path),
            "sql_bytes": sql_size,
            "upload_files": upload_files,
            "upload_bytes": upload_bytes,
            "upload_dir": cfg["upload_dir"],
            "mysqldump": dump_bin,
        }
        with open(os.path.join(staging, "manifest.json"), "w", encoding="utf-8") as out:
            json.dump(manifest, out, ensure_ascii=False, indent=2)
        os.rename(staging, final_path)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    removed = prune_backups(backup_root, cfg["db"], args.keep)
    print("备份完成：%s" % final_path)
    print("  数据库：%s.sql（%.1f KB）" % (cfg["db"], sql_size / 1024.0))
    print("  上传目录：%d 个文件，%.1f KB" % (upload_files, upload_bytes / 1024.0))
    if removed:
        print("  已清理旧备份：%s" % ", ".join(removed))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("备份失败：%s" % exc, file=sys.stderr)
        sys.exit(1)
