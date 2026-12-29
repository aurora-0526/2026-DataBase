# -*- coding: utf-8 -*-
"""为五人验收演示生成互相独立的起点环境，每个人从自己的起点启动服务。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe scripts\\demo_start.py 3                    生成起点 3
    .venv\\Scripts\\python.exe scripts\\demo_start.py 3 --serve            生成后启动，端口 5000
    .venv\\Scripts\\python.exe scripts\\demo_start.py 3 --serve-only       不重建，直接用已有的演示库启动
    .venv\\Scripts\\python.exe scripts\\demo_start.py 3 --serve --port 5003  同一台机器同时开多个时换端口
    .venv\\Scripts\\python.exe scripts\\demo_start.py all                  五个起点一次生成
    .venv\\Scripts\\python.exe scripts\\demo_start.py 3 --check            只打印起点状态

每个起点各用一个演示库（默认 paper_hj_demo<编号>）和一个上传目录（默认 uploads/demo-<编号>），
五个人之间互不影响；同一个起点反复生成会回到同样的状态。
起点脚本 db/demo/point<N>_*.sql 夹在 02_init_data.sql 与 03_views.sql 之间执行。

连接参数：DB_HOST/DB_PORT/DB_USER/DB_PASSWORD 环境变量优先，否则读项目根目录的 .env
（与 scripts/make_demo_files.py 相同）。执行 SQL 用项目已依赖的 PyMySQL，不需要 mysql 命令行。
"""
import argparse
import glob
import os
import re
import socket
import subprocess
import sys

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

BASE_SCRIPTS = ["01_schema.sql", "02_init_data.sql"]
TAIL_SCRIPTS = ["03_views.sql", "05_procedures.sql", "06_triggers.sql"]
DEMO_DB_PREFIX = "paper_hj_demo"
MAIN_DB = "paper_hj"
# 《部署说明》3.4 节的核对口径：库里的表、视图、存储过程、触发器各有多少个
EXPECTED_OBJECTS = (
    ("表", "SELECT COUNT(*) AS n FROM information_schema.tables "
           "WHERE table_schema = %s AND table_type = 'BASE TABLE'", 27),
    ("视图", "SELECT COUNT(*) AS n FROM information_schema.views WHERE table_schema = %s", 2),
    ("存储过程", "SELECT COUNT(*) AS n FROM information_schema.routines "
                 "WHERE routine_schema = %s AND routine_type = 'PROCEDURE'", 5),
    ("触发器", "SELECT COUNT(*) AS n FROM information_schema.triggers WHERE trigger_schema = %s", 17),
)
POINTS = {
    1: ("第一部分", "研究所、人员、账号与访问门禁",
        "初始演示数据：批次 2 为 3/4，外部作者赵一鸣尚未确认"),
    2: ("第二部分", "论文、作者、材料版本与批次冻结",
        "批次 2 已 4/4 确认、提交并被退回，负责人可以发起新一轮"),
    3: ("第三部分", "汇交批次、作者确认与管理员审核",
        "批次 2 为 3/4；另有对照批次 4 已因作者提出异议而结束"),
    4: ("第四部分", "存储过程、事务并发、触发器审计",
        "批次 2 为 3/4；另有对照批次 5 处于审核中，可在客户端直接 CALL"),
    5: ("第五部分", "实验追溯、共享授权",
        "批次与初始数据相同；另有结果文件 V2 可用于现场追加运行和一份待上传的论文稿 V3，刘洋只保留代码 V1 的一条已获批申请"),
}


def load_db_config():
    """读取连接参数：环境变量优先，其次 .env；库名与上传目录由命令行决定。"""
    cfg = {"host": "127.0.0.1", "port": 3306, "user": "root", "password": ""}
    env_path = os.path.join(ROOT, ".env")
    if os.path.exists(env_path):
        for line in open(env_path, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = [part.strip() for part in line.split("=", 1)]
            if key == "DB_HOST":
                cfg["host"] = value
            elif key == "DB_PORT":
                cfg["port"] = int(value)
            elif key == "DB_USER":
                cfg["user"] = value
            elif key == "DB_PASSWORD":
                cfg["password"] = value
    for env_key, key in (("DB_HOST", "host"), ("DB_PORT", "port"),
                         ("DB_USER", "user"), ("DB_PASSWORD", "password")):
        value = os.environ.get(env_key)
        if value:
            cfg[key] = int(value) if key == "port" else value
    return cfg


def connect(cfg, database=None):
    return pymysql.connect(host=cfg["host"], port=cfg["port"], user=cfg["user"],
                           password=cfg["password"], database=database,
                           charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
                           autocommit=True)


def split_statements(sql):
    """把脚本文本切成可以逐条执行的语句。

    mysql 命令行客户端会处理 DELIMITER 指令，并跳过引号、注释里出现的分隔符；
    这里用 PyMySQL 逐条执行，需要按同样的规则自己切分（05、06 两个脚本用到 DELIMITER）。
    只含注释、不含代码的片段直接丢弃。
    """
    statements, buf = [], []
    has_code = False
    delimiter = ";"
    quote = None           # 当前所在的引号字符：' " `
    line_comment = False   # -- 或 # 到行尾
    block_comment = False  # /* 到 */
    line_start = True      # 位于行首（允许前导空白），只有行首的 DELIMITER 才是指令
    i, size = 0, len(sql)

    while i < size:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < size else ""
        if line_comment:
            buf.append(ch)
            i += 1
            if ch == "\n":
                line_comment, line_start = False, True
            continue
        if block_comment:
            buf.append(ch)
            if ch == "*" and nxt == "/":
                buf.append(nxt)
                i += 2
                block_comment = False
            else:
                i += 1
            continue
        if quote:
            buf.append(ch)
            has_code = True
            if ch == "\\" and nxt:
                buf.append(nxt)
                i += 2
                continue
            i += 1
            if ch == quote:
                if nxt == quote:      # 连续两个引号表示一个引号字符
                    buf.append(nxt)
                    i += 1
                else:
                    quote = None
            continue
        if line_start and ch in " \t\r":
            buf.append(ch)
            i += 1
            continue
        if line_start and sql[i:i + 9].upper() == "DELIMITER" and not sql[i + 9:i + 10].isalnum():
            end = sql.find("\n", i)
            end = size if end < 0 else end
            parts = sql[i:end].split()
            if len(parts) >= 2:
                delimiter = parts[1]
            buf, i, line_start = [], end, True
            continue
        line_start = False
        if ch == "\n":
            buf.append(ch)
            line_start = True
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if (ch == "-" and nxt == "-") or ch == "#":
            line_comment = True
            buf.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            buf.extend((ch, nxt))
            i += 2
            continue
        if sql.startswith(delimiter, i):
            if has_code:
                statements.append("".join(buf).strip())
            buf, has_code, i, line_start = [], False, i + len(delimiter), True
            continue
        if not ch.isspace():
            has_code = True
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if has_code and tail:
        statements.append(tail)
    return statements


def run_script(cur, path, database):
    """执行一个 SQL 脚本；脚本里写死的库名 paper_hj 替换成本次的目标库。"""
    with open(path, encoding="utf-8") as fh:
        sql = fh.read().replace(MAIN_DB, database)
    statements = split_statements(sql)
    for number, statement in enumerate(statements, 1):
        try:
            cur.execute(statement)
        except pymysql.MySQLError as exc:
            raise RuntimeError("执行 %s 的第 %d 条语句失败：%s\n%s"
                               % (os.path.basename(path), number, exc, statement[:300]))


def point_script(number):
    """该起点的推进脚本；起点 1 直接用初始演示数据，没有推进脚本。"""
    paths = sorted(glob.glob(os.path.join(ROOT, "db", "demo", "point%d_*.sql" % number)))
    if len(paths) > 1:
        raise RuntimeError("起点 %d 有多个推进脚本：%s" % (number, paths))
    return paths[0] if paths else None


def database_exists(cur, database):
    cur.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = %s", (database,))
    return cur.fetchone() is not None


def check_objects(cur, database):
    """对象数量与《部署说明》3.4 节一致才算起点完整。"""
    counts = []
    for label, sql, expected in EXPECTED_OBJECTS:
        cur.execute(sql, (database,))
        actual = cur.fetchone()["n"]
        if actual != expected:
            raise RuntimeError("演示库 %s 的%s数量是 %d，应为 %d。" % (database, label, actual, expected))
        counts.append("%d %s%s" % (expected, "张" if label == "表" else "个", label))
    print("  对象核对通过：" + "、".join(counts))


def show_state(cur):
    """打印各批次的状态与确认进度、共享申请的状态，供生成后核对起点。"""
    cur.execute("""
        SELECT b.batch_id, b.paper_id, b.round_no, b.status,
               (SELECT COUNT(*) FROM batch_author ba WHERE ba.batch_id = b.batch_id) AS total,
               (SELECT COUNT(*) FROM confirmation c
                 WHERE c.batch_id = b.batch_id AND c.status = 'CONFIRMED') AS confirmed,
               COALESCE(b.snap_title, p.title) AS title
        FROM batch b JOIN paper p ON p.paper_id = b.paper_id
        ORDER BY b.batch_id""")
    print("  批次：")
    for row in cur.fetchall():
        print("    #%d  论文 %d 第 %d 轮  %-15s 确认 %d/%d  %s"
              % (row["batch_id"], row["paper_id"], row["round_no"], row["status"],
                 row["confirmed"], row["total"], row["title"]))
    cur.execute("""
        SELECT ar.request_id, ar.status, ari.granted, ari.valid_until,
               CONCAT(m.material_type, ' V', mv.version_no) AS item
        FROM access_request ar
        JOIN access_request_item ari ON ari.request_id = ar.request_id
        JOIN material_version mv ON mv.version_id = ari.version_id
        JOIN material m ON m.material_id = mv.material_id
        ORDER BY ar.request_id, ari.version_id""")
    print("  共享申请：")
    for row in cur.fetchall():
        print("    #%d  %-8s 版本 %s  %s  有效期至 %s"
              % (row["request_id"], row["status"], row["item"],
                 "已获准" if row["granted"] else "未获准", row["valid_until"] or "—"))


def write_demo_files(cfg, database, upload_dir):
    """先按 02_init_data.sql 的 11 个版本生成占位文件，再补上起点脚本追加的版本。"""
    env = dict(os.environ, DB_HOST=cfg["host"], DB_PORT=str(cfg["port"]), DB_USER=cfg["user"],
               DB_PASSWORD=cfg["password"], DB_NAME=database, UPLOAD_DIR=upload_dir)
    proc = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_files.py")],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    if proc.returncode != 0:
        raise RuntimeError("生成演示文件失败：\n%s\n%s" % (proc.stdout, proc.stderr))

    import make_demo_files  # noqa: E402  复用它按材料类型生成占位内容的函数

    conn = connect(cfg, database)
    try:
        with conn.cursor() as cur:
            # make_demo_files.py 只处理版本 1 至 11；起点脚本追加的版本在这里补上
            cur.execute("""
                SELECT mv.*, m.material_type, p.title AS paper_title
                FROM material_version mv
                JOIN material m ON m.material_id = mv.material_id
                JOIN paper p ON p.paper_id = m.paper_id
                WHERE mv.version_id > 11 AND mv.storage_key = mv.file_name
                ORDER BY mv.version_id""")
            extra = cur.fetchall()
    finally:
        conn.close()
    for row in extra:
        target = os.path.join(upload_dir, os.path.basename(row["storage_key"]))
        if not os.path.exists(target):
            with open(target, "wb") as out:
                out.write(make_demo_files.build_content(row))
    return len(extra)


def make_draft_for_upload(upload_dir):
    """起点 5 要现场演示“上传新版论文稿后再登记图表引用”，在上传目录里放一份可选的占位稿件。

    它只是磁盘上的一个普通文件，库里的 material_version 没有对应记录，上传后才成为论文稿 V3。
    """
    import make_demo_files

    folder = os.path.join(upload_dir, "待上传")
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, "P-2026-001_论文稿_V3.pdf")
    with open(target, "wb") as out:
        out.write(make_demo_files.pdf_bytes("PAPER_DRAFT V3 (demo)", [
            "Demo placeholder for the manuscript a presenter uploads on site.",
            "It becomes PAPER_DRAFT V3 of paper 1 after being uploaded.",
        ]))
    return target


def build(number, cfg, database, upload_dir, replace, with_files, yes):
    """生成一个起点：重建演示库 → 导入脚本 → 核对 → 生成演示文件。"""
    part, scope, state = POINTS[number]
    conn = connect(cfg)
    try:
        with conn.cursor() as cur:
            exists = database_exists(cur, database)
            if exists and not replace:
                raise RuntimeError("演示库 %s 已经存在。要回到起点状态请加 --replace，"
                                   "它会删除并重建这个库。" % database)
            if exists and database == MAIN_DB and not yes:
                # 《部署说明》里的主演示库：重建前必须由本人确认
                if not sys.stdin.isatty():
                    raise RuntimeError("重建主演示库 %s 会清空其中全部数据；确认请加 --yes。" % database)
                answer = input("即将删除并重建主演示库 %s，其中全部数据会丢失。输入 yes 确认：" % database)
                if answer.strip().lower() != "yes":
                    raise RuntimeError("已取消，没有改动任何数据。")
            print("起点 %d · %s（%s）" % (number, part, scope))
            print("  %s" % state)
            if exists:
                cur.execute("DROP DATABASE `%s`" % database)
                print("  已删除旧的演示库 %s" % database)
            order = [(os.path.join(ROOT, "db", name)) for name in BASE_SCRIPTS]
            advance = point_script(number)
            if advance:
                order.append(advance)
            order += [os.path.join(ROOT, "db", name) for name in TAIL_SCRIPTS]
            for path in order:
                run_script(cur, path, database)
                print("  已导入 %s" % os.path.relpath(path, ROOT))
            check_objects(cur, database)
            show_state(cur)
    finally:
        conn.close()
    if with_files:
        os.makedirs(upload_dir, exist_ok=True)
        extra = write_demo_files(cfg, database, upload_dir)
        print("  演示文件目录：%s%s" % (upload_dir, "（含起点追加的 %d 个版本）" % extra if extra else ""))
        if number == 5:
            print("  待上传的论文稿 V3：%s" % make_draft_for_upload(upload_dir))


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def serve(database, upload_dir, port):
    """用指定的库、上传目录和端口启动应用；环境变量优先于 .env 里的同名配置。"""
    if port_in_use(port):
        raise RuntimeError("端口 %d 已被占用，请换一个端口，例如 --port %d。"
                           "在 macOS 上 5000 端口默认被系统的“隔空播放接收器”占用，"
                           "浏览器打开它只会得到一片空白的页面。" % (port, port + 1))
    os.environ["DB_NAME"] = database
    os.environ["UPLOAD_DIR"] = upload_dir
    from app import create_app
    print("  服务已启动：http://127.0.0.1:%d  （库 %s，上传目录 %s）按 Ctrl+C 停止"
          % (port, database, upload_dir))
    # 与 run.py 相同的主机与调试设置；关闭自动重载，避免演示中途因文件变化重启
    create_app().run(host="127.0.0.1", port=port, debug=True, use_reloader=False)


def main():
    parser = argparse.ArgumentParser(description="生成五人验收演示的起点环境")
    parser.add_argument("point", help="起点编号 1 至 5，或 all")
    parser.add_argument("--db", help="演示库名，默认 paper_hj_demo<编号>")
    parser.add_argument("--upload-dir", help="上传目录，默认 uploads/demo-<编号>")
    parser.add_argument("--replace", action="store_true", help="演示库已存在时删除并重建")
    parser.add_argument("--no-files", action="store_true", help="不生成演示文件")
    parser.add_argument("--check", action="store_true", help="只打印起点状态，不建库")
    parser.add_argument("--serve", action="store_true", help="生成后启动服务")
    parser.add_argument("--serve-only", action="store_true",
                        help="不生成也不重建，直接用已有的演示库启动服务")
    parser.add_argument("--port", type=int, default=5000, help="启动服务时监听的端口，默认 5000")
    parser.add_argument("--yes", action="store_true", help="重建主演示库 paper_hj 时不再询问")
    args = parser.parse_args()

    numbers = sorted(POINTS) if args.point == "all" else []
    if args.point != "all":
        if args.point not in ("1", "2", "3", "4", "5"):
            parser.error("起点编号应是 1 至 5，或 all")
        numbers = [int(args.point)]
    if args.point == "all" and (args.db or args.upload_dir):
        parser.error("all 不能与 --db、--upload-dir 同用")
    if args.point == "all" and (args.serve or args.serve_only):
        parser.error("all 只生成五个起点，不启动服务；要启动某一个起点，请写单个编号并加 --serve")

    cfg = load_db_config()
    for number in numbers:
        database = args.db or "%s%d" % (DEMO_DB_PREFIX, number)
        if not re.fullmatch(r"[A-Za-z0-9_]+", database):
            parser.error("库名只能由字母、数字和下划线组成")
        upload_dir = args.upload_dir or os.path.join("uploads", "demo-%d" % number)
        if not os.path.isabs(upload_dir):
            upload_dir = os.path.abspath(os.path.join(ROOT, upload_dir))
        if args.check:
            conn = connect(cfg, database)
            try:
                with conn.cursor() as cur:
                    check_objects(cur, database)
                    show_state(cur)
            finally:
                conn.close()
            continue
        if args.serve_only:
            conn = connect(cfg)
            try:
                with conn.cursor() as cur:
                    if not database_exists(cur, database):
                        raise RuntimeError("演示库 %s 还不存在，请先不带 --serve-only 运行一次把它生成出来。"
                                           % database)
            finally:
                conn.close()
            print("起点 %d · %s（%s）" % (number, POINTS[number][0], POINTS[number][1]))
            serve(database, upload_dir, args.port)
            continue
        build(number, cfg, database, upload_dir, args.replace, not args.no_files, args.yes)
        if args.serve:
            serve(database, upload_dir, args.port)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        # 操作被拒绝或执行失败时给出中文说明，并以非零退出码结束
        print("[错误] %s" % exc)
        sys.exit(1)
